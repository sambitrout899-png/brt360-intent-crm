"""B2C direct order - the vanilla B2C New Connect journey.

    B2C prospect (INT-15 segment B2C, or a consumer INT-41)
      -> Place a B2C order (INT-104)              no lead, no opportunity, no quote
           the Order Module runs every check on the order itself:
             service feasibility at the installation address (the same
               configured feasibility check types Presales uses for B2B)
             product eligibility for the customer
             equipment availability (available-to-promise)
             credit, when the customer has a credit line
             verification (lines, prices, tax, payment)
           feasible -> submitted and booked; not -> held with the reason
      -> fulfilment (INT-25 onwards: installation, testing, acceptance, billing)

No opportunity, so no INT-38 / INT-18 - but an order that installs a fixed-line
service (or a change that alters how one is built: relocation, product / speed
change) waits for Presales' feasibility check on the order itself, as B2B fixed
line does (INT-159; the Functional Map's "presales_check" switch on B2C New
Connect, on by default; mobile-only orders never go to Presales). B2C
orders arrive on many channels - IVR, a retail sales point, a store visit,
WhatsApp, SMS, USSD, web, app, call centre - and one order can start on one
and continue on another: every touch is kept on the order's timeline
(OmChannelInteraction, INT-105).

The sales path (direct order, the vanilla process, or the lead path) is set in
the Functional Map - process "B2C New Connect" in a map version (function_map.
PROCESS_OPTIONS) - and goes live when the version is activated. The order rules
(auto-submit, installation address, channels) are cm_settings "b2c_journey".
"""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app.models.comms import CmSetting
from app.timeutils import utcnow

KEY = "b2c_journey"
CHANNELS: dict[str, str] = {
    "ivr": "IVR", "retail_pos": "Retail sales point", "store": "Store visit", "whatsapp": "WhatsApp chat", "sms": "SMS",
    "ussd": "USSD", "web": "Web", "app": "Mobile app", "call_center": "Call centre", "field_agent": "Field agent", "email": "Email",
}
ALIASES = {"retail": "retail_pos", "pos": "retail_pos", "retail sales point": "retail_pos", "retail point": "retail_pos",
           "shop": "store", "walk-in": "store", "walk in": "store", "store visit": "store", "direct store visit": "store",
           "whats app": "whatsapp", "wa": "whatsapp", "chat": "whatsapp", "text": "sms", "phone": "call_center",
           "call centre": "call_center", "call center": "call_center", "contact centre": "call_center", "website": "web",
           "online": "web", "mobile app": "app", "self-care app": "app", "agent": "field_agent", "door to door": "field_agent"}
DEFAULTS: dict[str, Any] = {"direct_order": True, "auto_submit": True, "channels": list(CHANNELS),
                            "require_installation_address": True}


# ---------------------------------------------------------------- settings


def _row(db: Session, tenant_id: int) -> CmSetting | None:
    return db.query(CmSetting).filter(CmSetting.tenant_id == tenant_id).first()


def settings(db: Session, tenant_id: int) -> dict[str, Any]:
    row = _row(db, tenant_id)
    try:
        stored = json.loads(row.data_json or "{}").get(KEY) if row else None
    except ValueError:
        stored = None
    out = dict(DEFAULTS)
    if isinstance(stored, dict):
        out.update({k: v for k, v in stored.items() if k in DEFAULTS})
    out["channels"] = [c for c in out["channels"] if c in CHANNELS] or list(CHANNELS)
    out["direct_order"], out["path_from"] = path_source(db, tenant_id)
    out["presales_check"] = presales_check(db, tenant_id)  # the Functional Map's - shown, changed there
    return out


PATH_IN_MAP = ("The B2C sales path is set in the Functional Map - process “B2C New Connect” in a map version; "
               "it goes live when that version is activated")


def save(db: Session, tenant_id: int, data: dict[str, Any]) -> dict[str, Any]:
    if "direct_order" in data and bool(data["direct_order"]) != direct(db, tenant_id):
        raise ValueError(PATH_IN_MAP)
    if "presales_check" in data and data["presales_check"] != presales_check(db, tenant_id):
        raise ValueError(PATH_IN_MAP.replace("The B2C sales path is", "Whether B2C fixed-line orders go to Presales is"))
    data = {k: v for k, v in data.items() if k not in ("direct_order", "presales_check", "path_from")}
    unknown = [k for k in data if k not in DEFAULTS]
    if unknown:
        raise ValueError(f"Unknown setting(s): {', '.join(unknown)}")
    if "channels" in data:
        bad = [c for c in data["channels"] or [] if c not in CHANNELS]
        if bad or not data["channels"]:
            raise ValueError(f"Channels must be some of: {', '.join(CHANNELS)}")
    row = _row(db, tenant_id)
    if row is None:
        row = CmSetting(tenant_id=tenant_id, data_json="{}")
        db.add(row)
    try:
        current = json.loads(row.data_json or "{}")
    except ValueError:
        current = {}
    before = current.get(KEY) if isinstance(current.get(KEY), dict) else {}
    keep = {k: v for k, v in settings(db, tenant_id).items() if k in DEFAULTS and k != "direct_order"}
    # the sales path is the map's now - a choice saved here earlier is kept only as the fallback (path_source)
    current[KEY] = {**keep, **data, **({"direct_order": before["direct_order"]} if "direct_order" in before else {})}
    row.data_json = json.dumps(current)
    db.flush()
    return settings(db, tenant_id)


def path_source(db: Session, tenant_id: int) -> tuple[bool, str]:
    """(direct order?, where that comes from): "map" - the Functional Map in use sets the B2C sales path;
    "earlier" - a choice saved here before the map governed it; "default" - BRT's vanilla direct order."""
    from app import capabilities

    path = capabilities.service("map.process_option")(db, tenant_id, "b2c", "sales_path")
    if path is not None:
        return path == "direct", "map"
    row = _row(db, tenant_id)
    try:
        stored = (json.loads(row.data_json or "{}").get(KEY) or {}) if row else {}
    except ValueError:
        stored = {}
    if isinstance(stored, dict) and "direct_order" in stored:
        return bool(stored["direct_order"]), "earlier"
    return True, "default"


def direct(db: Session, tenant_id: int) -> bool:
    return path_source(db, tenant_id)[0]


# ---------------------------------------------------------------- who is B2C


def is_b2c(party) -> bool:
    from app.crm_core import process_service

    if party is None:
        return False
    segment = process_service.party_segment(party)
    return segment == "B2C" or (segment is None and party.party_type == "individual")


def guard(db: Session, tenant_id: int, party, step: str) -> None:
    """The lead / opportunity / quote / Presales steps are not for B2C."""
    if party is not None and is_b2c(party) and direct(db, tenant_id):
        raise ValueError(f"{party.name} is a B2C customer - B2C goes straight to an order (Place a B2C order, INT-104), "
                         f"so there is no {step}. An administrator can switch the B2C lead path back on under "
                         f"Admin -> B2C order journey.")


def channel_of(value: Any, db: Session | None = None, tenant_id: int | None = None) -> str:
    text = str(value or "").strip().lower().replace("-", "_") if value else ""
    key = text if text in CHANNELS else ALIASES.get(text.replace("_", " "), ALIASES.get(text, ""))
    if not key:
        raise ValueError(f"Which channel did the order come in on? One of: {', '.join(CHANNELS.values())}")
    if db is not None and tenant_id is not None and key not in settings(db, tenant_id)["channels"]:
        raise ValueError(f"{CHANNELS[key]} is not an order channel for your organization (Admin -> B2C order journey)")
    return key


# ---------------------------------------------------------------- the omnichannel timeline


def record(db: Session, tenant_id: int, channel: str, kind: str, party_id: int | None = None, order_id: int | None = None,
           reference: str = "", note: str = "", user_id: int | None = None):
    from app.models.order_mgmt import OmChannelInteraction

    row = OmChannelInteraction(tenant_id=tenant_id, party_id=party_id, order_id=order_id, channel=channel, kind=kind[:30],
                               reference=str(reference or "")[:100], note=str(note or "")[:1000], user_id=user_id, at=utcnow())
    db.add(row)
    db.flush()
    return row


def timeline(db: Session, tenant_id: int, order_id: int | None = None, party_id: int | None = None) -> list[dict[str, Any]]:
    from app.models.order_mgmt import OmChannelInteraction

    q = db.query(OmChannelInteraction).filter(OmChannelInteraction.tenant_id == tenant_id)
    q = q.filter(OmChannelInteraction.order_id == order_id) if order_id else q.filter(OmChannelInteraction.party_id == party_id)
    return [{"at": r.at.isoformat() + "Z", "channel": r.channel, "channel_label": CHANNELS.get(r.channel, r.channel), "kind": r.kind,
             "reference": r.reference, "note": r.note, "order_id": r.order_id} for r in q.order_by(OmChannelInteraction.at, OmChannelInteraction.id)]


# ---------------------------------------------------------------- feasibility in the Order Module


def order_feasibility(db: Session, tenant_id: int, order, party, address: str) -> dict[str, Any]:
    """Every check the B2C order needs, run by the Order Module on the order:
    service feasibility, eligibility, availability, credit and verification."""
    from app.crm_core import feasibility_service, om_service as om, product_model_service
    from app.models.feasibility import FeasibilityOutcome

    checks: list[dict[str, Any]] = []
    assessment = feasibility_service.run_assessment(db, tenant_id, None, address, order_id=order.id)
    for r in assessment.results:
        checks.append({"check": r.check_type_name, "area": "network", "ok": r.outcome == FeasibilityOutcome.passed,
                       "pending": r.outcome == FeasibilityOutcome.pending, "detail": r.detail})
    rows = om.lines(db, tenant_id, "order", order, include_deleted=False)
    services = [r.product_name for r in rows if r.product_offering_id]
    _, why = product_model_service.eligible(db, tenant_id, services, party)
    checks.append({"check": "Product eligibility", "area": "eligibility", "ok": not why,
                   "detail": "; ".join(why.values()) if why else f"{party.name} can buy {', '.join(services)}"})
    for a in om.check_atp(db, tenant_id, "order", order):
        if a["atp_status"] == "not_tracked":
            continue
        checks.append({"check": f"Availability: {a['product_name']}", "area": "availability", "ok": a["atp_status"] == "available",
                       "warning": a["atp_status"] in ("partial", "backorder"), "detail": a["detail"]})
    if om.credit_profile(db, tenant_id, party.id) is not None:
        due = om.totals(db, tenant_id, "order", order)
        credit = om.credit_check(db, tenant_id, party.id, due["due_now"] + due["recurring"], "order", order.id)
        checks.append({"check": "Credit", "area": "credit", "ok": credit.result != "declined", "warning": credit.result == "review",
                       "detail": credit.reason})
    blocking = [c for c in checks if not c["ok"] and not c.get("warning") and not c.get("pending")]
    pending = [c for c in checks if c.get("pending")]
    outcome = "failed" if blocking else "pending" if pending else "passed"
    return {"outcome": outcome, "assessment_id": assessment.id, "checks": checks,
            "reasons": [f"{c['check']}: {c['detail']}" for c in blocking or pending]}


# ---------------------------------------------------------------- INT-104


def _products(entities: dict[str, Any]) -> list[tuple[str, int]]:
    from app.orchestration.actions_prospect import normalize_products

    raw = entities.get("products")
    if not raw and entities.get("offering_name"):
        raw = [{"offering_name": entities["offering_name"], "quantity": entities.get("quantity") or 1}]
    return normalize_products(raw)


def place_order(db: Session, tenant_id: int, entities: dict[str, Any], execution_id: int | None = None) -> dict[str, Any]:
    from app.crm_core import account_service, om_service as om, process_service, product_config_service as product_config
    from app.crm_core import product_model_service as pm
    from app.integration import order_adapter
    from app.models.crm import Party
    from app.models.orders import OrderType
    from app.orchestration.actions_prospect import check_products

    conf = settings(db, tenant_id)
    try:
        party = db.get(Party, int(entities.get("party_id")))
    except (TypeError, ValueError):
        party = None
    if party is None or party.tenant_id != tenant_id:
        raise ValueError("Pick the B2C customer the order is for")
    if not is_b2c(party):
        raise ValueError(f"{party.name} is not a B2C customer - business customers go through lead, opportunity and quote")
    channel = channel_of(entities.get("order_channel") or entities.get("channel_name") or "store", db, tenant_id)
    address = str(entities.get("installation_address") or entities.get("address") or "").strip()
    wanted = _products(entities)
    if not wanted:
        raise ValueError("Which product(s) does the customer want?")
    services = [(n, q) for n, q in wanted if pm.offering_of(db, tenant_id, n) is not None]
    others = [(n, q) for n, q in wanted if (n, q) not in services]
    if not services:
        raise ValueError("Add at least one service from the catalog (equipment such as a router can come with it)")
    from app.crm_core import b2c_journey

    if b2c_journey.guided(db, tenant_id) and str(entities.get("order_journey") or "") != "one_step":  # bulk ordering asks for one step
        # the eTOM consumer order journey (Functional Map: B2C New Connect, "Order journey: step by step"): the order is
        # raised now; configuration, approval, feasibility, reservation, payment, activation and shipping follow as steps
        return b2c_journey.capture(db, tenant_id, party, channel, address, services, others, entities)
    # mobile plans are activated by the mobile activation (number and SIM from inventory, live at once - no installation visit)
    from app.crm_core import comm_mobile

    plans = [(n, q) for n, q in services if comm_mobile.product_kind(db, tenant_id, comm_mobile.offering_of(db, tenant_id, n)) == "plan"]
    # an installation address only for what is installed - a mobile plan (prepaid or postpaid) has none (CRM-BUG-011)
    if not address and conf["require_installation_address"] and len(plans) < len(services):
        raise ValueError("Give the installation address - the Order Module checks service feasibility there")
    for n, _ in plans:
        prof = comm_mobile.plan_of(db, tenant_id, n, party=party)
        if prof["payment_type"] == "prepaid" and prof["price"] > 0 and not entities.get("initial_recharge"):
            raise ValueError(f"{n} is a prepaid plan - sell it with “Activate mobile lines”, which takes the first recharge "
                             f"(at least {prof['price']:,.2f})")
    mobile = [comm_mobile.activate(db, tenant_id, {**entities, "party_id": party.id, "offering_name": n, "quantity": q,
                                                   "order_channel": entities.get("order_channel") or "store"}) for n, q in plans]
    services = [s for s in services if s not in plans]
    if not services:  # only mobile plans: done
        lines = [l for m in mobile for l in m["lines"]]
        first = mobile[0]
        return {"order_placed": True, "mobile_only": True, "party_id": party.id, "order_id": first["orders"][0]["order_id"] if first["orders"] else None,
                "orders": [o for m in mobile for o in m["orders"]], "lines": lines, "msisdn": first.get("msisdn"),
                "payment_type": first.get("payment_type"), "plan": first.get("plan"), "feasibility": "passed",
                "note": "Mobile line(s) active: " + "; ".join(m["summary"] for m in mobile if m.get("summary")),
                **({"esim_activation_codes": {k: v for m in mobile for k, v in (m.get("esim_activation_codes") or {}).items()}}
                   if any(m.get("esim_activation_codes") for m in mobile) else {})}
    services = check_products(db, tenant_id, party, services)  # sold to B2C, and the customer is eligible

    # every catalog service is an item of the order - each is installed as its own service (asset) and billed;
    # anything else (equipment such as a router) is an order line that ships with it
    price_list = product_config.price_list_for(db, tenant_id, party)
    priced = []
    for name, qty in services:
        off = pm.offering_of(db, tenant_id, name)
        unit, _ = product_config.base_price(db, tenant_id, price_list, off, qty)
        priced.append((off, qty, round(float(unit or 0), 2)))
    offering = priced[0][0]
    from app.crm_core import account_hierarchy

    accounts = account_hierarchy.resolve(db, tenant_id, party, entities, f"{offering.name} Service")
    service_account = accounts.service_account
    order = order_adapter.create_order(db, tenant_id=tenant_id, party_id=party.id, service_account_id=service_account.id, quote_id=None,
                                       order_type=OrderType.new, monthly_price=round(sum(unit * qty for _, qty, unit in priced), 2))
    account_hierarchy.stamp(order, accounts)
    for off, qty, unit in priced:
        item = order_adapter.add_order_item(db, order.id, off.id, qty)
        if len(priced) > 1:  # each service carries its own price (one service: the order's price is its price)
            item.unit_price = item.net_unit_price = unit
    profile = process_service.order_profile(order, create=True)
    profile.segment = "B2C"
    d = om.order_detail(db, tenant_id, order)
    d.channel, d.channel_reference, d.installation_address = channel, str(entities.get("channel_reference") or "")[:100] or None, address or None
    for name, qty in others:
        om.add_line(db, tenant_id, "order", order, name, qty)
    if others:
        d.ship_to_address = d.ship_to_address or address[:400]
    db.flush()
    actor = int(entities["_actor_user_id"]) if entities.get("_actor_user_id") else None
    record(db, tenant_id, channel, "order_started", party.id, order.id, entities.get("channel_reference") or "",
           f"Order {d.order_number} started on {CHANNELS[channel]}", actor)

    feas = order_feasibility(db, tenant_id, order, party, address)
    out: dict[str, Any] = {"order_id": order.id, "order_number": d.order_number, "party_id": party.id, "channel": channel,
                           "channel_label": CHANNELS[channel], "feasibility": feas["outcome"], "checks": feas["checks"],
                           "service_account_id": service_account.id}
    if mobile:  # a mixed order: its mobile plans are live already, the rest goes through fulfilment
        out["mobile_lines"] = [l for m in mobile for l in m["lines"]]
        out["mobile_orders"] = [o for m in mobile for o in m["orders"]]
    if feas["outcome"] != "failed" and needs_presales(db, tenant_id, [off.name for off, _, _ in priced]):
        # a fixed-line service is installed: Presales checks it, as for B2B fixed line - the order waits, then is
        # submitted when they mark it feasible (Presales check on an order, INT-159)
        out.update(to_presales(db, tenant_id, order, f"new connect at {address or 'the customer address'}"))
        out["feasibility"] = "presales"
        record(db, tenant_id, channel, "sent_to_presales", party.id, order.id, note="Presales feasibility check", user_id=actor)
        out["note"] = (f"Order {d.order_number} is with Presales for a feasibility check (a fixed-line service is installed) - "
                       "it is submitted once they mark it feasible")
        return out
    if feas["outcome"] != "passed":
        why = "; ".join(feas["reasons"])[:200]
        om.hold(db, tenant_id, order, "hold", ("Not feasible: " if feas["outcome"] == "failed" else "Waiting for feasibility: ") + why)
        record(db, tenant_id, channel, "feasibility_" + feas["outcome"], party.id, order.id, note=why, user_id=actor)
        out.update(om_status=om.order_detail(db, tenant_id, order).om_status, held=True, note=f"Order {d.order_number} is on hold - {why}")
        return out

    if entities.get("payment_method"):
        out["payment"] = om.add_payment(db, tenant_id, order, entities["payment_method"], entities.get("amount"),
                                        entities.get("card_last4") or "", entities.get("card_brand") or "", reference=entities.get("channel_reference") or "")["payment"]
    elif not d.payment_terms:
        d.payment_terms = "Billed on first invoice"  # consumer orders pay on their first bill unless paid now
    if conf["auto_submit"] and str(entities.get("submit", True)).lower() not in ("false", "0", "no"):
        submitted = om.submit(db, tenant_id, order, actor_user_id=actor)
        out.update(om_status=submitted["om_status"], approval_needed=submitted.get("approval_needed", False),
                   acknowledgement=submitted.get("acknowledgement"), warnings=submitted.get("warnings", []))
        record(db, tenant_id, channel, "order_placed", party.id, order.id, entities.get("channel_reference") or "",
               f"Order {d.order_number} {submitted['om_status'].replace('_', ' ')}", actor)
    else:
        out["om_status"] = d.om_status
    out["totals"] = om.totals(db, tenant_id, "order", order)
    return out


def mark_consumer_order(order, discount_pct: float | None = None) -> None:
    """The order's profile: a B2C order (and the discount asked for) - what approvals and fulfilment read."""
    from app.crm_core import process_service

    profile = process_service.order_profile(order, create=True)
    profile.segment = "B2C"
    if discount_pct is not None:
        profile.requested_discount_pct = discount_pct


# ---------------------------------------------------------------- Presales check on a B2C order (INT-159)

PRESALES_HOLD = "Waiting for Presales: feasibility check"
TECHNICAL_CHANGES = ("relocate", "product_change", "modify")  # what can change how an installed service is built


def presales_check(db: Session, tenant_id: int) -> str:
    """The Functional Map's switch on B2C New Connect: "installed" (fixed-line orders and technical changes go to
    Presales first - BRT's default) or "off"."""
    from app import capabilities

    return capabilities.service("map.process_option")(db, tenant_id, "b2c", "presales_check") or "installed"


def needs_presales(db: Session, tenant_id: int, product_names: list[str]) -> bool:
    """A B2C order installs something (fixed line, fibre, broadband - anything but mobile) and the map sends those to Presales."""
    from app.crm_core import comm_mobile

    names = [n for n in product_names if n]
    return bool(names) and presales_check(db, tenant_id) == "installed" and not comm_mobile.site_free(db, tenant_id, names)


def change_needs_presales(db: Session, tenant_id: int, operation: str, out: dict[str, Any], values: dict[str, Any]) -> bool:
    """A B2C change to an installed service that changes how it is built: a relocation, a move to another installed
    product, a modify that changes a technical attribute (access medium, technology ...) or a component that affects
    provisioning. A modify of a commercial option (a speed / bandwidth, a quantity, a price) is not a new build - it
    goes straight to fulfilment, which changes the service in the network."""
    if operation not in TECHNICAL_CHANGES:
        return False
    if operation == "modify" and not _changes_the_build(db, out):
        return False
    return needs_presales(db, tenant_id, [str(out.get("offering_name") or "")])


def _changes_the_build(db: Session, out: dict[str, Any]) -> bool:
    """Does a modify change a technical attribute or a provisioning component of the installed service (its delta)?"""
    from app.crm_core import product_config_service as pc
    from app.models.fulfillment import Asset

    change = out.get("delta") or {}
    asset = db.get(Asset, int(out["asset_id"])) if out.get("asset_id") else None
    design = (json.loads(asset.instance_json or "{}") if asset is not None else {}).get("definition") or {}
    technical = {pc._key(a["name"]) for a in design.get("attributes", []) if a.get("kind") == "technical"}
    provisioning = {pc._key(c["name"]) for c in design.get("components", []) if c.get("affects_provisioning")}
    return any(pc._key(a["name"]) in technical for a in change.get("attributes", [])) or \
        any(pc._key(p["name"]) in provisioning and p.get("action") != "-" for p in change.get("components", []))


def awaiting_presales(db: Session, tenant_id: int, order) -> bool:
    from app.crm_core import om_service as om

    d = om.order_detail(db, tenant_id, order)
    return bool(d.hold) and str(d.hold_reason or "").startswith(PRESALES_HOLD)


def to_presales(db: Session, tenant_id: int, order, what: str) -> dict[str, Any]:
    """Holds the order (fulfilment won't take a held order) and gives it to the Presales position."""
    from app.crm_core import om_service as om, process_service

    om.hold(db, tenant_id, order, "hold", f"{PRESALES_HOLD} - {what}")
    handed = process_service.hand_to_role(db, tenant_id, "order", order.id, "presales", "Feasibility check", "process", process="b2c")
    d = om.order_detail(db, tenant_id, order)
    return {"presales": True, "held": True, "assigned_to_presales": bool(handed), "om_status": d.om_status, "hold_reason": d.hold_reason}


def presales_decide(db: Session, tenant_id: int, entities: dict[str, Any]) -> dict[str, Any]:
    """INT-159 - Presales' feasibility check on a B2C order, as INT-18 on a B2B opportunity: feasible / not feasible
    (blank = the automatic checks decide), an inventory override with a reason, notes, technical attributes.
    Feasible: a new connect is submitted (fulfilment can take it), a change order goes on to fulfilment.
    Not feasible: a change order is cancelled (the service stays as it is); a new connect stays on hold, not feasible."""
    from app.crm_core import feasibility_service, om_service as om
    from app.models.feasibility import FeasibilityCheckResult, FeasibilityOutcome
    from app.models.orders import OrderType

    order = om.order_of(db, tenant_id, entities.get("order_id"))
    d = om.order_detail(db, tenant_id, order)
    if not awaiting_presales(db, tenant_id, order):
        raise ValueError(f"Order {d.order_number} isn't waiting for a Presales check")
    decision = str(entities.get("decision") or "").strip().lower().replace(" ", "_")
    outcome = {"feasible": "passed", "approve": "passed", "passed": "passed",
               "not_feasible": "failed", "infeasible": "failed", "reject": "failed", "failed": "failed"}.get(decision)
    override = str(entities.get("inventory_override") or "").strip().lower() in ("true", "1", "yes", "on")
    reason = " ".join(str(entities.get("override_reason") or "").split())
    if override:
        if outcome == "failed":
            raise ValueError("The inventory override passes feasibility - it can't go with 'not feasible'")
        if not reason:
            raise ValueError("Give the reason for overriding the inventory check")
        outcome = "passed"
    site = str(d.installation_address or "")
    if not site and outcome is None:
        raise ValueError(f"Order {d.order_number} has no site the checks could look at - record feasible or not feasible")
    assessment = feasibility_service.run_assessment(db, tenant_id, None, site, order_id=order.id, site_free=not site)
    if outcome is None:
        outcome = assessment.outcome.value
        if outcome == "pending":
            raise ValueError("The automatic checks can't decide this one - record feasible or not feasible")
    notes = " ".join(str(entities.get("notes") or "").split())
    detail = "; ".join(x for x in (f"Presales: {'feasible' if outcome == 'passed' else 'not feasible'}", notes,
                                    f"inventory check overridden - {reason}" if override else "") if x)
    db.add(FeasibilityCheckResult(assessment_id=assessment.id, check_type_name="Presales decision", resource_type="presales",
                                  outcome=FeasibilityOutcome.passed if outcome == "passed" else FeasibilityOutcome.failed, detail=detail[:2000]))
    assessment.outcome = FeasibilityOutcome.passed if outcome == "passed" else FeasibilityOutcome.failed
    technical = _add_technical(db, order, entities.get("technical_attributes"))
    actor = int(entities["_actor_user_id"]) if entities.get("_actor_user_id") else None
    out: dict[str, Any] = {"order_id": order.id, "order_number": d.order_number, "presales_outcome": outcome, "assessment_id": assessment.id}
    if technical:
        out["technical_attributes"] = technical
    change = order.order_type == OrderType.change
    if outcome == "failed":
        if change:
            from app.crm_core import abo_service

            abo_service.cancel(db, tenant_id, order, f"Not feasible (Presales){': ' + notes if notes else ''}")
            out.update(status="cancelled", note=f"Change order {d.order_number} cancelled - not feasible; the service stays as it is")
        else:
            d.hold_reason = f"Not feasible (Presales){': ' + notes if notes else ''}"[:200]
            out.update(held=True, note=f"Order {d.order_number} is not feasible - it stays on hold; cancel it or change the order")
            from app.crm_core import b2c_journey

            b2c_journey.presales_done(db, tenant_id, order, "failed", notes, actor)
    else:
        om.hold(db, tenant_id, order, "release")
        out["released"] = True
        from app.crm_core import b2c_journey

        if b2c_journey.presales_done(db, tenant_id, order, "passed", notes, actor):
            network = b2c_journey.network_view(db, tenant_id, order)
            out["note"] = f"Order {d.order_number} is feasible{b2c_journey._network_words(network)} - next: reserve these resources"
            out.update(journey=b2c_journey.view(db, tenant_id, order), network=network)
        elif change:
            out["note"] = f"Change order {d.order_number} is feasible - it goes on to fulfilment"
        elif settings(db, tenant_id)["auto_submit"] and d.om_status == "pending":
            if not d.payment_terms:
                d.payment_terms = "Billed on first invoice"
            submitted = om.submit(db, tenant_id, order, actor_user_id=actor)
            out.update(om_status=submitted["om_status"], note=f"Order {d.order_number} is feasible and {submitted['om_status'].replace('_', ' ')}")
        else:
            out["note"] = f"Order {d.order_number} is feasible - submit it when ready"
    if d.channel:
        record(db, tenant_id, d.channel, "presales_" + ("feasible" if outcome == "passed" else "not_feasible"), order.party_id, order.id,
               note=detail[:300], user_id=actor)
    out.setdefault("om_status", om.order_detail(db, tenant_id, order).om_status)
    db.flush()
    return out


def _add_technical(db: Session, order, raw: Any) -> dict[str, Any]:
    """Presales' technical attributes (what provisioning needs) onto each service of the order."""
    from app.crm_core import product_config_service as pc
    from app.models.product_config import OrderItemConfig

    values = pc.parse_selection(raw) if raw else {}
    if not values:
        return {}
    for item in order.items:
        row = db.query(OrderItemConfig).filter(OrderItemConfig.order_item_id == item.id).first()
        if row is None:
            row = OrderItemConfig(order_item_id=item.id, pricing_attributes_json="{}", technical_attributes_json="{}")
            db.add(row)
        row.technical_attributes_json = json.dumps({**pc.loads(row.technical_attributes_json), **values})
    db.flush()
    return values


def log_interaction(db: Session, tenant_id: int, entities: dict[str, Any]) -> dict[str, Any]:
    """INT-105: a touch on any channel - the order's status comes back with it,
    so the agent on WhatsApp, at the store or in the IVR sees the same order."""
    from app.crm_core import om_service as om
    from app.models.crm import Party

    channel = channel_of(entities.get("order_channel") or entities.get("channel_name"), db, tenant_id)
    order = om.order_of(db, tenant_id, entities["order_id"]) if entities.get("order_id") else None
    party_id = order.party_id if order else (int(entities["party_id"]) if entities.get("party_id") else None)
    if party_id is None:
        raise ValueError("Pick the order (or the customer) this interaction is about")
    party = db.get(Party, party_id)
    if party is None or party.tenant_id != tenant_id:
        raise ValueError("Customer not found")
    kind = str(entities.get("interaction") or "enquiry").strip().lower().replace(" ", "_")[:30]
    actor = int(entities["_actor_user_id"]) if entities.get("_actor_user_id") else None
    row = record(db, tenant_id, channel, kind, party_id, order.id if order else None, entities.get("channel_reference") or "",
                 entities.get("notes") or "", actor)
    out: dict[str, Any] = {"interaction_id": row.id, "channel": channel, "channel_label": CHANNELS[channel], "kind": kind, "party_id": party_id}
    if order is not None:
        d = om.order_detail(db, tenant_id, order)
        out.update(order_id=order.id, order_number=d.order_number, om_status=d.om_status, order_status=order.status.value,
                   started_on=CHANNELS.get(d.channel or "", d.channel), timeline=timeline(db, tenant_id, order_id=order.id))
    return out
