"""Material Management - complete lifecycle: of each material in the catalog, and of each unit (serial number).

  a material   draft -> active -> phase out -> end of life -> obsolete
               draft:        set up, not used yet (not bought, not reserved)
               active:       bought and used
               phase out:    no longer bought; orders use up its stock first, then its successor
               end of life:  no longer bought or used - orders get its successor
               obsolete:     retired (inactive); only when none of it is left in good stock or set aside for an order
               with a successor, manufacturer / part number, HSN code, warranty months, end of sale and end of support dates

  a unit       received (vendor, purchase order, date, warranty from the material's months) -> in stock -> reserved -> issued
               -> installed at the customer -> returned (blocked, checked) -> refurbished back to stock, or faulty -> sent to
               the vendor (RMA) -> replaced / credited, or disposed of (e-waste certificate). Every step is in its history:
               the stock movements that carried it and its own events.

  warranty     units whose warranty runs out soon (in stock or installed) - so a claim is made in time
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crm_core import material_service as mm
from app.models.materials import (
    LIFECYCLE, MmLocation, MmMaterial, MmMovement, MmReservation, MmRma, MmSerial, MmSerialEvent, MmStock, MmVendor,
)
from app.timeutils import utcnow

# what may follow what - a step back to active is allowed from phase out (a decision reversed), never from end of life on
NEXT: dict[str, tuple[str, ...]] = {
    "draft": ("active", "obsolete"), "active": ("phase_out", "end_of_life"), "phase_out": ("active", "end_of_life"),
    "end_of_life": ("obsolete",), "obsolete": (),
}
LABEL = {"draft": "Draft", "active": "Active", "phase_out": "Phase out", "end_of_life": "End of life", "obsolete": "Obsolete"}
EPS = 1e-9


def _date(value: Any, what: str) -> dt.date | None:
    if value in (None, ""):
        return None
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError:
        raise ValueError(f"{what} must be a date (YYYY-MM-DD)") from None


def set_lifecycle(db: Session, tenant_id: int, material_ref: Any, state: str, successor: Any = None, end_of_sale: Any = None,
                  end_of_support: Any = None, note: str = "", user_id: int | None = None) -> dict[str, Any]:
    m = mm.material(db, tenant_id, material_ref)
    current = m.lifecycle or "active"
    if state not in LIFECYCLE:
        raise ValueError(f"A material is {', '.join(LIFECYCLE)}")
    if state != current and state not in NEXT[current]:
        allowed = ", ".join(LABEL[s] for s in NEXT[current]) or "nothing - it is retired"
        raise ValueError(f"{m.code} is {LABEL[current]} - it can go to {allowed}")
    if successor not in (None, ""):
        s = mm.material(db, tenant_id, successor)
        if s.id == m.id:
            raise ValueError("A material can't be its own successor")
        if (s.lifecycle or "active") not in ("active", "draft"):
            raise ValueError(f"{s.code} is {LABEL[s.lifecycle]} - the successor must be active")
        if s.unit != m.unit:
            raise ValueError(f"{s.code} is counted in {s.unit}, {m.code} in {m.unit} - pick a successor counted the same way")
        m.successor_id = s.id
    elif successor == "":
        m.successor_id = None
    if state == "end_of_life" and not m.successor_id:
        raise ValueError(f"Name the successor orders get instead of {m.code}")
    if state == "obsolete":
        t = mm.totals_of(db, tenant_id, m.id)
        held = db.query(func.count(MmReservation.id)).filter(MmReservation.tenant_id == tenant_id, MmReservation.material_id == m.id,
                                                             MmReservation.status.in_(("reserved", "short", "issued"))).scalar() or 0
        if t["on_hand"] > EPS or held:
            raise ValueError(f"{m.code} still has {t['on_hand']:g} {m.unit} in good stock and {held} order(s) holding it - "
                             "use it up, transfer or scrap it first")
        m.active = False
    elif state in ("active", "phase_out", "end_of_life"):
        m.active = True
    if end_of_sale not in (None,):
        m.end_of_sale = _date(end_of_sale, "End of sale")
    if end_of_support not in (None,):
        m.end_of_support = _date(end_of_support, "End of support")
    m.lifecycle = state
    if note:
        m.description = ((m.description + "\n") if m.description else "") + f"[{utcnow():%Y-%m-%d}] {LABEL[state]}: {note}"[:400]
    db.flush()
    return mm.material_out(db, tenant_id, m)


def successor_for(db: Session, tenant_id: int, m: MmMaterial, qty: float = 1.0) -> MmMaterial:
    """What an order gets for a material that isn't active: a phased-out one while its free stock covers the need, else -
    and for end of life / obsolete always - its successor (followed down the chain); the material itself when there is none."""
    seen: set[int] = set()
    cur = m
    while (cur.lifecycle or "active") not in ("active",) and cur.id not in seen:
        seen.add(cur.id)
        if cur.lifecycle == "phase_out" and mm.totals_of(db, tenant_id, cur.id)["available"] + EPS >= qty:
            return cur
        if cur.lifecycle == "draft":
            return cur
        nxt = db.get(MmMaterial, cur.successor_id) if cur.successor_id else None
        if nxt is None or nxt.tenant_id != tenant_id:
            return cur
        cur = nxt
    return cur


# ---------------------------------------------------------------- units


def _serial(db: Session, tenant_id: int, ref: Any) -> MmSerial:
    text = str(ref or "").strip()
    query = db.query(MmSerial).filter(MmSerial.tenant_id == tenant_id)
    row = query.filter(MmSerial.id == int(text)).first() if text.isdigit() and len(text) < 9 else None
    row = row or query.filter(func.lower(MmSerial.serial) == text.lower()).first()
    if row is None:
        raise ValueError(f"No unit with serial number '{text}'")
    return row


def event(db: Session, tenant_id: int, unit: MmSerial, what: str, note: str = "", reference: str = "", user_id: int | None = None) -> None:
    db.add(MmSerialEvent(tenant_id=tenant_id, serial_id=unit.id, event=what[:30], note=note[:300], reference=reference[:80], user_id=user_id,
                         created_at=utcnow()))
    db.flush()


def unit_out(db: Session, tenant_id: int, s: MmSerial) -> dict[str, Any]:
    m = db.get(MmMaterial, s.material_id)
    loc = db.get(MmLocation, s.location_id) if s.location_id else None
    v = db.get(MmVendor, s.vendor_id) if s.vendor_id else None
    today = utcnow().date()
    warranty = ("none" if not s.warranty_until else "expired" if s.warranty_until < today else
                "expiring" if s.warranty_until <= today + dt.timedelta(days=60) else "active")
    return {"id": s.id, "serial": s.serial, "material_id": s.material_id, "material": m.code if m else "?", "material_name": m.name if m else "",
            "status": s.status, "condition": s.condition or "new", "location": loc.code if loc else None, "order_id": s.order_id,
            "work_order_id": s.work_order_id, "vendor": v.name if v else None, "purchase_order_id": s.purchase_order_id,
            "received_at": s.received_at, "installed_at": s.installed_at, "warranty_until": s.warranty_until, "warranty": warranty,
            "refurbished_count": s.refurbished_count or 0, "rma_id": s.rma_id, "updated_at": s.updated_at}


def unit_history(db: Session, tenant_id: int, ref: Any) -> dict[str, Any]:
    """One unit from the day it came in: every stock movement that carried it, and its own events, oldest first."""
    s = _serial(db, tenant_id, ref)
    steps: list[dict[str, Any]] = []
    for mv in db.query(MmMovement).filter(MmMovement.tenant_id == tenant_id, MmMovement.material_id == s.material_id,
                                          MmMovement.serials.like(f"%{s.serial}%")).order_by(MmMovement.id):
        if s.serial not in (mv.serials or "").split(","):
            continue
        out = mm.movement_out(db, mv)
        steps.append({"at": mv.created_at, "kind": "movement", "event": mv.kind, "label": out["kind_label"],
                      "detail": " → ".join(x for x in (out["from"], out["to"]) if x) + (f" · order #{mv.order_id}" if mv.order_id else "")
                      + (f" · {out['purchase_order']}" if out["purchase_order"] else "") + (f" · {mv.note}" if mv.note else ""),
                      "reference": mv.number})
    for e in db.query(MmSerialEvent).filter(MmSerialEvent.tenant_id == tenant_id, MmSerialEvent.serial_id == s.id).order_by(MmSerialEvent.id):
        steps.append({"at": e.created_at, "kind": "event", "event": e.event, "label": e.event.replace("_", " ").capitalize(), "detail": e.note,
                      "reference": e.reference})
    steps.sort(key=lambda x: x["at"] or utcnow())
    return {**unit_out(db, tenant_id, s), "history": steps}


def _returns_location(db: Session, tenant_id: int, unit: MmSerial) -> MmLocation:
    loc = db.get(MmLocation, unit.location_id) if unit.location_id else None
    if loc is None:
        raise ValueError(f"Unit {unit.serial} isn't at a location - receive it back first")
    return loc


def refurbish(db: Session, tenant_id: int, ref: Any, note: str = "", user_id: int | None = None) -> dict[str, Any]:
    """A returned / blocked unit checked, repaired and tested: back to good stock, as refurbished."""
    s = _serial(db, tenant_id, ref)
    if s.status not in ("returned", "blocked"):
        raise ValueError(f"Unit {s.serial} is {s.status.replace('_', ' ')} - only a returned or blocked unit is refurbished")
    loc = _returns_location(db, tenant_id, s)
    m = db.get(MmMaterial, s.material_id)
    stock = mm.level(db, tenant_id, m.id, loc.id)
    if stock.blocked + EPS < 1:
        raise ValueError(f"No blocked {m.code} at {loc.code} to refurbish")
    stock.blocked -= 1
    stock.on_hand += 1
    mv = MmMovement(tenant_id=tenant_id, number=mm._next(db, tenant_id, MmMovement, "MV"), kind="return", material_id=m.id, quantity=1,
                    from_location_id=loc.id, to_location_id=loc.id, serials=s.serial, unit_cost=m.standard_cost,
                    note="Refurbished - back to good stock", user_id=user_id, created_at=utcnow())
    db.add(mv)
    s.status, s.condition = "in_stock", "refurbished"
    s.refurbished_count = (s.refurbished_count or 0) + 1
    db.flush()
    event(db, tenant_id, s, "refurbished", note or "Tested and refurbished", mv.number, user_id)
    from app.crm_core import material_orders

    material_orders.fill_shortages(db, tenant_id, m, loc)
    return unit_out(db, tenant_id, s)


def mark_faulty(db: Session, tenant_id: int, ref: Any, note: str = "", user_id: int | None = None) -> dict[str, Any]:
    """A unit found faulty: good stock -> blocked (not issued to anyone), condition faulty - ready for an RMA or disposal."""
    s = _serial(db, tenant_id, ref)
    if s.status not in ("in_stock", "returned", "blocked"):
        raise ValueError(f"Unit {s.serial} is {s.status.replace('_', ' ')} - bring it back to a store first")
    loc = _returns_location(db, tenant_id, s)
    m = db.get(MmMaterial, s.material_id)
    if s.status == "in_stock":
        mm.post(db, tenant_id, "block", m, 1, src=loc, serials=[s.serial], note=f"faulty - {note or 'found faulty'}", user_id=user_id)
    s.status, s.condition = "blocked", "faulty"
    db.flush()
    event(db, tenant_id, s, "faulty", note or "Found faulty", "", user_id)
    return unit_out(db, tenant_id, s)


def dispose(db: Session, tenant_id: int, ref: Any, certificate: str = "", note: str = "", user_id: int | None = None) -> dict[str, Any]:
    """A unit beyond repair and not covered by the vendor: scrapped from blocked stock, with the e-waste recycler's certificate."""
    s = _serial(db, tenant_id, ref)
    if s.status not in ("blocked", "returned"):
        raise ValueError(f"Unit {s.serial} is {s.status.replace('_', ' ')} - mark it faulty (blocked) before disposing of it")
    loc = _returns_location(db, tenant_id, s)
    m = db.get(MmMaterial, s.material_id)
    mv = mm.post(db, tenant_id, "scrap", m, 1, src=loc, serials=[s.serial], note=f"blocked - disposed{f' ({certificate})' if certificate else ''}",
                 reference=certificate[:150], user_id=user_id)
    s.status, s.location_id = "scrapped", None
    db.flush()
    event(db, tenant_id, s, "disposed", note or "Disposed of as e-waste", certificate or mv.number, user_id)
    return unit_out(db, tenant_id, s)


def units(db: Session, tenant_id: int, q: str = "", status: str = "", warranty: str = "", material_id: int | None = None,
          limit: int = 300) -> list[dict[str, Any]]:
    query = db.query(MmSerial).filter(MmSerial.tenant_id == tenant_id)
    if q.strip():
        query = query.filter(MmSerial.serial.ilike(f"%{q.strip()}%"))
    if status:
        query = query.filter(MmSerial.status == status)
    if material_id:
        query = query.filter(MmSerial.material_id == material_id)
    today = utcnow().date()
    if warranty == "expiring":
        query = query.filter(MmSerial.warranty_until >= today, MmSerial.warranty_until <= today + dt.timedelta(days=60))
    elif warranty == "expired":
        query = query.filter(MmSerial.warranty_until < today)
    return [unit_out(db, tenant_id, s) for s in query.order_by(MmSerial.id.desc()).limit(max(1, min(limit, 1000)))]


# ---------------------------------------------------------------- the lifecycle at a glance


def overview(db: Session, tenant_id: int) -> dict[str, Any]:
    today = utcnow().date()
    mats = db.query(MmMaterial).filter(MmMaterial.tenant_id == tenant_id).all()
    by_state = {s: 0 for s in LIFECYCLE}
    for m in mats:
        by_state[m.lifecycle or "active"] = by_state.get(m.lifecycle or "active", 0) + 1
    soon = today + dt.timedelta(days=180)
    ending = [{"id": m.id, "code": m.code, "name": m.name, "lifecycle": m.lifecycle, "end_of_sale": m.end_of_sale, "end_of_support": m.end_of_support,
               "successor": (db.get(MmMaterial, m.successor_id).code if m.successor_id and db.get(MmMaterial, m.successor_id) else None),
               "on_hand": mm.totals_of(db, tenant_id, m.id)["on_hand"]}
              for m in mats if (m.end_of_sale and m.end_of_sale <= soon) or (m.end_of_support and m.end_of_support <= soon)
              or (m.lifecycle or "active") in ("phase_out", "end_of_life")]
    units_by = dict(db.query(MmSerial.status, func.count(MmSerial.id)).filter(MmSerial.tenant_id == tenant_id).group_by(MmSerial.status).all())
    cond_by = dict(db.query(MmSerial.condition, func.count(MmSerial.id)).filter(MmSerial.tenant_id == tenant_id).group_by(MmSerial.condition).all())
    expiring = db.query(func.count(MmSerial.id)).filter(MmSerial.tenant_id == tenant_id, MmSerial.status.in_(("in_stock", "installed", "issued")),
                                                        MmSerial.warranty_until >= today, MmSerial.warranty_until <= today + dt.timedelta(days=60)).scalar() or 0
    faulty_in_warranty = db.query(func.count(MmSerial.id)).filter(MmSerial.tenant_id == tenant_id, MmSerial.status.in_(("blocked", "returned")),
                                                                  MmSerial.warranty_until >= today).scalar() or 0
    rmas = dict(db.query(MmRma.status, func.count(MmRma.id)).filter(MmRma.tenant_id == tenant_id).group_by(MmRma.status).all())
    blocked_value = db.query(func.coalesce(func.sum(MmStock.blocked * MmMaterial.standard_cost), 0)).join(
        MmMaterial, MmMaterial.id == MmStock.material_id).filter(MmStock.tenant_id == tenant_id).scalar() or 0
    return {"materials": by_state, "ending": ending[:40], "units": units_by, "conditions": cond_by, "warranty_expiring": int(expiring),
            "faulty_in_warranty": int(faulty_in_warranty), "rmas": rmas,
            "rmas_open": sum(v for k, v in rmas.items() if k in ("requested", "authorised", "shipped")), "blocked_value": round(float(blocked_value), 2)}
