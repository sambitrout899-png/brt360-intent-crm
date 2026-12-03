"""Material Management in the order journeys - what an order needs, set aside, sent out, installed and given back.

  requirements  an order's materials: each product's own material list - or, for a product without one, the list of
                its service type (fixed / fixed wireless / mobile) for how it is installed (technician / self) and
                its segment - plus its equipment order lines (a "Router CPE" line is that material); a physical SIM
                only when the order isn't an eSIM
  reserve       sets the materials aside at the warehouse serving the site (its region named in the address, else the
                default one); what isn't there is "short" and, with requisitions on, a purchase requisition is raised
                for the order. Idempotent: run again, it tops up and gives back what the order no longer needs.
  issue         the materials leave the store - with the engineer on the installation job (their pick list goes on the
                job sheet) or to the customer (a shipped SIM / self-install router); serialised units are picked (those
                network inventory already holds for the order first) and recorded against the order
  consume       installed at the customer: the engineer closed the job, or the order completed
  release       the order was cancelled: reservations go back, what went out and wasn't installed is returned to stock,
                requisitions raised for its shortage and not ordered yet are cancelled
  fill          goods received: orders short of the material get it, oldest first - and a fulfilment plan waiting for its
                materials ("Reserve materials", wait for stock) goes on

How the journeys reach it (they never import this module - app/capabilities.py):
  materials.order_event       the automatic hooks - order received for fulfilment / B2C reservation (reserve), installation
                              job raised (issue to the engineer), job closed (consume), SIM shipped (issue to the
                              customer), order completed (issue what is left, consume), order cancelled (release).
                              Only for a tenant with the module and "take part in the order journeys" on; never stops
                              an order - a problem is recorded on the order's Materials panel.
  materials.fulfillment_step  the fulfilment plan steps Reserve / Issue / Install / Release materials
  materials.order_view        the order's Materials panel
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.crm_core import material_service as mm
from app.models.materials import MmLocation, MmMaterial, MmOrderEvent, MmProductMaterial, MmPurchaseOrder, MmReservation, MmSerial
from app.timeutils import utcnow

EPS = mm.EPS
OPEN = ("reserved", "short", "issued")
FIXED = ("fixed", "fixed_voip")


def _q(n: float) -> str:
    return f"{n:g}"


def _order(db: Session, tenant_id: int, order_or_id: Any):
    from app.models.orders import Order

    order = order_or_id if hasattr(order_or_id, "items") else db.get(Order, int(order_or_id or 0))
    if order is None or order.tenant_id != tenant_id:
        raise ValueError(f"Order {order_or_id} not found")
    return order


def _log(db: Session, tenant_id: int, order_id: int, event: str, message: str, status: str = "ok", source: str = "") -> None:
    db.add(MmOrderEvent(tenant_id=tenant_id, order_id=order_id, event=event, status=status, message=str(message)[:4000],
                        source=str(source or "")[:60], created_at=utcnow()))
    db.flush()


# ================================================================== what an order needs


def _facts(db: Session, order) -> dict[str, Any]:
    from app.orchestration import fulfillment_engine

    data = fulfillment_engine.order_data(db, order)["order"]
    service_type = data.get("service_type") or ""
    installation = data.get("installation") or ("technician" if service_type in FIXED else "")
    return {"products": [p for p in data.get("products") or [] if p], "service_type": service_type, "installation": installation,
            "segment": (data.get("segment") or "").upper(), "sim_type": (data.get("sim_type") or "").lower(), "address": data.get("address") or ""}


def requirements(db: Session, tenant_id: int, order) -> dict[str, Any]:
    facts = _facts(db, order)
    rows = db.query(MmProductMaterial).filter(MmProductMaterial.tenant_id == tenant_id).all()

    def fits(r: MmProductMaterial) -> bool:
        if r.segment and facts["segment"] and r.segment != facts["segment"]:
            return False
        if r.installation not in ("any", "") and r.installation != facts["installation"]:
            return False
        return True

    need: dict[int, dict[str, Any]] = {}

    def add(material_id: int, qty: float, source: str) -> None:
        m = db.get(MmMaterial, material_id)
        if m is not None and (m.lifecycle or "active") != "active":
            # phased out (its stock used up first), end of life or obsolete: its successor is used instead
            from app.crm_core import material_lifecycle

            later = material_lifecycle.successor_for(db, tenant_id, m, qty)
            if later is not m:
                source = f"{source} (replaces {m.code})"
                m = later
        if m is None or not m.active:
            return
        material_id = m.id
        if m.category == "sim" and facts["sim_type"] == "esim":
            return  # an eSIM order ships no SIM card
        row = need.setdefault(material_id, {"material_id": material_id, "material": m.code, "material_name": m.name, "unit": m.unit,
                                            "quantity": 0.0, "sources": []})
        row["quantity"] += qty
        if source not in row["sources"]:
            row["sources"].append(source)

    own = False
    for product in facts["products"]:
        specific = [r for r in rows if r.product and r.product.strip().lower() == product.strip().lower()]
        own = own or bool(specific)
        for r in specific:
            if fits(r):
                add(r.material_id, r.quantity, product)
    if not own and facts["service_type"]:
        for r in rows:
            if not r.product and r.service_type == facts["service_type"] and fits(r):
                add(r.material_id, r.quantity, f"{facts['service_type'].replace('_', ' ')} service")
    # equipment the order carries as lines of its own (Order Management)
    try:
        from app.crm_core import om_service

        for line in om_service.lines(db, tenant_id, "order", order, include_deleted=False):
            if line.kind == "equipment" and line.status != "cancelled":
                m = mm.find_material(db, tenant_id, line.product_name)
                if m is not None:
                    add(m.id, max(line.quantity or 0, 0), f"order line {line.line_number}")
    except Exception:  # noqa: BLE001 - an order without Order Management lines
        pass
    return {"facts": facts, "lines": [r for r in need.values() if r["quantity"] > EPS]}


# ================================================================== reserve


def _reservations(db: Session, tenant_id: int, order_id: int, statuses: tuple[str, ...] | None = None) -> list[MmReservation]:
    query = db.query(MmReservation).filter(MmReservation.tenant_id == tenant_id, MmReservation.order_id == order_id)
    if statuses:
        query = query.filter(MmReservation.status.in_(statuses))
    return query.order_by(MmReservation.id).all()


def _set_status(r: MmReservation) -> None:
    if r.status in ("released",):
        return
    if r.consumed_qty + EPS >= r.quantity:
        r.status = "consumed"
    elif r.reserved_qty + r.issued_qty + EPS < r.quantity:
        r.status = "short"
    elif r.issued_qty + EPS >= r.quantity:
        r.status = "issued"
    else:
        r.status = "reserved"


def _take(db: Session, tenant_id: int, r: MmReservation, m: MmMaterial, locations: list[MmLocation]) -> float:
    """Sets aside what the reservation still lacks - at its location, else the first serving one that has it."""
    gap = r.quantity - r.reserved_qty - r.issued_qty
    if gap <= EPS:
        return 0.0
    candidates = [l for l in locations if l.id == r.location_id] if r.reserved_qty > EPS and r.location_id else locations
    best, best_free = None, 0.0
    for loc in candidates:
        s = mm.level(db, tenant_id, m.id, loc.id, create=False)
        free = (s.on_hand - s.reserved) if s is not None else 0.0
        if free + EPS >= gap:
            best, best_free = loc, free
            break
        if free > best_free:
            best, best_free = loc, free
    if best is None:
        if r.location_id is None and candidates:
            r.location_id = candidates[0].id  # where it will be served from once it arrives
        return 0.0
    take = min(gap, best_free)
    s = mm.level(db, tenant_id, m.id, best.id)
    s.reserved += take
    r.reserved_qty += take
    r.location_id = best.id
    mm.post(db, tenant_id, "reserve", m, take, order_id=r.order_id, reference=f"Order {r.order_id}", note=f"at {best.code}")
    return take


def _requisition(db: Session, tenant_id: int, order_id: int, m: MmMaterial, short: float, location_id: int | None, user_id: int | None) -> str:
    if short <= EPS or not mm.settings(db, tenant_id).raise_requisitions:
        return ""
    po = mm.open_po_for(db, tenant_id, m, order_id=order_id)
    if po is not None:
        return po.number
    try:
        po = mm.create_po(db, tenant_id, [{"material_id": m.id, "quantity": short}], location_ref=location_id, reason="shortage",
                          order_id=order_id, user_id=user_id, note=f"Short for order {order_id}")
    except ValueError:
        return ""
    return po.number


def reserve(db: Session, tenant_id: int, order, source: str = "", user_id: int | None = None) -> dict[str, Any]:
    order = _order(db, tenant_id, order)
    need = requirements(db, tenant_id, order)
    locations = mm.serving_locations(db, tenant_id, need["facts"]["address"])
    wanted = {line["material_id"]: line for line in need["lines"]}
    existing = {r.material_id: r for r in _reservations(db, tenant_id, order.id) if r.status != "released"}
    out, short, requisitions = [], [], []
    # what the order no longer needs goes back (a product removed, the installation changed)
    for mid, r in existing.items():
        if mid not in wanted and r.status in ("reserved", "short"):
            _give_back(db, tenant_id, r, "no longer needed")
    for mid, line in wanted.items():
        m = db.get(MmMaterial, mid)
        r = existing.get(mid)
        if r is not None and r.status in ("issued", "consumed"):
            out.append(_res_out(db, r))
            continue
        if r is None:
            r = MmReservation(tenant_id=tenant_id, order_id=order.id, material_id=mid, quantity=line["quantity"], reserved_qty=0.0,
                              issued_qty=0.0, consumed_qty=0.0, status="short", source=", ".join(line["sources"])[:200], created_at=utcnow())
            db.add(r)
            db.flush()
        else:
            r.source = ", ".join(line["sources"])[:200]
            if line["quantity"] + EPS < r.reserved_qty + r.issued_qty:
                extra = r.reserved_qty + r.issued_qty - line["quantity"]
                _unreserve(db, tenant_id, r, min(extra, r.reserved_qty), "the order needs less")
            r.quantity = line["quantity"]
        _take(db, tenant_id, r, m, locations)
        _set_status(r)
        if r.status == "short":
            gap = r.quantity - r.reserved_qty - r.issued_qty
            short.append(f"{_q(gap)} {m.unit} {m.name}")
            number = _requisition(db, tenant_id, order.id, m, gap, r.location_id, user_id)
            if number:
                requisitions.append(number)
        out.append(_res_out(db, r))
    db.flush()
    if not need["lines"]:
        note = "No materials needed" + ("" if db.query(MmProductMaterial.id).filter(MmProductMaterial.tenant_id == tenant_id).first()
                                        else " - no product material lists yet (Material Management -> Setup)")
        status = "skipped"
    elif short:
        note = f"Short: {', '.join(short)}" + (f" - requisition {', '.join(dict.fromkeys(requisitions))} raised" if requisitions else "")
        status = "short"
    else:
        where = sorted({mm.location(db, tenant_id, r["location_id"]).code for r in out if r.get("location_id")})
        note = f"Reserved {', '.join(f'{_q(r['quantity'])} {r['material']}' for r in out)}" + (f" at {', '.join(where)}" if where else "")
        status = "ok"
    _log(db, tenant_id, order.id, "reserve", note, status, source)
    for mid in wanted:
        mm.check_reorder(db, tenant_id, db.get(MmMaterial, mid), user_id)
    return {"order_id": order.id, "status": status, "note": note, "lines": out, "requisitions": list(dict.fromkeys(requisitions))}


def _unreserve(db: Session, tenant_id: int, r: MmReservation, qty: float, why: str) -> None:
    if qty <= EPS or not r.location_id:
        return
    m = db.get(MmMaterial, r.material_id)
    s = mm.level(db, tenant_id, r.material_id, r.location_id)
    s.reserved = max(0.0, s.reserved - qty)
    r.reserved_qty = max(0.0, r.reserved_qty - qty)
    mm.post(db, tenant_id, "release", m, qty, order_id=r.order_id, reference=f"Order {r.order_id}", note=why)


def _give_back(db: Session, tenant_id: int, r: MmReservation, why: str) -> None:
    _unreserve(db, tenant_id, r, r.reserved_qty, why)
    r.status = "released"


# ================================================================== issue / consume


def _inventory_serials(db: Session, tenant_id: int, order_id: int, inventory_type: str) -> list[str]:
    """The units network inventory holds for the order (an ONT reserved at the feasibility check) - issued first."""
    if not inventory_type:
        return []
    from app.models.inventory import InvItem, InvItemType

    rows = db.query(InvItem.serial, InvItem.identifier).join(InvItemType, InvItemType.id == InvItem.type_id).filter(
        InvItem.tenant_id == tenant_id, InvItem.order_id == order_id, InvItemType.code == inventory_type).all()
    return [s or i for s, i in rows if s or i]


def issue(db: Session, tenant_id: int, order, to: str = "engineer", work_order_id: int | None = None, source: str = "",
          user_id: int | None = None) -> dict[str, Any]:
    """What is set aside for the order leaves the store - with the engineer (on the job) or to the customer."""
    order = _order(db, tenant_id, order)
    if not _reservations(db, tenant_id, order.id):
        reserve(db, tenant_id, order, source or "issue", user_id)
    picked, short = [], []
    for r in _reservations(db, tenant_id, order.id, ("reserved", "short")):
        m = db.get(MmMaterial, r.material_id)
        loc = db.get(MmLocation, r.location_id) if r.location_id else None
        qty = r.reserved_qty
        if loc is not None and qty > EPS:
            serials: list[str] = []
            if m.serialised:
                preferred = [s for s in _inventory_serials(db, tenant_id, order.id, m.inventory_type)
                             if db.query(MmSerial.id).filter(MmSerial.tenant_id == tenant_id, MmSerial.material_id == m.id, MmSerial.serial == s,
                                                             MmSerial.location_id == loc.id, MmSerial.status.in_(("in_stock", "reserved"))).first()]
                serials = (preferred + [s for s in mm._pick_serials(db, tenant_id, m, loc, int(qty), order.id) if s not in preferred])[:int(qty)]
                if len(serials) != int(qty):
                    serials = []  # stock received without serial numbers - issued by quantity
            mm.post(db, tenant_id, "issue", m, qty, src=loc, order_id=order.id, work_order_id=work_order_id, serials=serials,
                    reference=f"Order {order.id}" + (f" · WO-{work_order_id}" if work_order_id else ""),
                    note=f"to the {'customer' if to == 'customer' else 'engineer'}", user_id=user_id, from_reserved=qty)
            for serial in serials:
                row = db.query(MmSerial).filter(MmSerial.tenant_id == tenant_id, MmSerial.material_id == m.id, MmSerial.serial == serial).first()
                if row is not None:
                    row.status, row.order_id, row.work_order_id, row.location_id = "issued", order.id, work_order_id, None
            r.issued_qty += qty
            r.reserved_qty = 0.0
            r.issued_to = "customer" if to == "customer" else "engineer"
            r.work_order_id = work_order_id or r.work_order_id
            r.serials = ",".join([s for s in (r.serials or "").split(",") if s] + serials)
            picked.append(f"{_q(qty)} {m.unit} {m.name} ({m.code})" + (f" - serials {', '.join(serials)}" if serials else "")
                          + f" from {loc.code}")
            mm.check_reorder(db, tenant_id, m, user_id)
        _set_status(r)
        if r.status == "short":
            short.append(f"{_q(r.quantity - r.issued_qty - r.reserved_qty)} {m.unit} {m.name}")
    db.flush()
    if not picked and not short:
        note, status = "Nothing to issue", "skipped"
    else:
        note = (f"Issued to the {'customer' if to == 'customer' else 'engineer'}: " + "; ".join(picked) if picked else "Nothing in stock to issue") \
            + (f" - still short: {', '.join(short)}" if short else "")
        status = "short" if short else "ok"
    _log(db, tenant_id, order.id, "issue", note, status, source)
    return {"order_id": order.id, "status": status, "note": note, "pick_list": picked, "short": short}


def consume(db: Session, tenant_id: int, order, work_order_id: int | None = None, source: str = "", user_id: int | None = None) -> dict[str, Any]:
    """Installed at the customer - what went out for the order (or with that job) is used up."""
    order = _order(db, tenant_id, order)
    done = []
    for r in _reservations(db, tenant_id, order.id, ("issued", "short")):
        if work_order_id and r.work_order_id and r.work_order_id != work_order_id:
            continue
        qty = r.issued_qty - r.consumed_qty
        if qty <= EPS:
            continue
        m = db.get(MmMaterial, r.material_id)
        serials = [s for s in (r.serials or "").split(",") if s]
        mm.post(db, tenant_id, "consume", m, qty, order_id=order.id, work_order_id=work_order_id or r.work_order_id, serials=serials,
                reference=f"Order {order.id}", note="installed at the customer", user_id=user_id)
        for serial in serials:
            row = db.query(MmSerial).filter(MmSerial.tenant_id == tenant_id, MmSerial.material_id == m.id, MmSerial.serial == serial).first()
            if row is not None and row.status == "issued":
                row.status, row.installed_at = "installed", utcnow()
        r.consumed_qty += qty
        _set_status(r)
        done.append(f"{_q(qty)} {m.unit} {m.name}")
    db.flush()
    note = ("Installed: " + ", ".join(done)) if done else "Nothing issued to install"
    _log(db, tenant_id, order.id, "consume", note, "ok" if done else "skipped", source)
    return {"order_id": order.id, "status": "ok" if done else "skipped", "note": note, "installed": done}


def finish(db: Session, tenant_id: int, order, source: str = "", user_id: int | None = None) -> dict[str, Any]:
    """The order is complete: what is still set aside went to the customer (a self-installed router), and all of it is installed."""
    order = _order(db, tenant_id, order)
    issued = None
    if any(r.reserved_qty > EPS for r in _reservations(db, tenant_id, order.id, ("reserved", "short"))):
        issued = issue(db, tenant_id, order, "customer", None, source, user_id)
    out = consume(db, tenant_id, order, None, source, user_id)
    if issued and issued["pick_list"]:
        out["note"] = f"{issued['note']} · {out['note']}"
    return out


# ================================================================== release / return


def release(db: Session, tenant_id: int, order, reason: str = "", source: str = "", user_id: int | None = None) -> dict[str, Any]:
    order = _order(db, tenant_id, order)
    back, returned = [], []
    for r in _reservations(db, tenant_id, order.id, OPEN):
        m = db.get(MmMaterial, r.material_id)
        if r.reserved_qty > EPS:
            back.append(f"{_q(r.reserved_qty)} {m.unit} {m.name}")
            _unreserve(db, tenant_id, r, r.reserved_qty, reason or "order cancelled")
        out_not_used = r.issued_qty - r.consumed_qty
        if out_not_used > EPS:
            loc = db.get(MmLocation, r.location_id) if r.location_id else mm.default_location(db, tenant_id)
            if loc is not None:
                serials = [s for s in (r.serials or "").split(",") if s]
                mm.post(db, tenant_id, "return", m, out_not_used, dst=loc, order_id=order.id, serials=serials,
                        reference=f"Order {order.id}", note=f"not installed - {reason or 'order cancelled'}", user_id=user_id)
                for serial in serials:
                    row = db.query(MmSerial).filter(MmSerial.tenant_id == tenant_id, MmSerial.material_id == m.id, MmSerial.serial == serial).first()
                    if row is not None and row.status == "issued":
                        row.status, row.location_id = ("blocked" if loc.kind == "returns" else "in_stock"), loc.id
                        row.order_id = None
                r.issued_qty = r.consumed_qty
                returned.append(f"{_q(out_not_used)} {m.unit} {m.name} to {loc.code}")
        r.status = "released"
    cancelled = []
    for po in db.query(MmPurchaseOrder).filter(MmPurchaseOrder.tenant_id == tenant_id, MmPurchaseOrder.order_id == order.id,
                                               MmPurchaseOrder.reason == "shortage", MmPurchaseOrder.status.in_(("requested", "approved"))):
        po.status = "cancelled"
        cancelled.append(po.number)
    # serials set aside (not issued) for the order go back too
    for row in db.query(MmSerial).filter(MmSerial.tenant_id == tenant_id, MmSerial.order_id == order.id, MmSerial.status == "reserved"):
        row.status, row.order_id = "in_stock", None
    db.flush()
    parts = ([f"Released {', '.join(back)}"] if back else []) + ([f"returned {', '.join(returned)}"] if returned else []) \
        + ([f"requisition {', '.join(cancelled)} cancelled"] if cancelled else [])
    note = " · ".join(parts) or "Nothing was held for the order"
    _log(db, tenant_id, order.id, "release", note, "ok" if parts else "skipped", source)
    # what came free goes to the orders waiting for it
    for mid, loc_id in {(r.material_id, r.location_id) for r in _reservations(db, tenant_id, order.id) if r.location_id}:
        fill_shortages(db, tenant_id, db.get(MmMaterial, mid), db.get(MmLocation, loc_id))
    return {"order_id": order.id, "status": "ok" if parts else "skipped", "note": note, "released": back, "returned": returned,
            "requisitions_cancelled": cancelled}


# ================================================================== goods in -> the orders waiting


def fill_shortages(db: Session, tenant_id: int, m: MmMaterial, loc: MmLocation | None) -> list[dict[str, Any]]:
    """Stock arrived (or came free) at a location: orders short of the material get it, oldest first."""
    if loc is None or loc.kind not in ("warehouse", "store") or not loc.active:
        return []
    filled = []
    for r in db.query(MmReservation).filter(MmReservation.tenant_id == tenant_id, MmReservation.material_id == m.id,
                                            MmReservation.status == "short").order_by(MmReservation.id).all():
        if r.reserved_qty > EPS and r.location_id and r.location_id != loc.id:
            continue  # partly set aside elsewhere - served from there
        s = mm.level(db, tenant_id, m.id, loc.id, create=False)
        if s is None or s.on_hand - s.reserved <= EPS:
            break
        r_location = r.location_id
        r.location_id = loc.id if r.reserved_qty <= EPS else r.location_id
        took = _take(db, tenant_id, r, m, [loc])
        if took <= EPS:
            r.location_id = r_location
            continue
        _set_status(r)
        filled.append({"order_id": r.order_id, "material": m.code, "quantity": took, "status": r.status})
        _log(db, tenant_id, r.order_id, "receive", f"{_q(took)} {m.unit} {m.name} arrived at {loc.code} and was set aside"
             + ("" if r.status == "short" else " - the order has all its materials"), "ok" if r.status != "short" else "short", "goods receipt")
        if not _reservations(db, tenant_id, r.order_id, ("short",)):
            _materials_ready(db, tenant_id, r.order_id)
    db.flush()
    return filled


def _materials_ready(db: Session, tenant_id: int, order_id: int) -> None:
    """Every material of the order is there: a fulfilment plan waiting for them goes on."""
    from app.orchestration import fulfillment_engine

    fulfillment_engine.on_materials_ready(db, tenant_id, order_id)


# ================================================================== how the journeys reach it


def order_event(db: Session, tenant_id: int, order, event: str, source: str = "", work_order_id: int | None = None,
                user_id: int | None = None) -> dict[str, Any] | None:
    """The automatic hooks of the order journeys (capability materials.order_event). None when the tenant doesn't use
    Material Management in its order journeys. Never raises: a problem is recorded on the order's Materials panel."""
    if order is None or not mm.enabled(db, tenant_id) or not mm.settings(db, tenant_id).auto_orders:
        return None
    s = mm.settings(db, tenant_id)
    savepoint = db.begin_nested()
    try:
        if event in ("received", "reserve"):
            out = reserve(db, tenant_id, order, source, user_id)
        elif event == "dispatched":
            out = issue(db, tenant_id, order, "engineer", work_order_id, source, user_id) if s.issue_on_dispatch else None
        elif event == "installed":
            out = consume(db, tenant_id, order, work_order_id, source, user_id)
        elif event == "shipped":
            issued = issue(db, tenant_id, order, "customer", None, source, user_id)
            out = consume(db, tenant_id, order, None, source, user_id)
            out["note"] = f"{issued['note']} · {out['note']}"
        elif event == "completed":
            out = finish(db, tenant_id, order, source, user_id)
        elif event == "cancelled":
            out = release(db, tenant_id, order, "order cancelled", source, user_id)
        else:
            out = None
        savepoint.commit()
        return out
    except Exception as exc:  # noqa: BLE001 - Material Management never stops an order; the problem is shown on it
        if savepoint.is_active:
            savepoint.rollback()
        try:
            _log(db, tenant_id, order.id, event, f"Could not {event.replace('_', ' ')} the materials: {exc}", "error", source)
        except Exception:  # noqa: BLE001
            pass
        return {"order_id": getattr(order, "id", None), "status": "error", "note": str(exc)}


STEPS = ("reserve", "issue", "consume", "release")


def fulfillment_step(db: Session, tenant_id: int, order, step: str, config: dict[str, Any] | None = None,
                     work_order_id: int | None = None) -> dict[str, Any]:
    """A material step of a fulfilment plan (capability materials.fulfillment_step) - {"status": completed | waiting,
    "note", "response"}. Without the module the step has nothing to do and says so."""
    config = config or {}
    if not mm.enabled(db, tenant_id):
        return {"status": "completed", "note": "Material Management isn't licensed for this organization - nothing to do", "response": {}}
    if step == "reserve":
        out = reserve(db, tenant_id, order, "fulfilment step")
        if out["status"] == "short" and str(config.get("on_shortage") or "continue") == "wait":
            return {"status": "waiting", "note": f"Waiting for materials - {out['note']}", "response": out}
    elif step == "issue":
        to = "customer" if str(config.get("to") or "engineer") == "customer" else "engineer"
        out = issue(db, tenant_id, order, to, work_order_id, "fulfilment step")
        if to == "customer":
            consumed = consume(db, tenant_id, order, None, "fulfilment step")
            out["note"] = f"{out['note']} · {consumed['note']}"
    elif step == "consume":
        out = finish(db, tenant_id, order, "fulfilment step")
    elif step == "release":
        out = release(db, tenant_id, order, str(config.get("reason") or "released by the plan"), "fulfilment step")
    else:
        raise ValueError(f"Unknown material step '{step}'")
    return {"status": "completed", "note": out["note"], "response": out}


# ================================================================== the order's Materials panel


def _res_out(db: Session, r: MmReservation) -> dict[str, Any]:
    m = db.get(MmMaterial, r.material_id)
    loc = db.get(MmLocation, r.location_id) if r.location_id else None
    return {"id": r.id, "material_id": r.material_id, "material": m.code if m else "?", "material_name": m.name if m else "",
            "unit": m.unit if m else "", "quantity": r.quantity, "reserved_qty": r.reserved_qty, "issued_qty": r.issued_qty,
            "consumed_qty": r.consumed_qty, "short_qty": max(r.quantity - r.reserved_qty - r.issued_qty, 0.0) if r.status == "short" else 0.0,
            "status": r.status, "location_id": r.location_id, "location": loc.code if loc else None, "source": r.source,
            "issued_to": r.issued_to, "work_order_id": r.work_order_id, "serials": [s for s in (r.serials or "").split(",") if s]}


def summary_status(rows: list[dict[str, Any]]) -> str:
    live = [r for r in rows if r["status"] != "released"]
    if not rows:
        return "none"
    if not live:
        return "released"
    if any(r["status"] == "short" for r in live):
        return "short"
    if all(r["status"] == "consumed" for r in live):
        return "installed"
    if all(r["status"] in ("issued", "consumed") for r in live):
        return "issued"
    return "reserved"


def order_view(db: Session, tenant_id: int, order_id: Any) -> dict[str, Any]:
    order = _order(db, tenant_id, order_id)
    rows = [_res_out(db, r) for r in _reservations(db, tenant_id, order.id)]
    events = db.query(MmOrderEvent).filter(MmOrderEvent.tenant_id == tenant_id, MmOrderEvent.order_id == order.id).order_by(MmOrderEvent.id.desc()).limit(40)
    out = {"order_id": order.id, "enabled": mm.enabled(db, tenant_id), "auto": mm.settings(db, tenant_id).auto_orders,
           "status": summary_status(rows), "lines": rows,
           "events": [{"event": e.event, "status": e.status, "message": e.message, "source": e.source, "at": e.created_at} for e in events],
           "purchase_orders": mm.list_pos(db, tenant_id, order_id=order.id),
           "movements": mm.movements(db, tenant_id, order_id=order.id, limit=60)}
    if not rows:
        need = requirements(db, tenant_id, order)
        out["needs"] = need["lines"]
        out["facts"] = need["facts"]
    return out


def orders_overview(db: Session, tenant_id: int, status: str = "", limit: int = 200) -> list[dict[str, Any]]:
    """The orders Material Management serves - one row each, newest first."""
    from app.models.crm import Party
    from app.models.orders import Order

    ids = [oid for (oid,) in db.query(MmReservation.order_id).filter(MmReservation.tenant_id == tenant_id).group_by(MmReservation.order_id)
           .order_by(MmReservation.order_id.desc()).limit(max(1, min(limit, 500)))]
    out = []
    for oid in ids:
        rows = [_res_out(db, r) for r in _reservations(db, tenant_id, oid)]
        st = summary_status(rows)
        if status and st != status:
            continue
        order = db.get(Order, oid)
        party = db.get(Party, order.party_id) if order is not None else None
        last = db.query(MmOrderEvent).filter(MmOrderEvent.tenant_id == tenant_id, MmOrderEvent.order_id == oid).order_by(MmOrderEvent.id.desc()).first()
        out.append({"order_id": oid, "customer": party.name if party else None, "order_status": order.status.value if order else None,
                    "status": st, "lines": len(rows), "short": sum(r["short_qty"] for r in rows),
                    "materials": ", ".join(f"{r['quantity']:g} {r['material']}" for r in rows if r["status"] != "released")[:300],
                    "last": last.message if last else "", "at": last.created_at if last else None})
    return out
