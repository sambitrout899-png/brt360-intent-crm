"""Customer self-care on the portal - what a signed-in customer sees and does for themselves (TM Forum / eTOM
customer self-management: service, billing, problem and order handling).

Everything here is the signed-in customer's own: every service, line, bill and order is looked up through the
customer (never by an id alone) and every change runs through the same intent a CSR uses, so its rules, approvals,
retention window, fulfilment and audit apply exactly as on the CSR desk:

  services   each installed service (asset) with its plan, options, address, recorded details and the asset-based
             order in progress on it; changed from the asset only (INT-107): change plan, change options, move
             (fixed line), suspend, resume, disconnect - priced first (abo_service.preview)
  mobile     each line's balance, validity, what is left of its packs, barrings and roaming; recharge (INT-129),
             add a pack (INT-130), change plan (INT-142), roaming (INT-140), bar / unbar (INT-139)
  bills      balance, what is overdue, the next bill so far, every bill explained (INT-90's story) and as a PDF,
             payments, usage by month; pay (INT-85)
  orders     each order with its progress; a change order not yet past its point of no return can be cancelled (INT-110)
  shop       consumers order a new connection from the catalog (INT-104, channel web) - businesses through their
             Account Manager
  support    a ticket about a service (INT-10, linked to that service)
"""

from __future__ import annotations

import json
import secrets
from typing import Any

from sqlalchemy.orm import Session

from app.models.portal import PortalAccount


class SelfCareError(ValueError):
    pass


# ---------------------------------------------------------------- whose is it


def _party(db: Session, account: PortalAccount):
    from app.models.crm import Party

    return db.get(Party, account.party_id)


def _assets(db: Session, account: PortalAccount) -> list:
    from app.crm_core import fs_service

    try:
        return fs_service.assets_of_party(db, account.tenant_id, account.party_id)
    except Exception:  # noqa: BLE001 - no service accounts yet
        return []


def own_asset(db: Session, account: PortalAccount, asset_id: Any):
    try:
        wanted = int(asset_id)
    except (TypeError, ValueError):
        raise SelfCareError("Pick one of your services") from None
    found = next((a for a in _assets(db, account) if a.id == wanted), None)
    if found is None:
        raise SelfCareError("That service isn't on your account")
    return found


def _lines(db: Session, account: PortalAccount) -> list:
    from app.models.mobile import MbLine

    return (db.query(MbLine).filter(MbLine.tenant_id == account.tenant_id, MbLine.party_id == account.party_id,
                                    MbLine.status != "terminated").order_by(MbLine.id).all())


def own_line(db: Session, account: PortalAccount, msisdn: Any):
    from app.crm_core import comm_mobile

    digits = comm_mobile.norm_msisdn(msisdn)
    found = next((m for m in _lines(db, account) if digits and comm_mobile.norm_msisdn(m.msisdn).endswith(digits[-10:])), None)
    if found is None:
        raise SelfCareError("That mobile number isn't on your account")
    return found


def own_order(db: Session, account: PortalAccount, order_id: Any):
    from app.models.orders import Order

    try:
        order = db.get(Order, int(order_id))
    except (TypeError, ValueError):
        order = None
    if order is None or order.tenant_id != account.tenant_id or order.party_id != account.party_id:
        raise SelfCareError("That order isn't on your account")
    return order


def own_invoice(db: Session, account: PortalAccount, number: Any):
    from app.crm_core import comm_billing

    try:
        inv = comm_billing.invoice_of(db, account.tenant_id, str(number or ""), account.party_id)
    except ValueError:
        inv = None
    if inv is None or inv.party_id != account.party_id or inv.tenant_id != account.tenant_id:
        raise SelfCareError("That bill isn't on your account")
    return inv


def _run(db: Session, account: PortalAccount, code: str, entities: dict[str, Any]) -> dict[str, Any]:
    from app.crm_core import portal_service

    return portal_service._run(db, account.tenant_id, code, entities)


def _iso(value: Any) -> Any:
    return value.isoformat() if hasattr(value, "isoformat") else value


def _status(value: Any) -> str:
    return str(getattr(value, "value", value) or "")


# ---------------------------------------------------------------- services


def _product_lines(db: Session, tenant_id: int, offering) -> set[str]:
    from app.models.catalog import ProductSpecification

    if offering is None:
        return set()
    names = [n.strip() for n in (offering.composition or "").split(",") if n.strip()]
    return {s.product_line for s in db.query(ProductSpecification).filter(ProductSpecification.tenant_id == tenant_id,
                                                                           ProductSpecification.name.in_(names or [""]))}


def _plan_choices(db: Session, account: PortalAccount, current: str) -> list[dict[str, Any]]:
    """Other products of the same family the customer can move this service to (an upgrade or a downgrade)."""
    from app.crm_core import comm_mobile, page_service
    from app.crm_core import product_config_service as pc
    from app.crm_core import product_model_service as pm

    tid = account.tenant_id
    party = _party(db, account)
    mine = pm.offering_of(db, tid, current)
    family = _product_lines(db, tid, mine)
    if mine is None or not family:
        return []
    price_list = pc.price_list_for(db, tid, party)
    out = []
    segment = page_service.segment_of(party.profile.segment) if party is not None and party.profile else None
    for name in page_service.offerings_for_segment(db, tid, segment or ("B2C" if account.kind == "b2c" else "B2B")):
        if name.lower() == current.lower():
            continue
        off = pm.offering_of(db, tid, name)
        if off is None or comm_mobile.product_kind(db, tid, off) is not None or not (_product_lines(db, tid, off) & family):
            continue
        out.append({"name": off.name, "price": round(float(pc.base_price(db, tid, price_list, off)[0] or 0), 2)})
    return sorted(out, key=lambda x: x["price"])


def _options(definition: dict[str, Any], picks: dict[str, Any]) -> list[dict[str, Any]]:
    """The service's own options the customer may change (priced attributes with a list of values)."""
    from app.crm_core import product_config_service as pc

    out = []
    for a in definition.get("attributes") or []:
        if not a.get("affects_price") or not a.get("values") or pc.at_installation(a) or a.get("component"):
            continue
        current = next((v for k, v in picks.items() if pc._key(k) == pc._key(a["name"])), a.get("default"))
        impacts = {str(i.get("value")): i for i in a.get("price_impacts") or []}
        out.append({"name": a["name"], "unit": a.get("unit") or "", "current": current,
                    "values": [{"value": v, "extra": (impacts.get(str(v)) or {}).get("amount") if (impacts.get(str(v)) or {}).get("type") == "flat" else None}
                               for v in a["values"]]})
    return out


_HIDDEN_DETAILS = {"price", "definition"}


def _service(db: Session, account: PortalAccount, asset, line_of_asset: dict[int, Any], detail: bool = False) -> dict[str, Any]:
    from app.crm_core import abo_service, fs_service

    tid = account.tenant_id
    data = json.loads(asset.instance_json or "{}")
    conf = data.get("configuration") or {}
    line = line_of_asset.get(asset.id)
    mobile = line is not None or fs_service.is_mobile_asset(db, tid, asset)
    status = _status(asset.status)
    busy = abo_service.in_flight(db, tid, asset)
    product = data.get("offering_name") or fs_service.product_of(db, asset) or "Service"
    out: dict[str, Any] = {
        "id": asset.id, "product": product, "identifier": asset.identifier or "", "kind": "mobile" if mobile else "fixed",
        "status": status, "monthly": round(float(data.get("net_unit_price") or 0) * float(data.get("quantity") or 1), 2),
        "address": str(data.get("site") or ""), "msisdn": line.msisdn if line is not None else None,
        "in_progress": busy, "promotion": (data.get("promotion") or {}).get("name") if isinstance(data.get("promotion"), dict) else None,
        "commitment_end": (data.get("promotion") or {}).get("commitment_end") if isinstance(data.get("promotion"), dict) else None,
    }
    can: list[str] = []
    if busy is None:
        if status == "active":
            can += ["product_change", "modify", "suspend", "disconnect"] + ([] if mobile else ["relocate"])
        elif status == "suspended":
            can += ["resume", "disconnect"]
    out["can"] = can
    if detail:
        out["options"] = _options(data.get("definition") or {}, conf.get("pricing") or {})
        out["plans"] = [] if mobile else _plan_choices(db, account, product)
        if not out["options"]:
            out["can"] = [c for c in out["can"] if c != "modify"]
        if not out["plans"]:
            out["can"] = [c for c in out["can"] if c != "product_change"]
        tech = conf.get("technical") or {}
        out["details"] = [{"name": str(k).replace("_", " ").capitalize(), "value": v} for k, v in tech.items()
                          if v not in (None, "", [], {}) and not isinstance(v, (dict, list)) and k not in _HIDDEN_DETAILS][:12]
        out["chosen"] = [{"name": k, "value": v} for k, v in (conf.get("pricing") or {}).items() if v not in (None, "") and not isinstance(v, (dict, list))]
        out["history"] = [{"order_id": h.get("order_id"), "status": h.get("status"),
                           "action": abo_service.ORDER_ACTIONS.get(h["operation"], h["operation"]) if h.get("operation") else "Installed"}
                          for h in asset.order_history if h.get("order_id")][-8:]
    return out


def services(db: Session, account: PortalAccount, detail: bool = False) -> list[dict[str, Any]]:
    lines = {m.asset_id: m for m in _lines(db, account) if m.asset_id}
    return [_service(db, account, a, lines, detail) for a in _assets(db, account)]


def service(db: Session, account: PortalAccount, asset_id: Any) -> dict[str, Any]:
    asset = own_asset(db, account, asset_id)
    lines = {m.asset_id: m for m in _lines(db, account) if m.asset_id}
    out = _service(db, account, asset, lines, detail=True)
    if out["msisdn"]:
        out["line"] = line(db, account, out["msisdn"])
    return out


SELF_CHANGES = {"modify", "product_change", "suspend", "resume", "disconnect", "relocate"}
_CHANGE_VALUES = ("offering_name", "pricing_attributes", "target_site", "due_date", "reason")


def _change_values(values: dict[str, Any]) -> dict[str, Any]:
    clean = {k: values[k] for k in _CHANGE_VALUES if values.get(k) not in (None, "", {})}
    if "pricing_attributes" in clean and not isinstance(clean["pricing_attributes"], dict):
        clean.pop("pricing_attributes")
    return clean


def _operation(asset, operation: str) -> str:
    from app.crm_core import abo_service

    op = abo_service.operation_of(operation)
    if op not in SELF_CHANGES:
        raise SelfCareError("That change can't be made online - raise a ticket and we'll help")
    return op


def price_change(db: Session, account: PortalAccount, asset_id: Any, operation: str, values: dict[str, Any]) -> dict[str, Any]:
    """What the change would do - its new monthly price and any one-time charge - without placing it."""
    from app.crm_core import abo_service

    asset = own_asset(db, account, asset_id)
    op = _operation(asset, operation)
    shown = abo_service.preview(db, account.tenant_id, asset.id, op, _change_values(values))
    return {k: shown.get(k) for k in ("operation", "operation_label", "offering_name", "current_monthly", "new_monthly", "monthly_change",
                                       "direction", "promotion_penalty", "commitment_end", "site", "previous_site")} | {
        "one_time": (shown.get("totals") or {}).get("one_time"), "lines": shown.get("order_lines") or []}


def change(db: Session, account: PortalAccount, asset_id: Any, operation: str, values: dict[str, Any]) -> dict[str, Any]:
    """The change ordered on the service (INT-107) - a new asset-based order, as from the CSR desk."""
    asset = own_asset(db, account, asset_id)
    op = _operation(asset, operation)
    clean = _change_values(values)
    if op == "relocate" and not str(clean.get("target_site") or "").strip():
        raise SelfCareError("Give the new address")
    if op == "disconnect" and values.get("keep"):
        clean["decision"] = "retain"
    out = _run(db, account, "INT-107", {"asset_id": asset.id, "asset_operation": op, **clean})
    keys = ("order_id", "operation", "operation_label", "status", "new_monthly", "monthly_change", "direction", "retention_window_deadline",
            "retained", "route", "quote_id", "suspension_grace_deadline", "promotion_penalty", "due_date")
    return {k: out[k] for k in keys if k in out}


# ---------------------------------------------------------------- mobile lines


def line(db: Session, account: PortalAccount, msisdn: Any) -> dict[str, Any]:
    from app.crm_core import comm_mobile

    m = own_line(db, account, msisdn)
    view = comm_mobile.line_out(db, m, full=True)
    keep = ("msisdn", "plan", "payment_type", "status", "barrings", "roaming", "balance", "valid_until", "credit_limit", "cycle_spend",
            "remaining", "sim_type", "asset_id")
    out = {k: _iso(view.get(k)) for k in keep}
    out["packs"] = [{k: _iso(p.get(k)) for k in ("name", "kind", "valid_to", "remaining", "auto_renew", "price")} for p in view.get("packs") or []]
    out["recent"] = [{"action": h["action"], "summary": h["summary"], "at": _iso(h["at"])} for h in (view.get("history") or [])[:8]]
    cat = comm_mobile.catalog(db, account.tenant_id)
    segment_ok = lambda p: (p.get("segment") or "") in ("", "B2C") or account.kind == "b2b"  # noqa: E731
    out["plans"] = [{"name": p["name"], "price": p["price"], "validity_days": p["validity_days"], "allowance": p["allowance"]}
                    for p in cat["plans"] if p["payment_type"] == m.payment_type and p["name"] != m.plan and segment_ok(p)]
    out["packs_on_sale"] = [{"name": p["name"], "kind": p["kind"], "price": p["price"], "validity_days": p["validity_days"],
                             "allowance": p["allowance"]} for p in cat["packs"] if segment_ok(p)]
    return out


LINE_ACTIONS = {
    "recharge": "INT-129", "pack": "INT-130", "plan": "INT-142", "roaming": "INT-140", "bar": "INT-139",
}
# what a customer may bar or unbar themselves - lifting a lost / stolen barring needs the identity check at a store or the CSR
SELF_BARRINGS = {"lost_stolen": "bar", "international": "both", "premium": "both", "data": "both"}


def line_action(db: Session, account: PortalAccount, msisdn: Any, action: str, values: dict[str, Any]) -> dict[str, Any]:
    m = own_line(db, account, msisdn)
    code = LINE_ACTIONS.get(action)
    if code is None:
        raise SelfCareError("That can't be done online")
    e: dict[str, Any] = {"msisdn": m.msisdn}
    if action == "recharge":
        e.update(amount=values.get("amount"), payment_method=_method(values.get("payment_method")), reference=_reference())
    elif action == "pack":
        e.update(pack=values.get("pack"), action="add")
    elif action == "plan":
        e.update(plan=values.get("plan"))
    elif action == "roaming":
        e.update(action="on" if values.get("on") else "off")
    elif action == "bar":
        barring = str(values.get("barring") or "")
        unbar = not values.get("on")
        allowed = SELF_BARRINGS.get(barring)
        if allowed is None or (unbar and allowed != "both"):
            raise SelfCareError("A lost or stolen barring is lifted at a store or by our support team, with an ID check"
                                if barring == "lost_stolen" else "That barring can't be changed online")
        e.update(action="unbar" if unbar else "bar", barring=barring, reason=str(values.get("reason") or "Asked by the customer on the portal"))
    out = _run(db, account, code, e)
    return {"done": True, "result": {k: _iso(v) for k, v in out.items() if not isinstance(v, (dict, list)) or k in ("barrings",)},
            "line": line(db, account, m.msisdn)}


# ---------------------------------------------------------------- bills


PAY_METHODS = {"upi": "upi", "net_banking": "net_banking", "wallet": "wallet", "card": "credit_card"}


def _method(raw: Any) -> str:
    method = PAY_METHODS.get(str(raw or "upi").lower())
    if method is None:
        raise SelfCareError("Pay by UPI, net banking, a wallet or your card on file")
    return method


def _reference() -> str:
    return f"WEB-{secrets.token_hex(4).upper()}"


def billing(db: Session, account: PortalAccount) -> dict[str, Any]:
    from app.crm_core import comm_billing, comm_service as cs

    tid, pid = account.tenant_id, account.party_id
    try:
        s = comm_billing.summary(db, tid, pid, all_records=True)
    except Exception:  # noqa: BLE001 - billing not set up: the portal still opens
        return {"balance": 0, "overdue": 0, "invoices": [], "payments": [], "usage": [], "next_bill": None, "allowances": []}
    try:
        nxt = comm_billing.unbilled(db, tid, pid)
        next_bill = {k: _iso(nxt.get(k)) for k in ("period_start", "period_end", "next_invoice_date", "recurring", "non_recurring", "usage", "surcharges", "total")}
    except Exception:  # noqa: BLE001
        next_bill = None
    invoices = [{k: _iso(i.get(k)) for k in ("invoice_number", "period_start", "period_end", "issue_date", "due_date", "total", "paid",
                                             "balance_due", "status", "recurring", "one_time", "usage", "taxes")} for i in s.get("invoices", [])]
    open_ = [i for i in invoices if float(i["balance_due"] or 0) > 0]
    profile = cs.primary_profile(db, tid, pid)
    return {
        "balance": s.get("balance") or 0, "overdue": s.get("overdue") or 0, "invoices": invoices,
        "due_date": min((i["due_date"] for i in open_ if i["due_date"]), default=None),
        "payments": [{"number": p["payment_number"], "amount": p["amount"], "method": str(p["method"]).replace("_", " "), "status": p["status"],
                      "at": _iso(p["received_at"]), "bills": [a["invoice_number"] for a in p["applied"]]} for p in s.get("payments", [])[:24]],
        "usage": s.get("usage_history") or [],
        "allowances": [{k: _iso(a.get(k)) for k in ("name", "event_type", "unit", "granted", "used", "remaining")} for a in s.get("balance_groups") or []],
        "next_bill": next_bill,
        "card_on_file": profile.card_last4 if profile and profile.card_last4 and not profile.card_blocked else None,
        "bill_media": profile.bill_media if profile else None,
    }


def bill(db: Session, account: PortalAccount, number: str) -> dict[str, Any]:
    """One bill explained in plain words (the bill story of INT-90) with its lines and how it compares."""
    from app.crm_core import comm_billing

    inv = own_invoice(db, account, number)
    facts = comm_billing.explain(db, account.tenant_id, {"invoice": inv.invoice_number, "party_id": account.party_id})
    full = facts["invoice"]
    return {"invoice": {k: _iso(full.get(k)) for k in ("invoice_number", "period_start", "period_end", "issue_date", "due_date", "recurring",
                                                        "one_time", "usage", "adjustments", "taxes", "total", "paid", "credited", "balance_due", "status")},
            "lines": [{k: x.get(k) for k in ("kind", "description", "service", "quantity", "amount")} for x in full.get("lines") or []],
            "explanation": facts.get("explanation"), "changes": facts.get("changes") or [],
            "previous": {k: _iso((facts.get("previous") or {}).get(k)) for k in ("invoice_number", "total")} if facts.get("previous") else None,
            "top_destinations": facts.get("top_destinations") or []}


def bill_pdf(db: Session, account: PortalAccount, number: str) -> tuple[str, bytes]:
    from app import documents, report_design

    data = bill(db, account, number)
    inv = data["invoice"]
    party = _party(db, account)
    money = lambda x: f"Rs {float(x or 0):,.2f}"  # noqa: E731 - the PDF fonts have no rupee sign
    summary = [f"Bill {inv['invoice_number']} for {party.name if party else ''}",
               f"Period {inv['period_start']} to {inv['period_end']} - issued {inv['issue_date']}, due {inv['due_date']}",
               f"Total {money(inv['total'])} - paid {money(inv['paid'])} - due {money(inv['balance_due'])} ({str(inv['status']).replace('_', ' ')})"]
    story = data.get("explanation") or {}
    if story.get("headline"):
        summary += ["", str(story["headline"])] + [f"- {p}" for p in story.get("points") or []]
    rows = [[x["description"] or x["kind"], x.get("service") or "", x.get("quantity") or "", money(x["amount"])] for x in data["lines"]]
    rows += [["Taxes", "", "", money(inv["taxes"])], ["Total", "", "", money(inv["total"])]]
    pdf = documents.table_pdf(f"Bill {inv['invoice_number']}", f"{inv['period_start']} to {inv['period_end']}",
                              ["Item", "Service", "Qty", "Amount"], rows, summary=summary, widths=[0.5, 0.25, 0.08, 0.17],
                              brand=report_design.brand(db, account.tenant_id))
    return f"{inv['invoice_number']}.pdf", pdf


def pay(db: Session, account: PortalAccount, values: dict[str, Any]) -> dict[str, Any]:
    """A payment on the account (INT-85) - the bill named, else the oldest bills first."""
    from app.crm_core import comm_billing

    e: dict[str, Any] = {"party_id": account.party_id, "payment_method": _method(values.get("method")), "reference": _reference(),
                         "location": "Customer portal"}
    if values.get("invoice"):
        e["invoice"] = own_invoice(db, account, values["invoice"]).invoice_number
    if values.get("amount") not in (None, ""):
        try:
            amount = round(float(values["amount"]), 2)
        except (TypeError, ValueError):
            raise SelfCareError("Enter the amount to pay") from None
        if amount <= 0:
            raise SelfCareError("Enter the amount to pay")
        e["amount"] = amount
    out = _run(db, account, "INT-85", e)
    return {"confirmation": out.get("confirmation"), "amount": (out.get("payment") or {}).get("amount"),
            "balance": comm_billing.balance(db, account.tenant_id, account.party_id)}


# ---------------------------------------------------------------- orders


_STEPS = [("placed", "Order placed"), ("confirmed", "Confirmed"), ("in_progress", "Being set up"), ("done", "Completed")]


def _progress(order, om_status: str | None) -> list[dict[str, Any]]:
    status = _status(order.status)
    if status in ("cancelled", "rejected"):
        return [{"key": "placed", "label": "Order placed", "status": "done"}, {"key": "cancelled", "label": status.capitalize(), "status": "stopped"}]
    reached = 3 if status == "completed" else 2 if status in ("activating", "active", "changed") else \
        1 if (om_status or "") not in ("", "pending") or status in ("pending_approval",) else 0
    return [{"key": k, "label": label, "status": "done" if i < reached or (i == reached == 3) else "current" if i == reached else "upcoming"}
            for i, (k, label) in enumerate(_STEPS)]


def _order_row(db: Session, account: PortalAccount, order, actions: dict[int, tuple], detail_of: Any = None) -> dict[str, Any]:
    from app.crm_core import om_service as om

    d = detail_of or om.order_detail(db, account.tenant_id, order)
    action, asset_id = actions.get(order.id, (None, None))
    kind = action or {"new": "New connection", "change": "Change", "cancel": "Cancellation", "suspend": "Suspension"}.get(
        _status(order.order_type), _status(order.order_type).capitalize())
    products = [om._offering_name(db, i.product_offering_id) for i in order.items]
    status = _status(order.status)
    return {"id": order.id, "number": d.order_number if d else str(order.id), "kind": kind, "asset_id": asset_id,
            "products": [p for p in products if p], "status": status, "monthly": order.monthly_price,
            "created_at": _iso(getattr(order, "created_at", None)), "open": status not in ("completed", "cancelled", "rejected", "terminated"),
            "on_hold": bool(getattr(d, "hold", False))}


def orders(db: Session, account: PortalAccount, limit: int = 30) -> list[dict[str, Any]]:
    from app.crm_core import abo_service
    from app.models.orders import Order

    rows = (db.query(Order).filter(Order.tenant_id == account.tenant_id, Order.party_id == account.party_id)
            .order_by(Order.id.desc()).limit(limit).all())
    actions = abo_service.order_actions(db, account.tenant_id, [o.id for o in rows])
    return [_order_row(db, account, o, actions) for o in rows]


def order(db: Session, account: PortalAccount, order_id: Any) -> dict[str, Any]:
    from app.crm_core import abo_service, om_service as om, ponr_service

    o = own_order(db, account, order_id)
    tid = account.tenant_id
    v = om.order_view(db, tid, o)
    row = _order_row(db, account, o, abo_service.order_actions(db, tid, [o.id]))
    journey = v.get("journey") or None
    past_ponr = ponr_service.has_reached_ponr(db, tid, "order", _status(o.status))
    row.update(
        om_status=v.get("om_status"), hold_reason=v.get("hold_reason") if v.get("hold") else None,
        installation_address=v.get("installation_address"), channel=v.get("channel_label"),
        totals={k: (v.get("totals") or {}).get(k) for k in ("recurring", "one_time", "due_now")},
        lines=[{"product": x["product_name"], "quantity": x["quantity"], "action": x["action_code"], "price": x["net_price"],
                "price_type": x["price_type"], "status": x["status"]} for x in v.get("lines") or []],
        milestones=[{"label": m["label"], "at": _iso(m["reached_at"])} for m in v.get("milestones") or []],
        shipments=[{k: _iso(s.get(k)) for k in ("carrier", "tracking_number", "status", "shipped_at", "delivered_at")} for s in v.get("shipments") or []],
        progress=([{"key": s["key"], "label": s["label"], "status": s["status"]} for s in journey["stages"] if s["status"] != "skipped"]
                  if journey and journey.get("stages") else _progress(o, v.get("om_status"))),
        can_cancel=abo_service.change_of_order(db, tid, o) is not None and not past_ponr,
    )
    return row


def cancel_change(db: Session, account: PortalAccount, order_id: Any) -> dict[str, Any]:
    from app.crm_core import abo_service

    o = own_order(db, account, order_id)
    if abo_service.change_of_order(db, account.tenant_id, o) is None:
        raise SelfCareError("Only a change to a service that hasn't been carried out yet can be cancelled online")
    _run(db, account, "INT-110", {"order_id": o.id, "reason": "Cancelled by the customer on the portal"})
    return order(db, account, o.id)


# ---------------------------------------------------------------- shop (new connection)


def catalog(db: Session, account: PortalAccount) -> list[dict[str, Any]]:
    """What a consumer can order online - home services and mobile plans sold to consumers, priced for them."""
    from app.crm_core import comm_mobile, page_service, product_content
    from app.crm_core import product_config_service as pc
    from app.crm_core import product_model_service as pm

    if account.kind != "b2c":
        return []
    tid = account.tenant_id
    party = _party(db, account)
    names = page_service.offerings_for_segment(db, tid, "B2C")
    try:
        ok, _ = pm.eligible(db, tid, names, party)
    except Exception:  # noqa: BLE001 - eligibility rules unreadable: show the segment's products
        ok = names
    content = product_content.content_many(db, tid)
    price_list = pc.price_list_for(db, tid, party)
    out = []
    for name in ok:
        off = pm.offering_of(db, tid, name)
        if off is None:
            continue
        kind = comm_mobile.product_kind(db, tid, off)
        if kind not in (None, "plan"):
            continue  # packs and add-ons are bought on a line
        c = content.get(off.name.lower()) or {}
        item: dict[str, Any] = {"name": off.name, "kind": "mobile" if kind == "plan" else "home",
                                "price": round(float(pc.base_price(db, tid, price_list, off)[0] or 0), 2),
                                "features": [{"title": f["title"], "detail": f.get("detail") or ""} for f in c.get("features") or []][:6],
                                "image_id": next((i["id"] for i in c.get("images") or []), None)}
        if kind == "plan":
            prof = comm_mobile.profile(db, tid, off.name, party=party) or {}
            item.update(payment_type=prof.get("payment_type"), validity_days=prof.get("validity_days"), allowance=prof.get("allowance") or {})
        out.append(item)
    return sorted(out, key=lambda x: (x["kind"], x["price"]))


def new_connection(db: Session, account: PortalAccount, values: dict[str, Any]) -> dict[str, Any]:
    """A consumer orders a new connection (INT-104 on the web channel): feasibility at the address, eligibility,
    Presales for a fixed-line install - then fulfilment, as a store order."""
    if account.kind != "b2c":
        raise SelfCareError("Business orders are placed with your Account Manager")
    name = str(values.get("offering_name") or "").strip()
    offer = next((c for c in catalog(db, account) if c["name"].lower() == name.lower()), None)
    if offer is None:
        raise SelfCareError("Pick a plan from the shop")
    e: dict[str, Any] = {"party_id": account.party_id, "products": [{"offering_name": offer["name"], "quantity": 1}], "order_channel": "web",
                         "channel_reference": _reference()}
    address = str(values.get("installation_address") or "").strip()
    if offer["kind"] == "home":
        if len(address) < 10:
            raise SelfCareError("Give the full address where the service is installed")
        e["installation_address"] = address
    elif offer.get("payment_type") == "prepaid" and offer["price"] > 0:
        e.update(initial_recharge=values.get("initial_recharge") or offer["price"], payment_method=_method(values.get("payment_method")))
    if values.get("sim_type") in ("esim", "physical"):
        e["sim_type"] = values["sim_type"]
    out = _run(db, account, "INT-104", e)
    keep = ("order_id", "order_number", "feasibility", "held", "note", "msisdn", "om_status", "esim_activation_codes")
    return {k: out[k] for k in keep if k in out}


# ---------------------------------------------------------------- support


TICKET_TOPICS = {
    "no_service": "No service", "slow": "Slow or dropping connection", "device": "Router, SIM or device problem",
    "billing": "Billing question", "move": "Moving or address change", "other": "Something else",
}


def tickets(db: Session, account: PortalAccount) -> list[dict[str, Any]]:
    from app.models.assurance import TroubleTicket

    rows = (db.query(TroubleTicket).filter(TroubleTicket.tenant_id == account.tenant_id, TroubleTicket.party_id == account.party_id)
            .order_by(TroubleTicket.id.desc()).limit(30).all())
    out = []
    for t in rows:
        wos = list(getattr(t, "work_orders", None) or [])
        out.append({"id": t.id, "status": t.status, "category": t.category, "priority": t.priority, "description": (t.description or "")[:400],
                    "created_at": _iso(t.created_at), "updated_at": _iso(t.updated_at),
                    "visits": [{"status": _status(getattr(w, "status", "")), "at": _iso(getattr(w, "created_at", None))} for w in wos][:3]})
    return out


def raise_ticket(db: Session, account: PortalAccount, description: str, topic: str = "", asset_id: Any = None) -> dict[str, Any]:
    from app.models.crm import Party

    text = (description or "").strip()
    if len(text) < 10:
        raise SelfCareError("Tell us a little more about the problem")
    asset = own_asset(db, account, asset_id) if asset_id not in (None, "") else None
    lead = TICKET_TOPICS.get(topic or "")
    if lead or asset is not None:
        about = f" - {json.loads(asset.instance_json or '{}').get('offering_name') or asset.identifier}" if asset is not None else ""
        text = f"[{lead or 'Service'}{about}] {text}"
    party = db.get(Party, account.party_id)
    e: dict[str, Any] = {"description": text[:2000], "party_id": party.id, "company_name": party.name,
                         "sla_class": "enterprise" if account.kind == "b2b" else "standard"}
    if asset is not None:
        e["asset_id"] = asset.id
    out = _run(db, account, "INT-10", e)
    return {"ticket_id": out["ticket_id"], "priority": out.get("priority")}


# ---------------------------------------------------------------- the home page


def overview(db: Session, account: PortalAccount) -> dict[str, Any]:
    """Everything the home page shows in one read."""
    from app.crm_core import portal_service

    party = _party(db, account)
    svc = services(db, account)
    lines = [{"msisdn": m.msisdn, "plan": m.plan or "", "payment_type": m.payment_type, "status": m.status, "balance": round(float(m.balance or 0), 2),
              "valid_until": _iso(m.valid_until), "asset_id": m.asset_id} for m in _lines(db, account)]
    bills = billing(db, account)
    profile = {"name": party.name if party else "", "email": party.email if party else "", "phone": party.phone if party else "",
               "brt_id": getattr(party, "brt_id", None)} if party else {}
    return {"account": portal_service.account_out(db, account), "profile": profile, "services": svc, "lines": lines,
            "orders": orders(db, account), "tickets": tickets(db, account), "bills": bills,
            "topics": [{"key": k, "label": v} for k, v in TICKET_TOPICS.items()], "can_shop": account.kind == "b2c"}
