"""The B2C consumer order journey - eTOM Order Handling, step by step (app/etom.py has the stages and the eTOM elements).

    INT-104  raise the consumer order            (the order and its lines - nothing checked or submitted yet)
    INT-160  configure the product               attributes, discount, SIM type (mobile), prepaid / postpaid (fixed)
    INT-36   discount approval                   only when the approval setup asks for one (Admin -> Approvals)
    INT-161  check feasibility                   fixed: the site - Presales' check when the map says so (INT-159);
                                                 mobile: coverage, a free number and SIM stock
    INT-162  reserve                             mobile: the MSISDN and the SIM (ICCID / IMSI) picked from Inventory;
                                                 fixed: the network resources at the site
    INT-163  advance payment                     prepaid: the first period and one-time charges, paid before activation;
                                                 postpaid: the credit authorisation, decided when the stage is reached
    INT-164  activate                            the order is submitted and the fulfilment pattern for its kind of service
                                                 and payment runs it (mobile: SOM takes the reserved number and SIM;
                                                 fixed: SOM / TOM - installation, test)
    INT-165  ship the SIM                        a physical SIM sold on a remote channel; in a store it is handed over
             complete                            when fulfilment completes the order

The Functional Map's "Order journey" switch on B2C New Connect turns it on (BRT's default) or back to the one-step order.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app import etom
from app.models.order_mgmt import B2cJourney
from app.timeutils import utcnow

DISCOUNT_GATE = "journey_discount"
STORE_CHANNELS = {"store", "retail_pos"}


def _j(raw: str | None, default: Any) -> Any:
    try:
        value = json.loads(raw or "")
    except ValueError:
        return default
    return value if isinstance(value, type(default)) else default


def guided(db: Session, tenant_id: int) -> bool:
    from app import capabilities

    return (capabilities.service("map.process_option")(db, tenant_id, "b2c", "order_journey") or "guided") == "guided"


def of(db: Session, order_id: int) -> B2cJourney | None:
    return db.query(B2cJourney).filter(B2cJourney.order_id == order_id).first()


def _journey(db: Session, tenant_id: int, order_id: Any) -> tuple[Any, B2cJourney]:
    from app.crm_core import om_service as om

    order = om.order_of(db, tenant_id, order_id)
    j = of(db, order.id)
    if j is None:
        raise ValueError(f"Order {order.id} isn't on the consumer order journey")
    return order, j


def _need(j: B2cJourney, stage: str, order) -> None:
    if j.stage != stage:
        now = etom.stage_label(j.stage, j.service_type, j.payment_type)
        raise ValueError(f"Order {order.id} is at “{now}” - {etom.stage_label(stage, j.service_type, j.payment_type).lower()} comes "
                         + ("later" if etom.STAGE_KEYS.index(stage) > etom.STAGE_KEYS.index(j.stage) else "earlier and is done"))


def _done(j: B2cJourney, stage: str, note: str = "", by: int | None = None) -> None:
    done = [d for d in _j(j.done_json, []) if d.get("stage") != stage]
    done.append({"stage": stage, "at": utcnow().isoformat(timespec="seconds") + "Z", "by": by, "note": note[:300]})
    j.done_json = json.dumps(done)


def _actor(entities: dict[str, Any]) -> int | None:
    return int(entities["_actor_user_id"]) if entities.get("_actor_user_id") else None


def _shipping_needed(j: B2cJourney, channel: str | None) -> bool:
    return j.service_type == "mobile" and j.sim_type != "esim" and (channel or "store") not in STORE_CHANNELS


# ---------------------------------------------------------------- 1. raise the consumer order (INT-104)


def capture(db: Session, tenant_id: int, party, channel: str, address: str, services: list[tuple[str, int]], others: list[tuple[str, int]],
            entities: dict[str, Any]) -> dict[str, Any]:
    from app.crm_core import account_hierarchy, b2c_order_service as b2c, comm_mobile, instance_service, om_service as om
    from app.crm_core import product_config_service as pc, product_model_service as pm
    from app.integration import order_adapter
    from app.models.orders import OrderType
    from app.orchestration import fulfillment_engine
    from app.orchestration.actions_prospect import check_products

    plans = [(n, q) for n, q in services if comm_mobile.product_kind(db, tenant_id, comm_mobile.offering_of(db, tenant_id, n)) == "plan"]
    if plans and len(plans) < len(services):
        raise ValueError("Order the mobile plan and the fixed-line service separately - each has its own journey (fulfilment, payment)")
    services = check_products(db, tenant_id, party, services)  # sold to B2C, and the customer is eligible
    price_list = pc.price_list_for(db, tenant_id, party)
    priced = []
    for name, qty in services:
        off = pm.offering_of(db, tenant_id, name)
        unit, _ = pc.base_price(db, tenant_id, price_list, off, qty)
        priced.append((off, qty, round(float(unit or 0), 2)))
    accounts = account_hierarchy.resolve(db, tenant_id, party, entities, f"{priced[0][0].name} Service")
    order = order_adapter.create_order(db, tenant_id=tenant_id, party_id=party.id, service_account_id=accounts.service_account.id,
                                       quote_id=None, order_type=OrderType.new, monthly_price=round(sum(u * q for _, q, u in priced), 2))
    account_hierarchy.stamp(order, accounts)
    sim_type = ""
    for off, qty, unit in priced:
        item = order_adapter.add_order_item(db, order.id, off.id, qty)
        item.unit_price = item.net_unit_price = unit
        item.discount_pct = 0.0
        if plans:  # the line is activated from what the order line carries (comm_mobile.on_asset_installed)
            prof = comm_mobile.plan_of(db, tenant_id, off.name, party=party)
            sim_type = str(entities.get("sim_type") or prof.get("sim_type") or "physical").lower()
            inst = instance_service.take(db, tenant_id, "order", order.id, off.name, item_id=item.id)
            inst.configuration_json = json.dumps({"pricing": {}, "technical": {}, "quantity": qty,
                                                  "mobile": {"sim_type": sim_type, "order_channel": channel}})
    b2c.mark_consumer_order(order)
    d = om.order_detail(db, tenant_id, order)
    d.channel, d.channel_reference = channel, str(entities.get("channel_reference") or "")[:100] or None
    if not plans:  # a fixed line: the site given now - else the customer's own, carried through every later step
        from app.crm_core import feasibility_service

        d.installation_address = (address or feasibility_service.party_site(db, tenant_id, party.id)[0] or "")[:400] or None
    for name, qty in others:
        om.add_line(db, tenant_id, "order", order, name, qty)
    db.flush()
    service = "mobile" if plans else fulfillment_engine.service_type_of(db, order) or "fixed"
    payment = fulfillment_engine.payment_type_of(db, order, {}, service)
    if str(entities.get("payment_type") or "").lower() in ("prepaid", "postpaid") and service != "mobile":
        payment = str(entities["payment_type"]).lower()
    j = B2cJourney(tenant_id=tenant_id, order_id=order.id, service_type=service, payment_type=payment, sim_type=sim_type, stage="configure")
    db.add(j)
    _done(j, "capture", f"Raised on {b2c.CHANNELS.get(channel, channel)}", _actor(entities))
    db.flush()
    b2c.record(db, tenant_id, channel, "order_started", party.id, order.id, entities.get("channel_reference") or "",
               f"Order {d.order_number} raised on {b2c.CHANNELS[channel]} - consumer order journey", _actor(entities))
    return {"order_id": order.id, "order_number": d.order_number, "party_id": party.id, "channel": channel,
            "channel_label": b2c.CHANNELS[channel], "service_account_id": accounts.service_account.id, "journey": view(db, tenant_id, order),
            "feasibility": "to_check", "note": f"Order {d.order_number} raised - next: configure the product"}


# ---------------------------------------------------------------- 2. configure (INT-160) and 3. discount approval (INT-36)


def configure(db: Session, tenant_id: int, entities: dict[str, Any]) -> dict[str, Any]:
    from app.crm_core import approval_service, instance_service, product_config_service as pc
    from app.models.catalog import ProductOffering
    from app.models.crm import Party
    from app.models.product_config import OrderItemConfig

    order, j = _journey(db, tenant_id, entities.get("order_id"))
    if etom.STAGE_KEYS.index(j.stage) >= etom.STAGE_KEYS.index("activation"):
        raise ValueError(f"Order {order.id} is past configuration - it is at “{etom.stage_label(j.stage, j.service_type, j.payment_type)}”")
    party = db.get(Party, order.party_id)
    discount = float(entities.get("requested_discount_pct") or 0)
    if not 0 <= discount <= 100:
        raise ValueError("The discount is a percentage between 0 and 100")
    if j.service_type == "mobile" and entities.get("sim_type"):
        sim = str(entities["sim_type"]).lower().replace("-", "")
        if sim not in ("physical", "esim"):
            raise ValueError("SIM type: physical or eSIM")
        j.sim_type = sim
    if j.service_type != "mobile" and str(entities.get("payment_type") or "").lower() in ("prepaid", "postpaid"):
        j.payment_type = str(entities["payment_type"]).lower()
    target = str(entities.get("offering_name") or "").strip().lower()
    price_list = pc.price_list_for(db, tenant_id, party)
    total, lines = 0.0, []
    for i, item in enumerate(order.items):
        offering = db.get(ProductOffering, item.product_offering_id)
        mine = (offering.name.lower() == target) if target else i == 0  # the attributes are for the service named (else the first)
        row = db.query(OrderItemConfig).filter(OrderItemConfig.order_item_id == item.id).first()
        pricing = pc.loads(row.pricing_attributes_json) if row else {}
        technical = pc.loads(row.technical_attributes_json) if row else {}
        if mine:
            pricing.update(pc.selection(db, tenant_id, offering.name, entities.get("pricing_attributes") or {}))
            technical.update(pc.selection(db, tenant_id, offering.name, entities.get("technical_attributes") or {}))
        base, _ = pc.base_price(db, tenant_id, price_list, offering, item.quantity or 1)
        configured = pc.configure(db, tenant_id, offering.name, pricing, technical, base, party=party, price_list=price_list)
        if row is None:
            row = OrderItemConfig(order_item_id=item.id)
            db.add(row)
        row.pricing_attributes_json, row.technical_attributes_json = json.dumps(configured["pricing"]), json.dumps(configured["technical"])
        item.unit_price, item.discount_pct = configured["configured"], discount
        item.net_unit_price = round(configured["configured"] * (1 - discount / 100), 2)
        total += item.net_unit_price * (item.quantity or 1)
        lines += configured["lines"]
        inst = instance_service.get(db, tenant_id, "order", order.id, offering.name)
        if inst is not None:  # a mobile line takes its configuration (and SIM type) from the instance
            cfg = _j(inst.configuration_json, {})
            cfg.update(pricing=configured["pricing"], technical=configured["technical"])
            cfg.setdefault("mobile", {})["sim_type"] = j.sim_type or cfg.get("mobile", {}).get("sim_type") or "physical"
            inst.configuration_json, inst.price_json = json.dumps(cfg), json.dumps(configured, default=str)
    order.monthly_price = round(total, 2)
    from app.crm_core import b2c_order_service

    b2c_order_service.mark_consumer_order(order, discount)
    note = f"{order.monthly_price:,.2f}/month" + (f", {discount:g}% discount" if discount else "")
    _done(j, "configure", note, _actor(entities))
    rule = approval_service.resolve_monetary(db, tenant_id, "order", discount, "B2C", order.monthly_price) if discount else None
    out: dict[str, Any] = {"order_id": order.id, "monthly_price": order.monthly_price, "lines": lines, "discount_pct": discount}
    if approval_service.needs_approval(rule):
        existing = approval_service.get_chain_instance(db, "order", order.id, DISCOUNT_GATE)
        if existing is not None:
            existing.gate = f"{DISCOUNT_GATE}~{existing.id}"[:50]  # an earlier round stays on the audit trail
            db.flush()
        instance = approval_service.instantiate_chain(db, "order", order.id, rule, gate=DISCOUNT_GATE,
                                                      summary=f"Consumer order #{order.id}: {discount:g}% discount, {order.monthly_price:,.2f}/month",
                                                      requested_by_user_id=_actor(entities))
        j.approval_id, j.stage = instance.id, "approval"
        out.update(approval_id=instance.id, waiting_for=approval_service.waiting_for(instance),
                   note=f"The {discount:g}% discount needs approval ({rule.name}) - it waits for {approval_service.waiting_for(instance)}")
    else:
        j.approval_id, j.stage = None, "feasibility"
        out["note"] = "Configured - next: check feasibility"
    db.flush()
    return {**out, "journey": view(db, tenant_id, order)}


def approval_decided(db: Session, tenant_id: int, instance, execution_id=None) -> dict[str, Any]:
    """The discount approval decided (INT-36): approved - on to feasibility; turned down - back to configuration."""
    from app.models.crm import ApprovalStatus
    from app.models.orders import Order

    order = db.get(Order, instance.entity_id)
    j = of(db, order.id) if order is not None else None
    if j is None:
        return {}
    if instance.status == ApprovalStatus.approved:
        _done(j, "approval", "Discount approved")
        j.stage = "feasibility"
    elif instance.status == ApprovalStatus.rejected:
        j.stage = "configure"
        _done(j, "approval", "Discount turned down - configure the order again (a smaller discount)")
    db.flush()
    return {"order_id": order.id, "journey_stage": j.stage}


# ---------------------------------------------------------------- 4. feasibility (INT-161; Presales: INT-159)


def feasibility(db: Session, tenant_id: int, entities: dict[str, Any]) -> dict[str, Any]:
    from app.crm_core import b2c_order_service as b2c, feasibility_service, om_service as om, product_model_service as pm
    from app.models.catalog import ProductOffering
    from app.models.crm import Party

    order, j = _journey(db, tenant_id, entities.get("order_id"))
    _need(j, "feasibility", order)
    party = db.get(Party, order.party_id)
    d = om.order_detail(db, tenant_id, order)
    if j.service_type == "mobile":
        # Number feasibility - no site, no installation: can this customer have the plan, which numbers can they pick
        # (vanity and standard), and is there a SIM for it
        names = [db.get(ProductOffering, i.product_offering_id).name for i in order.items]
        _, why = pm.eligible(db, tenant_id, names, party)
        checks = [{"check": "Eligibility", "ok": not why, "detail": "; ".join(why.values()) or f"{party.name} can buy {', '.join(names)}"}]
        numbers = number_choices(db, tenant_id, order, str(entities.get("number_search") or ""))
        count = len(numbers["vanity"]) + len(numbers["standard"])
        searched = f" containing {entities['number_search']}" if entities.get("number_search") else ""
        checks.append({"check": "Numbers available", "ok": count > 0,
                       "detail": (f"{len(numbers['standard'])} standard, {len(numbers['vanity'])} vanity{searched} to choose from" if count
                                  else f"no free number{searched} in Inventory or the number range")})
        if j.sim_type != "esim":
            from app.crm_core import inventory_service as inv

            sims = inv.free_values(db, tenant_id, "sim", 1)
            kept = inv.managed(db, tenant_id, "sim")
            checks.append({"check": "SIM in stock", "ok": bool(sims) or not kept,
                           "detail": f"e.g. {sims[0]['value']}" if sims else
                           ("no free SIM in stock" if kept else "SIM stock isn't kept in Inventory - the SIM's ICCID is given at reservation")})
        else:
            checks.append({"check": "eSIM", "ok": True, "detail": "the eSIM profile is downloaded at activation - no stock needed"})
        feasibility_service.run_assessment(db, tenant_id, None, "", order_id=order.id, site_free=True)
        bad = [c for c in checks if not c["ok"]]
        if bad:
            raise ValueError("Not feasible: " + "; ".join(f"{c['check']}: {c['detail']}" for c in bad))
        _done(j, "feasibility", "Number feasibility: " + "; ".join(c["detail"] for c in checks[1:]), _actor(entities))
        j.stage = "reserve"
        db.flush()
        return {"order_id": order.id, "feasibility": "passed", "checks": checks, "numbers": numbers, "journey": view(db, tenant_id, order),
                "note": "Numbers available - next: number reservation (pick a standard number, or a vanity one for its one-time charge)"}
    address = str(entities.get("installation_address") or site_of(db, tenant_id, order)[0] or "").strip()
    if not address:
        raise ValueError("Give the installation address - feasibility is checked there")
    d.installation_address = address[:400]
    db.flush()
    # the order-level check - no Presales in a consumer order's journey: the site, the location serving it and each resource
    network = network_view(db, tenant_id, order)
    if network.get("in_use") and not network.get("feasible"):
        missing = [c for c in network.get("checks", []) if c.get("available") is False]
        where = "radio site" if j.service_type == "fixed_wireless" else "location"
        raise ValueError(f"Not feasible at {address}: " + ((network.get("no_site_reason") or f"no {where} in Network Inventory serves it")
                                                          if not network.get("location")
                                                          else "; ".join(f"{c['resource_type'].replace('_', ' ')} - {c['detail']}" for c in missing)))
    feas = b2c.order_feasibility(db, tenant_id, order, party, address)
    if feas["outcome"] != "passed":
        raise ValueError(("Not feasible: " if feas["outcome"] == "failed" else "Feasibility can't be decided yet: ") + "; ".join(feas["reasons"]))
    _done(j, "feasibility", f"Feasible at {address}{_network_words(network)}", _actor(entities))
    j.stage = "reserve"
    db.flush()
    return {"order_id": order.id, "feasibility": "passed", "checks": feas["checks"], "network": network, "journey": view(db, tenant_id, order),
            "note": f"Feasible at {address}{_network_words(network)} - next: reserve these resources"}


def _network_words(network: dict[str, Any]) -> str:
    """'; served from EXCH-1: port P-1/1, ONT ONT-0042 free' - what feasibility found, as the reservation will take it."""
    if not network.get("in_use") or not network.get("location"):
        return ""
    free = [f"{c['resource_type'].replace('_', ' ')} {c['candidate']}" for c in network.get("checks", []) if c.get("candidate")]
    return f"; served from {network['location']}" + (f": {', '.join(free)} free" if free else "")


def presales_done(db: Session, tenant_id: int, order, outcome: str, notes: str = "", by: int | None = None) -> bool:
    """Presales decided a journey order (b2c_order_service.presales_decide): feasible - on to reservation (nothing is
    submitted - the journey's own steps do that). True when the order is on the journey."""
    j = of(db, order.id)
    if j is None:
        return False
    if outcome == "passed":
        _done(j, "feasibility", "Presales: feasible" + (f" - {notes}" if notes else ""), by)
        j.stage = "reserve"
    else:
        _done(j, "feasibility", "Presales: not feasible" + (f" - {notes}" if notes else ""), by)
    db.flush()
    return True


# ---------------------------------------------------------------- 5. reserve (INT-162)


def held_numbers(db: Session, tenant_id: int, except_order: int | None = None) -> set[str]:
    """Numbers reserved on other consumer orders not yet activated - never offered twice."""
    out: set[str] = set()
    for sel, oid in db.query(B2cJourney.selection_json, B2cJourney.order_id).filter(
            B2cJourney.tenant_id == tenant_id, B2cJourney.service_type == "mobile", B2cJourney.selection_json.like('%"msisdn"%')):
        if oid != except_order and (msisdn := _j(sel, {}).get("msisdn")):
            out.add(str(msisdn))
    return out


def number_choices(db: Session, tenant_id: int, order, search: str = "") -> dict[str, Any]:
    """Number feasibility's list: free vanity numbers (platinum / gold / silver - each with its one-time charge) and
    standard ones (free), from the network inventory or the number range."""
    from app.crm_core import comm_mobile

    return comm_mobile.number_choices(db, tenant_id, search, held=held_numbers(db, tenant_id, order.id))


def available(db: Session, tenant_id: int, order, limit: int = 12, search: str = "") -> dict[str, Any]:
    """What can be reserved for a mobile order: free MSISDNs (standard first, then vanity with its charge) and SIMs
    (ICCID, IMSI) from the network inventory."""
    from app.crm_core import inventory_service as inv

    j = of(db, order.id)
    sims = inv.free_values(db, tenant_id, "sim", limit) if (j is None or j.sim_type != "esim") else []
    numbers = number_choices(db, tenant_id, order, search)
    return {"msisdns": numbers["standard"][:limit] + numbers["vanity"], "numbers": numbers, "sims": sims, "sim_type": j.sim_type if j else "",
            "sim_stock_kept": inv.managed(db, tenant_id, "sim")}


VANITY_LINE = "VANITY-{order}"


def _vanity_charge(db: Session, tenant_id: int, order, msisdn: str) -> dict[str, Any]:
    """A vanity number's one-time charge as its own order line (replacing one from an earlier pick); a standard number
    has none. Counted in the order's one-time total - so in a prepaid advance."""
    from app.crm_core import comm_mobile
    from app.models.order_mgmt import OmLine

    cls = comm_mobile.number_class(msisdn)
    price = comm_mobile.vanity_price(db, tenant_id, cls["tier"])
    ref = VANITY_LINE.format(order=order.id)
    line = db.query(OmLine).filter(OmLine.tenant_id == tenant_id, OmLine.context_type == "order", OmLine.context_id == order.id,
                                   OmLine.integration_id == ref).first()
    if price <= 0:
        if line is not None:
            db.delete(line)
        return {"tier": cls["tier"], "pattern": cls["pattern"], "price": 0.0}
    name = f"Vanity number {msisdn} ({cls['tier'].capitalize()} - {cls['pattern']})"[:200]
    if line is None:
        count = db.query(OmLine).filter(OmLine.tenant_id == tenant_id, OmLine.context_type == "order", OmLine.context_id == order.id).count()
        line = OmLine(tenant_id=tenant_id, context_type="order", context_id=order.id, line_number=count + 1, product_name=name,
                      kind="one_time", price_type="one_time", quantity=1, list_price=price, net_price=price, discount_pct=0.0,
                      action_code="Add", status="open", integration_id=ref)
        db.add(line)
    else:
        line.product_name, line.list_price, line.net_price = name, price, price
    db.flush()
    return {"tier": cls["tier"], "pattern": cls["pattern"], "price": price}


def reserve(db: Session, tenant_id: int, entities: dict[str, Any]) -> dict[str, Any]:
    import re

    from app.crm_core import comm_mobile, instance_service, inventory_service as inv, om_service as om
    from app.models.catalog import ProductOffering

    order, j = _journey(db, tenant_id, entities.get("order_id"))
    _need(j, "reserve", order)
    selection: dict[str, Any] = {}
    ref = f"consumer order {order.id}"
    if j.service_type == "mobile":
        msisdn = comm_mobile.norm_msisdn(entities.get("msisdn") or "")
        if not msisdn:  # not picked: the first free standard number - a vanity number is only ever given when chosen
            standard = number_choices(db, tenant_id, order)["standard"]
            if not standard:
                raise ValueError("No free standard number - pick one from the list, or set a number range (Mobile -> Catalog) "
                                 "or a phone-number pool in Inventory")
            msisdn = standard[0]["value"]
        if msisdn in held_numbers(db, tenant_id, order.id):
            raise ValueError(f"{msisdn} is reserved on another order - pick another number")
        number = inv.reserve_for_order(db, tenant_id, "phone_number", order.id, identifier=msisdn, party_id=order.party_id, reference=ref)
        if number is None:  # numbers aren't kept in Inventory: the tenant's number range
            if why := comm_mobile.number_taken(db, tenant_id, msisdn):
                raise ValueError(why)
            selection["msisdn"], selection["number_from"] = msisdn, "number range"
        else:
            selection["msisdn"], selection["number_from"] = comm_mobile.norm_msisdn(number.identifier) or number.identifier, "inventory"
        vanity = _vanity_charge(db, tenant_id, order, selection["msisdn"])
        selection.update(number_class=vanity["tier"], number_pattern=vanity["pattern"], number_charge=vanity["price"])
        if j.sim_type != "esim":
            iccid = re.sub(r"\s", "", str(entities.get("iccid") or ""))
            sim = inv.reserve_for_order(db, tenant_id, "sim", order.id, identifier=iccid, party_id=order.party_id, reference=ref)
            if sim is None:
                if not re.fullmatch(r"\d{18,22}F?", iccid):
                    raise ValueError("Give the SIM's ICCID (18 to 22 digits) - SIM stock isn't kept in Inventory")
                selection.update(iccid=iccid, sim_from="entered")
            else:
                selection.update(iccid=sim.identifier, imsi=str(inv._j(sim.attributes_json, {}).get("imsi") or ""), sim_from="inventory")
        else:
            selection["sim"] = "eSIM - the profile (activation code) is issued at activation"
        # numbers / SIMs Inventory doesn't keep travel on the order line; Inventory's are taken by fulfilment (held for the order)
        for item in order.items:
            offering = db.get(ProductOffering, item.product_offering_id)
            inst = instance_service.get(db, tenant_id, "order", order.id, offering.name)
            if inst is not None:
                cfg = _j(inst.configuration_json, {})
                mobile = cfg.setdefault("mobile", {})
                for key in ("msisdn", "iccid"):
                    mobile.pop(key, None)
                if selection.get("number_from") == "number range":
                    mobile["msisdn"] = selection["msisdn"]
                if selection.get("sim_from") == "entered":
                    mobile["iccid"] = selection["iccid"]
                inst.configuration_json = json.dumps(cfg)
        note = f"Number {selection['msisdn']}" \
            + (f" ({selection['number_class'].capitalize()} vanity - {selection['number_pattern']}; one-time {selection['number_charge']:,.2f})"
               if selection.get("number_charge") else " (standard)") \
            + (f", SIM {selection['iccid']}" if selection.get("iccid") else ", eSIM") \
            + (f" (IMSI {selection['imsi']})" if selection.get("imsi") else "")
    else:
        d = om.order_detail(db, tenant_id, order)
        names = [db.get(ProductOffering, i.product_offering_id).name for i in order.items]
        held = inv.hold_for_order(db, tenant_id, order.id, names, d.installation_address or "", party_id=order.party_id,
                                  service_type=j.service_type, payment_type=j.payment_type)
        selection = {"resources": held["held"], "location": held.get("location"), "note": held.get("note")}
        note = (f"Held at {held['location']}: " + ", ".join(f"{r.get('type')} {r.get('identifier')}" for r in held["held"])) if held["held"] \
            else (held.get("note") or "Nothing to hold")
    j.selection_json = json.dumps(selection)
    from app import capabilities

    # Material Management (when the organization uses it): the SIM card / router set aside with the number or network resources
    materials = capabilities.service("materials.order_event")(db, tenant_id, order, "reserve", source="consumer journey",
                                                              user_id=_actor(entities))
    if materials and materials.get("status") in ("ok", "short"):
        note += f" · Materials: {materials['note']}"
    _done(j, "reserve", note, _actor(entities))
    _enter_payment(db, tenant_id, order, j)
    db.flush()
    return {"order_id": order.id, "reserved": selection, "journey": view(db, tenant_id, order),
            "note": note + (" - next: take the advance payment" if j.stage == "payment" else " - next: activate")}


# ---------------------------------------------------------------- 6. payment (INT-163) / credit authorisation


def _enter_payment(db: Session, tenant_id: int, order, j: B2cJourney) -> None:
    """Prepaid: what has to be paid before activation - the first period and the one-time charges. Postpaid: the
    credit authorisation, decided now (no credit line on file: billed on the first invoice)."""
    from app.crm_core import om_service as om

    j.stage = "payment"
    totals = om.totals(db, tenant_id, "order", order)
    if j.payment_type == "prepaid":
        j.advance_due = round(totals["recurring"] + totals["one_time"] + totals["tax"], 2)
        if j.advance_due <= j.advance_paid + 0.005:
            _done(j, "payment", "Nothing (more) to pay in advance")
            j.stage = "activation"
        return
    d = om.order_detail(db, tenant_id, order)
    if om.credit_profile(db, tenant_id, order.party_id) is not None:
        check = om.credit_check(db, tenant_id, order.party_id, totals["recurring"] + totals["one_time"], "order", order.id)
        if check.result == "declined":
            _done(j, "payment", f"Credit declined: {check.reason}")
            return  # stays at payment - a credit manager has to act (or the customer pays in advance)
        note = f"Credit {check.result}: {check.reason}"
    else:
        note = "Postpaid - billed on the first invoice"
    d.payment_terms = d.payment_terms or "Billed on first invoice"
    _done(j, "payment", note)
    j.stage = "activation"


def pay(db: Session, tenant_id: int, entities: dict[str, Any]) -> dict[str, Any]:
    from app.crm_core import instance_service, om_service as om
    from app.models.catalog import ProductOffering
    from app.models.order_mgmt import OmPayment

    order, j = _journey(db, tenant_id, entities.get("order_id"))
    _need(j, "payment", order)
    if j.payment_type != "prepaid":
        _enter_payment(db, tenant_id, order, j)  # a postpaid order: ask the credit question again (e.g. after the limit changed)
        db.flush()
        if j.stage == "payment":
            raise ValueError("Credit isn't authorised - raise the customer's credit limit, or take the order prepaid")
        return {"order_id": order.id, "journey": view(db, tenant_id, order), "note": "Credit authorised - next: activate"}
    left = round(j.advance_due - j.advance_paid, 2)
    amount = float(entities.get("amount") or left)
    if amount + 0.005 < left:
        raise ValueError(f"The advance is {left:,.2f} - the whole of it is paid before activation")
    method = entities.get("payment_method") or "cash"
    out = om.add_payment(db, tenant_id, order, method, amount, entities.get("card_last4") or "", entities.get("card_brand") or "",
                         reference=entities.get("reference") or entities.get("channel_reference") or "")
    payment = db.get(OmPayment, out["payment"]["id"])
    if payment.method == "cash" and payment.status == "pending":
        payment.status = "captured"  # cash taken at the counter is received
    if payment.status not in ("authorized", "captured"):
        raise ValueError(f"The payment is {payment.status} - take it again (another card or method)")
    j.advance_paid = round(j.advance_paid + payment.amount, 2)
    # a prepaid mobile line: the plan's part of the advance is its first recharge (the wallet pays the first period)
    for item in order.items:
        offering = db.get(ProductOffering, item.product_offering_id)
        inst = instance_service.get(db, tenant_id, "order", order.id, offering.name)
        if inst is not None and j.service_type == "mobile":
            cfg = _j(inst.configuration_json, {})
            cfg.setdefault("mobile", {}).update(initial_recharge=round((item.net_unit_price or 0), 2), payment_method=payment.method)
            inst.configuration_json = json.dumps(cfg)
    _done(j, "payment", f"Advance {payment.amount:,.2f} received ({payment.method.replace('_', ' ')})", _actor(entities))
    j.stage = "activation"
    db.flush()
    return {"order_id": order.id, "payment": out["payment"], "advance_paid": j.advance_paid, "journey": view(db, tenant_id, order),
            "note": "Advance received - next: activate"}


# ---------------------------------------------------------------- 7. activate (INT-164) and 8. ship the SIM (INT-165)


def activate(db: Session, tenant_id: int, entities: dict[str, Any]) -> dict[str, Any]:
    from app.crm_core import om_service as om
    from app.orchestration import fulfillment_engine

    order, j = _journey(db, tenant_id, entities.get("order_id"))
    _need(j, "activation", order)
    d = om.order_detail(db, tenant_id, order)
    if d.hold:
        raise ValueError(f"Order {d.order_number} is on hold ({d.hold_reason})")
    if d.om_status == "pending":
        d.payment_terms = d.payment_terms or ("Paid in advance" if j.payment_type == "prepaid" else "Billed on first invoice")
        submitted = om.submit(db, tenant_id, order, actor_user_id=_actor(entities))
        if submitted.get("approval_needed"):
            raise ValueError(f"The order waits for approval ({submitted.get('why')}) - activate it once approved")
    pattern = fulfillment_engine.matching_pattern(db, tenant_id, order)
    if pattern is None:
        # no fulfilment pattern fits (the tenant runs the classic chain): Order Control (INT-25) starts installation and test
        _done(j, "activation", "Submitted - Order Control starts the classic installation chain (no fulfilment pattern fits)", _actor(entities))
        j.stage = "complete"
        db.flush()
        return {"order_id": order.id, "fulfillment_pattern": None, "journey": view(db, tenant_id, order),
                "note": "Submitted - no fulfilment pattern fits, so Order Control starts the classic installation chain"}
    f_order = fulfillment_engine.receive(db, tenant_id, order, pattern=pattern)
    fulfillment_engine.advance(db, f_order)
    failed = fulfillment_engine.failed_tasks(db, f_order)
    if failed:
        raise ValueError(failed[0].note or f"Activation failed at {failed[0].label}")
    from app.models.assurance import WorkOrder

    visit = db.query(WorkOrder).filter(WorkOrder.order_id == order.id, WorkOrder.status.notin_(("complete", "closed", "cancelled"))).first() is not None
    _done(j, "activation", f"{pattern.name}: {f_order.number}" + (" - technician installation and signal test booked; the order completes "
                                                                   "when the engineer closes them" if visit else ""), _actor(entities))
    j.shipping = "needed" if _shipping_needed(j, d.channel) else ("skipped" if j.service_type == "mobile" and j.sim_type != "esim" else "")
    if j.shipping == "needed":
        j.stage = "shipping"
    else:
        if j.shipping == "skipped":
            _done(j, "shipping", "Store order - the SIM is handed over at the counter")
        j.stage = "complete"
    db.flush()
    return {"order_id": order.id, "fulfillment_order": f_order.number, "fulfillment_pattern": pattern.name, "fulfillment_status": f_order.status,
            "journey": view(db, tenant_id, order),
            "note": f"Sent to fulfilment ({pattern.name})" + (" - next: ship the SIM" if j.stage == "shipping" else "")
                    + (" - installation work order raised for the field team; the signal test follows it" if visit else "")}


def ship(db: Session, tenant_id: int, entities: dict[str, Any]) -> dict[str, Any]:
    from app.crm_core import b2c_order_service as b2c, om_service as om
    from app.models.crm import Party

    order, j = _journey(db, tenant_id, entities.get("order_id"))
    _need(j, "shipping", order)
    d = om.order_detail(db, tenant_id, order)
    party = db.get(Party, order.party_id)
    address = str(entities.get("address") or d.ship_to_address or getattr(party, "address", "") or "").strip()
    if not address:
        raise ValueError("Where does the SIM go? Give the delivery address")
    carrier = str(entities.get("carrier") or "Courier").strip()[:60]
    tracking = str(entities.get("tracking_number") or f"SIM-{order.id:06d}").strip()[:60]
    d.ship_to_address, d.carrier = address[:400], carrier
    j.shipping, j.shipping_json = "shipped", json.dumps({"address": address, "carrier": carrier, "tracking_number": tracking,
                                                           "shipped_at": utcnow().isoformat(timespec="seconds") + "Z"})
    from app import capabilities

    # Material Management: the SIM (and anything else set aside) leaves the store for the customer
    capabilities.service("materials.order_event")(db, tenant_id, order, "shipped", source=f"shipped {tracking}", user_id=_actor(entities))
    _done(j, "shipping", f"SIM shipped by {carrier} ({tracking}) to {address}", _actor(entities))
    j.stage = "complete"
    if d.channel:
        b2c.record(db, tenant_id, d.channel, "sim_shipped", order.party_id, order.id, tracking, f"SIM shipped by {carrier}", _actor(entities))
    db.flush()
    return {"order_id": order.id, "carrier": carrier, "tracking_number": tracking, "journey": view(db, tenant_id, order),
            "note": f"SIM shipped ({tracking})"}


# ---------------------------------------------------------------- what is carried through a fixed-line journey


def site_of(db: Session, tenant_id: int, order) -> tuple[str, str]:
    """(the site, where it came from): the order's installation address, else the customer's service address / premises /
    address on their page - the same place every step of the journey uses."""
    from app.crm_core import feasibility_service, om_service as om

    d = om.order_detail(db, tenant_id, order)
    if (d.installation_address or "").strip():
        return d.installation_address.strip(), "the order"
    return feasibility_service.party_site(db, tenant_id, order.party_id) if order.party_id else ("", "")


def prefill(db: Session, tenant_id: int, order) -> dict[str, Any]:
    """What a step of the journey starts from: the site, the product and how it was configured, the discount, prepaid /
    postpaid - chosen once, carried to every later step."""
    from app.crm_core import product_config_service as pc
    from app.models.catalog import ProductOffering
    from app.models.product_config import OrderItemConfig

    j = of(db, order.id)
    if j is None:
        return {}
    out: dict[str, Any] = {"payment_type": j.payment_type}
    item = order.items[0] if order.items else None
    if item is not None:
        offering = db.get(ProductOffering, item.product_offering_id)
        out["offering_name"] = offering.name if offering else None
        row = db.query(OrderItemConfig).filter(OrderItemConfig.order_item_id == item.id).first()
        if row is not None:
            out["pricing_attributes"] = pc.loads(row.pricing_attributes_json) or None
            out["technical_attributes"] = pc.loads(row.technical_attributes_json) or None
        out["requested_discount_pct"] = item.discount_pct or None
    if j.service_type == "mobile":
        out["sim_type"] = j.sim_type or None
    else:
        site, _ = site_of(db, tenant_id, order)
        out["installation_address"] = site or None
    return {k: v for k, v in out.items() if v not in (None, "", {}, [])}


def network_view(db: Session, tenant_id: int, order) -> dict[str, Any]:
    """A fixed-line order's network, as Presales sees a B2B deal's: the site, the location serving it, each resource the
    product needs and whether it is free there (what a reservation would take), and what is held for the order."""
    from app.crm_core import inventory_service as inv, om_service as om
    from app.models.catalog import ProductOffering
    from app.models.inventory import InvItem

    j = of(db, order.id)
    d = om.order_detail(db, tenant_id, order)
    site, where = site_of(db, tenant_id, order)
    products = [db.get(ProductOffering, i.product_offering_id).name for i in order.items]
    base = {"order_id": order.id, "product": ", ".join(products), "address": site, "address_from": where,
            "stage": j.stage if j else None, "awaiting_presales": bool(d.hold) and str(d.hold_reason or "").startswith("Waiting for Presales")}
    if not inv.in_use(db, tenant_id):
        return {**base, "in_use": False, "checks": [], "holds": []}
    service = j.service_type if j else None
    # a 5G / 4G (fixed wireless) order: radio capacity, data SIM and router at a radio site - never fibre or an ONT
    resources, basis = inv.resources_for_product(db, tenant_id, products, "B2C", service, j.payment_type if j else None)
    tech = inv.technology_for(service, products)
    check = inv.check_availability(db, tenant_id, site, resources, tech) if site else {"location": None, "checks": [], "feasible": False}
    if site and check.get("location") is None and service == "fixed_wireless":
        base["no_site_reason"] = inv.radio_gap(db, tenant_id, site, tech)
    holds = [inv.item_out(db, i) for i in db.query(InvItem).filter(InvItem.tenant_id == tenant_id, InvItem.order_id == order.id,
                                                                  InvItem.lifecycle.in_(("reserved", "in_use"))).order_by(InvItem.id)]
    return {**base, "in_use": True, "resources": resources, "resources_from": basis, "holds": holds, **check}


# ---------------------------------------------------------------- the journey as it stands


def view(db: Session, tenant_id: int, order) -> dict[str, Any] | None:
    from app.crm_core import approval_service, om_service as om
    from app.models.orders import OrderStatus

    j = of(db, order.id)
    if j is None:
        return None
    d = om.order_detail(db, tenant_id, order)
    done = {x["stage"]: x for x in _j(j.done_json, [])}
    if j.stage == "complete" and order.status == OrderStatus.completed and "complete" not in done:
        _done(j, "complete", "Fulfilment completed the order")
        done = {x["stage"]: x for x in _j(j.done_json, [])}
    current = j.stage if not (j.stage == "complete" and "complete" in done) else None
    stages = []
    for s in etom.STAGES:
        key = s["key"]
        if key == "approval":
            applies = bool(j.approval_id) or "approval" in done  # only when a discount needs it
        elif key == "shipping":
            applies = _shipping_needed(j, d.channel)  # a physical SIM sold remotely - in a store it is handed over
        else:
            applies = True
        status = "done" if key in done and key != current else "current" if key == current else "upcoming" if applies else "skipped"
        if key == "shipping" and not applies:
            status = "skipped"
        stages.append({"key": key, "label": etom.stage_label(key, j.service_type, j.payment_type), "etom": etom.etom_text(s["etom"]),
                       "intent": s["intent"], "status": status, "note": (done.get(key) or {}).get("note", ""), "at": (done.get(key) or {}).get("at")})
    nxt = None
    if current and current != "complete":
        spec = next(s for s in etom.STAGES if s["key"] == current)
        code = spec["intent"]
        entities: dict[str, Any] = {"order_id": order.id}
        if current == "approval" and j.approval_id:
            entities = {"entity_type": "order", "entity_id": order.id}
        if current == "feasibility" and d.hold and str(d.hold_reason or "").startswith("Waiting for Presales"):
            code = "INT-159"
        nxt = {"code": code, "label": etom.stage_label(current, j.service_type, j.payment_type), "entities": entities}
    elif current == "complete" and order.status == OrderStatus.created:
        # submitted with no fulfilment pattern: the classic chain starts with Order Control
        nxt = {"code": "INT-25", "label": "Order Control - start the installation", "entities": {"order_id": order.id, "decision": "approve"}}
    waiting = None
    if j.stage == "approval" and j.approval_id:
        from app.models.approval import ApprovalChainInstance

        inst = db.get(ApprovalChainInstance, j.approval_id)
        waiting = approval_service.waiting_for(inst) if inst is not None else None
    return {"order_id": order.id, "service_type": j.service_type, "payment_type": j.payment_type, "sim_type": j.sim_type,
            "channel": d.channel, "stage": j.stage, "stages": stages, "next": nxt, "selection": _j(j.selection_json, {}),
            "advance_due": j.advance_due, "advance_paid": j.advance_paid, "shipping": j.shipping, "shipping_detail": _j(j.shipping_json, {}),
            "approval_waiting_for": waiting, "process": f"b2c_{'mobile' if j.service_type == 'mobile' else 'fixed'}_{j.payment_type}"}
