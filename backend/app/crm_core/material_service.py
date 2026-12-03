"""Material Management - master data, stock and purchasing (app/models/materials.py). The order journeys' side of it
is crm_core/material_orders.py.

  master data   materials, locations (warehouse / store / van / returns), vendors, product material lists
  stock         a ledger: every change of stock is a movement (receipt, issue, transfer, adjust, return, block, scrap,
                consume, reserve, release); good stock never goes below zero; serialised materials keep each unit
  purchasing    requisition -> approved -> ordered -> received (in parts); a shortage on an order or a material at its
                reorder point raises one on its own; receiving fills the orders waiting for the material
  overview      what the stock is worth, what is short, below its reorder point, on order, moving today

Material Management is a module of its own (licence "material_management"), like Training & Learning.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models.materials import (
    CATEGORIES, LIFECYCLE, LOCATION_KINDS, MOVEMENT_KINDS, UNITS, VENDOR_INTEGRATIONS, MmLocation, MmMaterial, MmMovement, MmOrderEvent,
    MmProductMaterial, MmPurchaseOrder, MmPurchaseOrderLine, MmReservation, MmSerial, MmSettings, MmStock, MmVendor, MmVendorDoc, MmVendorItem,
)
from app.timeutils import utcnow

MODULE = "material_management"
_CODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,39}$")
EPS = 1e-9


def enabled(db: Session, tenant_id: int) -> bool:
    from app.licensing import enabled as licensed

    return MODULE in licensed(db, tenant_id)


def _num(value: Any, what: str, positive: bool = True, allow_zero: bool = False) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{what} must be a number")
    if positive and (n < 0 or (n == 0 and not allow_zero)):
        raise ValueError(f"{what} must be more than 0" if not allow_zero else f"{what} can't be negative")
    return n


def _q(n: float) -> str:
    return f"{n:g}"


def _next(db: Session, tenant_id: int, model, prefix: str) -> str:
    count = db.query(func.count(model.id)).filter(model.tenant_id == tenant_id).scalar() or 0
    return f"{prefix}-{count + 1:06d}"


# ================================================================== settings


def settings(db: Session, tenant_id: int) -> MmSettings:
    row = db.query(MmSettings).filter(MmSettings.tenant_id == tenant_id).first()
    if row is None:
        row = MmSettings(tenant_id=tenant_id, auto_orders=True, issue_on_dispatch=True, raise_requisitions=True, approve_requisitions=True)
        db.add(row)
        db.flush()
    return row


def settings_out(db: Session, tenant_id: int) -> dict[str, Any]:
    s = settings(db, tenant_id)
    return {"auto_orders": s.auto_orders, "issue_on_dispatch": s.issue_on_dispatch, "raise_requisitions": s.raise_requisitions,
            "approve_requisitions": s.approve_requisitions, "default_location_id": s.default_location_id}


def save_settings(db: Session, tenant_id: int, changes: dict[str, Any]) -> dict[str, Any]:
    s = settings(db, tenant_id)
    for key in ("auto_orders", "issue_on_dispatch", "raise_requisitions", "approve_requisitions"):
        if changes.get(key) is not None:
            setattr(s, key, bool(changes[key]))
    if "default_location_id" in changes:
        loc = changes["default_location_id"]
        s.default_location_id = location(db, tenant_id, loc).id if loc not in (None, "") else None
    db.flush()
    return settings_out(db, tenant_id)


# ================================================================== materials


def material(db: Session, tenant_id: int, ref: Any) -> MmMaterial:
    """A material by id, code or exact name."""
    text = str(ref if not isinstance(ref, dict) else ref.get("id") or ref.get("code") or "").strip()
    if not text:
        raise ValueError("Which material?")
    query = db.query(MmMaterial).filter(MmMaterial.tenant_id == tenant_id)
    found = None
    if text.lstrip("#").isdigit():
        found = query.filter(MmMaterial.id == int(text.lstrip("#"))).first()
    found = found or query.filter(func.lower(MmMaterial.code) == text.lower()).first() or query.filter(func.lower(MmMaterial.name) == text.lower()).first()
    if found is None:
        raise ValueError(f"No material '{text}' - add it under Material Management -> Materials")
    return found


def find_material(db: Session, tenant_id: int, text: str) -> MmMaterial | None:
    """The material a product or order line names - by code or name, exactly, else the only one whose name contains it."""
    t = str(text or "").strip()
    if not t:
        return None
    query = db.query(MmMaterial).filter(MmMaterial.tenant_id == tenant_id, MmMaterial.active.is_(True))
    exact = query.filter(or_(func.lower(MmMaterial.code) == t.lower(), func.lower(MmMaterial.name) == t.lower())).first()
    if exact is not None:
        return exact
    like = query.filter(MmMaterial.name.ilike(f"%{t}%")).limit(2).all()
    return like[0] if len(like) == 1 else None


def totals_of(db: Session, tenant_id: int, material_id: int) -> dict[str, float]:
    row = db.query(func.coalesce(func.sum(MmStock.on_hand), 0), func.coalesce(func.sum(MmStock.reserved), 0),
                   func.coalesce(func.sum(MmStock.blocked), 0)).filter(MmStock.tenant_id == tenant_id, MmStock.material_id == material_id).one()
    on_hand, reserved, blocked = float(row[0]), float(row[1]), float(row[2])
    short = db.query(func.coalesce(func.sum(MmReservation.quantity - MmReservation.reserved_qty - MmReservation.issued_qty), 0)).filter(
        MmReservation.tenant_id == tenant_id, MmReservation.material_id == material_id, MmReservation.status == "short").scalar() or 0
    on_order = db.query(func.coalesce(func.sum(MmPurchaseOrderLine.quantity - MmPurchaseOrderLine.received_qty), 0)).join(
        MmPurchaseOrder, MmPurchaseOrder.id == MmPurchaseOrderLine.purchase_order_id).filter(
        MmPurchaseOrderLine.tenant_id == tenant_id, MmPurchaseOrderLine.material_id == material_id,
        MmPurchaseOrder.status.in_(("requested", "approved", "ordered", "partially_received"))).scalar() or 0
    return {"on_hand": on_hand, "reserved": reserved, "available": on_hand - reserved, "blocked": blocked, "short": float(short),
            "on_order": float(on_order)}


def material_out(db: Session, tenant_id: int, m: MmMaterial, with_stock: bool = True) -> dict[str, Any]:
    vendor = db.get(MmVendor, m.vendor_id) if m.vendor_id else None
    out = {"id": m.id, "code": m.code, "name": m.name, "description": m.description, "category": m.category, "unit": m.unit,
           "serialised": m.serialised, "standard_cost": m.standard_cost, "reorder_point": m.reorder_point, "reorder_qty": m.reorder_qty,
           "lead_time_days": m.lead_time_days, "vendor_id": m.vendor_id, "vendor": vendor.name if vendor else None,
           "inventory_type": m.inventory_type, "active": m.active,
           "lifecycle": m.lifecycle or "active", "successor_id": m.successor_id,
           "successor": (lambda s: s.code if s else None)(db.get(MmMaterial, m.successor_id) if m.successor_id else None),
           "manufacturer": m.manufacturer or "", "mfr_part_no": m.mfr_part_no or "", "hsn_code": m.hsn_code or "",
           "warranty_months": m.warranty_months if m.warranty_months is not None else 12, "end_of_sale": m.end_of_sale, "end_of_support": m.end_of_support}
    if with_stock:
        t = totals_of(db, tenant_id, m.id)
        out.update(t, value=round(t["on_hand"] * (m.standard_cost or 0), 2),
                   below_reorder=bool(m.reorder_point and t["available"] + t["on_order"] <= m.reorder_point))
    return out


def list_materials(db: Session, tenant_id: int, q: str = "", category: str = "", active_only: bool = False) -> list[dict[str, Any]]:
    query = db.query(MmMaterial).filter(MmMaterial.tenant_id == tenant_id)
    if q.strip():
        query = query.filter(or_(MmMaterial.code.ilike(f"%{q.strip()}%"), MmMaterial.name.ilike(f"%{q.strip()}%")))
    if category:
        query = query.filter(MmMaterial.category == category)
    if active_only:
        query = query.filter(MmMaterial.active.is_(True))
    return [material_out(db, tenant_id, m) for m in query.order_by(MmMaterial.code).limit(500)]


def save_material(db: Session, tenant_id: int, data: dict[str, Any], material_id: int | None = None) -> MmMaterial:
    m = db.get(MmMaterial, material_id) if material_id else None
    if material_id and (m is None or m.tenant_id != tenant_id):
        raise ValueError("Material not found")
    if m is None:
        code = str(data.get("code") or "").strip().upper()
        if not _CODE.fullmatch(code):
            raise ValueError("A material code is 1-40 letters, digits, '.', '-', '_' or '/' (e.g. ONT-GPON-01)")
        if db.query(MmMaterial.id).filter(MmMaterial.tenant_id == tenant_id, func.lower(MmMaterial.code) == code.lower()).first():
            raise ValueError(f"There is already a material {code}")
        m = MmMaterial(tenant_id=tenant_id, code=code, name="")
        db.add(m)
    if "name" in data or not m.name:
        name = str(data.get("name") or "").strip()
        if not name:
            raise ValueError("A material needs a name")
        m.name = name[:200]
    if "description" in data:
        m.description = str(data.get("description") or "")
    if data.get("category") is not None:
        if data["category"] not in CATEGORIES:
            raise ValueError(f"Category is one of {', '.join(CATEGORIES)}")
        m.category = data["category"]
    if data.get("unit") is not None:
        unit = str(data["unit"]).upper()
        if unit not in UNITS:
            raise ValueError(f"Unit is one of {', '.join(UNITS)}")
        m.unit = unit
    if data.get("serialised") is not None:
        if bool(data["serialised"]) != bool(m.serialised) and m.id and totals_of(db, tenant_id, m.id)["on_hand"] > 0:
            raise ValueError(f"{m.code} is in stock - whether it is serialised can change only with no stock")
        m.serialised = bool(data["serialised"])
    for key, what in (("standard_cost", "The cost"), ("reorder_point", "The reorder point"), ("reorder_qty", "The reorder quantity")):
        if data.get(key) not in (None, ""):
            setattr(m, key, _num(data[key], what, allow_zero=True))
    if data.get("lead_time_days") not in (None, ""):
        m.lead_time_days = int(_num(data["lead_time_days"], "The lead time", allow_zero=True))
    if "vendor_id" in data:
        m.vendor_id = vendor(db, tenant_id, data["vendor_id"]).id if data["vendor_id"] not in (None, "") else None
    if "inventory_type" in data:
        m.inventory_type = str(data.get("inventory_type") or "").strip()[:60]
    for key, size in (("manufacturer", 120), ("mfr_part_no", 80), ("hsn_code", 20)):
        if key in data:
            setattr(m, key, str(data.get(key) or "").strip()[:size])
    if data.get("warranty_months") not in (None, ""):
        m.warranty_months = int(_num(data["warranty_months"], "The warranty", allow_zero=True))
    if m.id is None or not m.lifecycle:
        # a new material starts as a draft or active; later changes go through its lifecycle (material_lifecycle.set_lifecycle)
        state = str(data.get("lifecycle") or "active")
        if state not in ("draft", "active"):
            raise ValueError("A new material starts as draft or active")
        m.lifecycle = state
    if data.get("active") is not None:
        m.active = bool(data["active"])
    db.flush()
    return m


# ================================================================== locations and vendors


def location(db: Session, tenant_id: int, ref: Any) -> MmLocation:
    text = str(ref or "").strip()
    query = db.query(MmLocation).filter(MmLocation.tenant_id == tenant_id)
    found = query.filter(MmLocation.id == int(text.lstrip("#"))).first() if text.lstrip("#").isdigit() else None
    found = found or query.filter(func.lower(MmLocation.code) == text.lower()).first() or query.filter(func.lower(MmLocation.name) == text.lower()).first()
    if found is None:
        raise ValueError(f"No location '{text}' - add it under Material Management -> Setup")
    return found


def location_out(db: Session, tenant_id: int, loc: MmLocation) -> dict[str, Any]:
    row = db.query(func.count(MmStock.id), func.coalesce(func.sum(MmStock.on_hand * MmMaterial.standard_cost), 0)).join(
        MmMaterial, MmMaterial.id == MmStock.material_id).filter(MmStock.location_id == loc.id, MmStock.on_hand > 0).one()
    return {"id": loc.id, "code": loc.code, "name": loc.name, "kind": loc.kind, "region": loc.region, "address": loc.address,
            "technician_id": loc.technician_id, "is_default": loc.is_default, "active": loc.active,
            "materials": int(row[0] or 0), "value": round(float(row[1] or 0), 2)}


def list_locations(db: Session, tenant_id: int) -> list[dict[str, Any]]:
    return [location_out(db, tenant_id, l) for l in db.query(MmLocation).filter(MmLocation.tenant_id == tenant_id).order_by(MmLocation.code)]


def save_location(db: Session, tenant_id: int, data: dict[str, Any], location_id: int | None = None) -> MmLocation:
    loc = db.get(MmLocation, location_id) if location_id else None
    if location_id and (loc is None or loc.tenant_id != tenant_id):
        raise ValueError("Location not found")
    if loc is None:
        code = str(data.get("code") or "").strip().upper()
        if not _CODE.fullmatch(code):
            raise ValueError("A location code is 1-40 letters or digits (e.g. WH-BLR)")
        if db.query(MmLocation.id).filter(MmLocation.tenant_id == tenant_id, func.lower(MmLocation.code) == code.lower()).first():
            raise ValueError(f"There is already a location {code}")
        loc = MmLocation(tenant_id=tenant_id, code=code, name="")
        db.add(loc)
    if "name" in data or not loc.name:
        name = str(data.get("name") or "").strip()
        if not name:
            raise ValueError("A location needs a name")
        loc.name = name[:150]
    if data.get("kind") is not None:
        if data["kind"] not in LOCATION_KINDS:
            raise ValueError(f"Kind is one of {', '.join(LOCATION_KINDS)}")
        loc.kind = data["kind"]
    for key, size in (("region", 100), ("address", 400)):
        if key in data:
            setattr(loc, key, str(data.get(key) or "").strip()[:size])
    if "technician_id" in data:
        loc.technician_id = int(data["technician_id"]) if data["technician_id"] not in (None, "") else None
    if data.get("active") is not None:
        loc.active = bool(data["active"])
    db.flush()
    if data.get("is_default"):
        for other in db.query(MmLocation).filter(MmLocation.tenant_id == tenant_id, MmLocation.id != loc.id):
            other.is_default = False
        loc.is_default = True
        settings(db, tenant_id).default_location_id = loc.id
    elif data.get("is_default") is False:
        loc.is_default = False
    db.flush()
    return loc


def vendor(db: Session, tenant_id: int, ref: Any) -> MmVendor:
    text = str(ref or "").strip()
    query = db.query(MmVendor).filter(MmVendor.tenant_id == tenant_id)
    found = query.filter(MmVendor.id == int(text)).first() if text.isdigit() else query.filter(func.lower(MmVendor.name) == text.lower()).first()
    if found is None:
        raise ValueError(f"No vendor '{text}'")
    return found


def vendor_out(v: MmVendor) -> dict[str, Any]:
    return {"id": v.id, "name": v.name, "email": v.email, "phone": v.phone, "lead_time_days": v.lead_time_days, "active": v.active,
            "code": v.code or "", "gstin": v.gstin or "", "contact_name": v.contact_name or "", "address": v.address or "",
            "integration": v.integration or "manual", "hub_prefix": v.hub_prefix or "VENDOR", "payment_terms_days": v.payment_terms_days or 30,
            "currency": v.currency or "INR", "notes": v.notes or ""}


def best_offer(db: Session, tenant_id: int, m: MmMaterial) -> MmVendorItem | None:
    """The offer a material is bought on: the preferred one still valid, else the cheapest valid one of an active vendor."""
    today = utcnow().date()
    rows = [(o, v) for o, v in db.query(MmVendorItem, MmVendor).join(MmVendor, MmVendor.id == MmVendorItem.vendor_id).filter(
        MmVendorItem.tenant_id == tenant_id, MmVendorItem.material_id == m.id, MmVendor.active.is_(True))
        if o.valid_to is None or o.valid_to >= today]
    if not rows:
        return None
    return sorted(rows, key=lambda ov: (not ov[0].preferred, ov[0].unit_price or 0))[0][0]


def save_vendor(db: Session, tenant_id: int, data: dict[str, Any], vendor_id: int | None = None) -> MmVendor:
    v = db.get(MmVendor, vendor_id) if vendor_id else None
    if vendor_id and (v is None or v.tenant_id != tenant_id):
        raise ValueError("Vendor not found")
    if v is None:
        v = MmVendor(tenant_id=tenant_id, name="")
        db.add(v)
    if "name" in data or not v.name:
        name = str(data.get("name") or "").strip()
        if not name:
            raise ValueError("A vendor needs a name")
        v.name = name[:150]
    for key, size in (("email", 200), ("phone", 40), ("code", 40), ("contact_name", 120), ("address", 400)):
        if key in data:
            setattr(v, key, str(data.get(key) or "").strip()[:size])
    if "gstin" in data:
        from app.crm_core import contact_format

        gstin = "".join(str(data.get("gstin") or "").split()).upper()
        if gstin and contact_format.format_problem("gstin", gstin):
            raise ValueError(f"The vendor's GSTIN {contact_format.format_problem('gstin', gstin)}")
        v.gstin = gstin
    if data.get("integration") is not None:
        if data["integration"] not in VENDOR_INTEGRATIONS:
            raise ValueError(f"Documents go to the vendor by {', '.join(VENDOR_INTEGRATIONS)}")
        v.integration = data["integration"]
    if data.get("hub_prefix") not in (None, ""):
        prefix = re.sub(r"[^A-Z0-9_]", "", str(data["hub_prefix"]).upper())[:30]
        if not prefix:
            raise ValueError("The Integration Hub prefix is letters, digits or _ (e.g. VENDOR)")
        v.hub_prefix = prefix
    if data.get("payment_terms_days") not in (None, ""):
        v.payment_terms_days = int(_num(data["payment_terms_days"], "The payment terms", allow_zero=True))
    if data.get("currency"):
        v.currency = str(data["currency"]).upper()[:3]
    if "notes" in data:
        v.notes = str(data.get("notes") or "")[:4000]
    if data.get("lead_time_days") not in (None, ""):
        v.lead_time_days = int(_num(data["lead_time_days"], "The lead time", allow_zero=True))
    if data.get("active") is not None:
        v.active = bool(data["active"])
    db.flush()
    return v


# ================================================================== stock: the ledger


def level(db: Session, tenant_id: int, material_id: int, location_id: int, create: bool = True) -> MmStock | None:
    row = db.query(MmStock).filter(MmStock.material_id == material_id, MmStock.location_id == location_id).first()
    if row is None and create:
        row = MmStock(tenant_id=tenant_id, material_id=material_id, location_id=location_id, on_hand=0.0, reserved=0.0, blocked=0.0)
        db.add(row)
        db.flush()
    return row


def stock_rows(db: Session, tenant_id: int, material_id: int | None = None, location_id: int | None = None) -> list[dict[str, Any]]:
    query = db.query(MmStock, MmMaterial, MmLocation).join(MmMaterial, MmMaterial.id == MmStock.material_id).join(
        MmLocation, MmLocation.id == MmStock.location_id).filter(MmStock.tenant_id == tenant_id)
    if material_id:
        query = query.filter(MmStock.material_id == material_id)
    if location_id:
        query = query.filter(MmStock.location_id == location_id)
    out = []
    for s, m, loc in query.order_by(MmMaterial.code, MmLocation.code).limit(2000):
        if s.on_hand <= EPS and s.blocked <= EPS and s.reserved <= EPS:
            continue
        out.append({"material_id": m.id, "material": m.code, "material_name": m.name, "unit": m.unit, "location_id": loc.id,
                    "location": loc.code, "location_name": loc.name, "on_hand": s.on_hand, "reserved": s.reserved,
                    "available": s.on_hand - s.reserved, "blocked": s.blocked, "value": round(s.on_hand * (m.standard_cost or 0), 2)})
    return out


def _serials(raw: Any) -> list[str]:
    if isinstance(raw, list):
        items = raw
    else:
        items = re.split(r"[\s,;]+", str(raw or ""))
    return list(dict.fromkeys(s.strip() for s in items if str(s).strip()))


def post(db: Session, tenant_id: int, kind: str, m: MmMaterial, quantity: float, *, src: MmLocation | None = None, dst: MmLocation | None = None,
         order_id: int | None = None, work_order_id: int | None = None, purchase_order_id: int | None = None, serials: list[str] | None = None,
         reference: str = "", note: str = "", user_id: int | None = None, unit_cost: float | None = None, from_reserved: float = 0.0) -> MmMovement:
    """One movement, and the stock it changes. `from_reserved`: of an issue / transfer out, how much was set aside for the
    order (it leaves the reserved figure too)."""
    if kind not in MOVEMENT_KINDS:
        raise ValueError(f"Unknown movement '{kind}'")
    qty = float(quantity)
    if qty <= EPS and kind not in ("adjust",):
        raise ValueError("The quantity must be more than 0")
    serials = serials or []
    if serials and m.serialised and len(serials) != int(round(abs(qty))):
        raise ValueError(f"{m.code} is serialised: give one serial number per unit ({_q(abs(qty))} units, {len(serials)} serials)")
    if src is not None:
        s = level(db, tenant_id, m.id, src.id)
        if kind in ("scrap", "rma") and note.startswith("blocked"):
            if s.blocked + EPS < qty:
                raise ValueError(f"Only {_q(s.blocked)} {m.unit} of {m.code} are blocked at {src.code}")
            s.blocked -= qty
        elif kind == "adjust":
            s.on_hand = max(0.0, s.on_hand + qty)
        elif kind == "block":
            if s.on_hand - s.reserved + EPS < qty:
                raise ValueError(f"Only {_q(s.on_hand - s.reserved)} {m.unit} of {m.code} are free at {src.code}")
            s.on_hand -= qty
            s.blocked += qty
        else:
            free = s.on_hand - s.reserved + min(from_reserved, s.reserved)
            if free + EPS < qty:
                raise ValueError(f"Only {_q(max(free, 0))} {m.unit} of {m.code} {'are' if free != 1 else 'is'} free at {src.code} - "
                                 f"{_q(qty)} asked")
            s.on_hand -= qty
            s.reserved = max(0.0, s.reserved - min(from_reserved, qty))
    if dst is not None and kind not in ("block", "adjust"):
        d = level(db, tenant_id, m.id, dst.id)
        if kind == "return" and dst.kind == "returns":
            d.blocked += qty  # back from a customer - checked before it is good stock again
        else:
            d.on_hand += qty
    if dst is not None and kind == "adjust" and src is None:
        d = level(db, tenant_id, m.id, dst.id)
        d.on_hand = max(0.0, d.on_hand + qty)
    mv = MmMovement(tenant_id=tenant_id, number=_next(db, tenant_id, MmMovement, "MV"), kind=kind, material_id=m.id, quantity=qty,
                    from_location_id=src.id if src else None, to_location_id=dst.id if dst else None, order_id=order_id,
                    work_order_id=work_order_id, purchase_order_id=purchase_order_id, serials=",".join(serials),
                    unit_cost=m.standard_cost if unit_cost is None else unit_cost, reference=str(reference or "")[:150],
                    note=str(note or "")[:400], user_id=user_id, created_at=utcnow())
    db.add(mv)
    db.flush()
    return mv


def movement_out(db: Session, mv: MmMovement) -> dict[str, Any]:
    m = db.get(MmMaterial, mv.material_id)
    src = db.get(MmLocation, mv.from_location_id) if mv.from_location_id else None
    dst = db.get(MmLocation, mv.to_location_id) if mv.to_location_id else None
    po = db.get(MmPurchaseOrder, mv.purchase_order_id) if mv.purchase_order_id else None
    return {"id": mv.id, "number": mv.number, "kind": mv.kind, "kind_label": MOVEMENT_KINDS.get(mv.kind, mv.kind), "material_id": mv.material_id,
            "material": m.code if m else "?", "material_name": m.name if m else "", "unit": m.unit if m else "", "quantity": mv.quantity,
            "from": src.code if src else None, "to": dst.code if dst else None, "order_id": mv.order_id, "work_order_id": mv.work_order_id,
            "purchase_order": po.number if po else None, "serials": [s for s in (mv.serials or "").split(",") if s], "reference": mv.reference,
            "note": mv.note, "value": round(abs(mv.quantity) * (mv.unit_cost or 0), 2), "at": mv.created_at}


def movements(db: Session, tenant_id: int, material_id: int | None = None, location_id: int | None = None, order_id: int | None = None,
              kind: str = "", limit: int = 200) -> list[dict[str, Any]]:
    query = db.query(MmMovement).filter(MmMovement.tenant_id == tenant_id)
    if material_id:
        query = query.filter(MmMovement.material_id == material_id)
    if location_id:
        query = query.filter(or_(MmMovement.from_location_id == location_id, MmMovement.to_location_id == location_id))
    if order_id:
        query = query.filter(MmMovement.order_id == order_id)
    if kind:
        query = query.filter(MmMovement.kind == kind)
    return [movement_out(db, mv) for mv in query.order_by(MmMovement.id.desc()).limit(max(1, min(limit, 1000)))]


def _add_serials(db: Session, tenant_id: int, m: MmMaterial, serials: list[str], loc: MmLocation, status: str = "in_stock",
                 purchase_order_id: int | None = None, vendor_id: int | None = None, condition: str = "new") -> None:
    """Units coming in - each with who supplied it, when, and its warranty (the material's months from today)."""
    now = utcnow()
    for serial in serials:
        row = db.query(MmSerial).filter(MmSerial.tenant_id == tenant_id, MmSerial.material_id == m.id, MmSerial.serial == serial).first()
        if row is not None and row.status in ("in_stock", "reserved", "blocked"):
            raise ValueError(f"{m.code} serial {serial} is already in stock at {db.get(MmLocation, row.location_id).code if row.location_id else '?'}")
        if row is None:
            row = MmSerial(tenant_id=tenant_id, material_id=m.id, serial=serial)
            db.add(row)
        row.location_id, row.status, row.order_id, row.work_order_id = loc.id, status, None, None
        row.received_at, row.condition, row.installed_at = now, condition, None
        row.purchase_order_id = purchase_order_id or row.purchase_order_id
        row.vendor_id = vendor_id or row.vendor_id or m.vendor_id
        months = m.warranty_months if m.warranty_months is not None else 12
        row.warranty_until = (now.date() + dt.timedelta(days=round(months * 30.44))) if months else None
    db.flush()


def receive(db: Session, tenant_id: int, material_ref: Any, location_ref: Any, quantity: Any, serials: Any = None, unit_cost: Any = None,
            reference: str = "", user_id: int | None = None, purchase_order_id: int | None = None, fill: bool = True) -> dict[str, Any]:
    """Goods in - from a vendor (with or without a purchase order) or found in a count. Fills the orders waiting for it."""
    m = material(db, tenant_id, material_ref)
    loc = location(db, tenant_id, location_ref)
    qty = _num(quantity, "The quantity")
    nums = _serials(serials)
    if m.serialised and nums and len(nums) != int(qty):
        raise ValueError(f"{m.code} is serialised: {int(qty)} units need {int(qty)} serial numbers ({len(nums)} given)")
    if nums:
        po = db.get(MmPurchaseOrder, purchase_order_id) if purchase_order_id else None
        _add_serials(db, tenant_id, m, nums, loc, purchase_order_id=purchase_order_id, vendor_id=po.vendor_id if po else None)
    mv = post(db, tenant_id, "receipt", m, qty, dst=loc, serials=nums, reference=reference, user_id=user_id,
              unit_cost=_num(unit_cost, "The unit cost", allow_zero=True) if unit_cost not in (None, "") else None,
              purchase_order_id=purchase_order_id)
    filled: list[dict[str, Any]] = []
    if fill:
        from app.crm_core import material_orders

        filled = material_orders.fill_shortages(db, tenant_id, m, loc)
    return {"movement": movement_out(db, mv), "filled": filled}


def transfer(db: Session, tenant_id: int, material_ref: Any, from_ref: Any, to_ref: Any, quantity: Any, serials: Any = None,
             reference: str = "", user_id: int | None = None) -> dict[str, Any]:
    m = material(db, tenant_id, material_ref)
    src, dst = location(db, tenant_id, from_ref), location(db, tenant_id, to_ref)
    if src.id == dst.id:
        raise ValueError("Choose two different locations")
    qty = _num(quantity, "The quantity")
    nums = _serials(serials) or (_pick_serials(db, tenant_id, m, src, int(qty)) if m.serialised else [])
    mv = post(db, tenant_id, "transfer", m, qty, src=src, dst=dst, serials=nums, reference=reference, user_id=user_id)
    for serial in nums:
        row = db.query(MmSerial).filter(MmSerial.tenant_id == tenant_id, MmSerial.material_id == m.id, MmSerial.serial == serial).first()
        if row is not None:
            row.location_id = dst.id
    filled = []
    from app.crm_core import material_orders

    filled = material_orders.fill_shortages(db, tenant_id, m, dst)
    return {"movement": movement_out(db, mv), "filled": filled}


def adjust(db: Session, tenant_id: int, material_ref: Any, location_ref: Any, counted: Any, reason: str = "", user_id: int | None = None) -> dict[str, Any]:
    """A count: the good stock at a location is set to what was counted (never below what is reserved for orders)."""
    m = material(db, tenant_id, material_ref)
    loc = location(db, tenant_id, location_ref)
    count = _num(counted, "The counted quantity", allow_zero=True)
    s = level(db, tenant_id, m.id, loc.id)
    if count + EPS < s.reserved:
        raise ValueError(f"{_q(s.reserved)} {m.unit} of {m.code} at {loc.code} are reserved for orders - release them before counting lower")
    delta = count - s.on_hand
    if abs(delta) <= EPS:
        return {"movement": None, "note": "The count matches the stock"}
    mv = post(db, tenant_id, "adjust", m, delta, src=loc, reference="Count", note=reason or f"Counted {_q(count)}", user_id=user_id)
    return {"movement": movement_out(db, mv)}


def scrap(db: Session, tenant_id: int, material_ref: Any, location_ref: Any, quantity: Any, from_blocked: bool = True, reason: str = "",
          user_id: int | None = None) -> dict[str, Any]:
    m = material(db, tenant_id, material_ref)
    loc = location(db, tenant_id, location_ref)
    qty = _num(quantity, "The quantity")
    mv = post(db, tenant_id, "scrap", m, qty, src=loc, note=("blocked - " if from_blocked else "") + (reason or "scrapped"), user_id=user_id)
    return {"movement": movement_out(db, mv)}


def release_blocked(db: Session, tenant_id: int, material_ref: Any, location_ref: Any, quantity: Any, user_id: int | None = None) -> dict[str, Any]:
    """Returned units checked and fine: blocked -> good stock (at the same location)."""
    m = material(db, tenant_id, material_ref)
    loc = location(db, tenant_id, location_ref)
    qty = _num(quantity, "The quantity")
    s = level(db, tenant_id, m.id, loc.id)
    if s.blocked + EPS < qty:
        raise ValueError(f"Only {_q(s.blocked)} {m.unit} of {m.code} are blocked at {loc.code}")
    s.blocked -= qty
    s.on_hand += qty
    mv = MmMovement(tenant_id=tenant_id, number=_next(db, tenant_id, MmMovement, "MV"), kind="return", material_id=m.id, quantity=qty,
                    from_location_id=loc.id, to_location_id=loc.id, unit_cost=m.standard_cost, note="Checked - back to good stock",
                    user_id=user_id, created_at=utcnow())
    db.add(mv)
    for row in db.query(MmSerial).filter(MmSerial.tenant_id == tenant_id, MmSerial.material_id == m.id, MmSerial.location_id == loc.id,
                                         MmSerial.status.in_(("returned", "blocked"))).limit(int(qty)):
        row.status = "in_stock"
    db.flush()
    from app.crm_core import material_orders

    return {"movement": movement_out(db, mv), "filled": material_orders.fill_shortages(db, tenant_id, m, loc)}


def _pick_serials(db: Session, tenant_id: int, m: MmMaterial, loc: MmLocation, count: int, order_id: int | None = None) -> list[str]:
    """The units to take out - those already set aside for the order first, then the oldest in stock."""
    if count <= 0:
        return []
    rows = []
    if order_id:
        rows = db.query(MmSerial).filter(MmSerial.tenant_id == tenant_id, MmSerial.material_id == m.id, MmSerial.location_id == loc.id,
                                         MmSerial.status == "reserved", MmSerial.order_id == order_id).order_by(MmSerial.id).limit(count).all()
    if len(rows) < count:
        rows += db.query(MmSerial).filter(MmSerial.tenant_id == tenant_id, MmSerial.material_id == m.id, MmSerial.location_id == loc.id,
                                          MmSerial.status == "in_stock").order_by(MmSerial.id).limit(count - len(rows)).all()
    return [r.serial for r in rows]


def serials_of(db: Session, tenant_id: int, material_id: int | None = None, order_id: int | None = None, q: str = "", limit: int = 200) -> list[dict[str, Any]]:
    query = db.query(MmSerial).filter(MmSerial.tenant_id == tenant_id)
    if material_id:
        query = query.filter(MmSerial.material_id == material_id)
    if order_id:
        query = query.filter(MmSerial.order_id == order_id)
    if q.strip():
        query = query.filter(MmSerial.serial.ilike(f"%{q.strip()}%"))
    out = []
    for s in query.order_by(MmSerial.id.desc()).limit(max(1, min(limit, 1000))):
        m = db.get(MmMaterial, s.material_id)
        loc = db.get(MmLocation, s.location_id) if s.location_id else None
        out.append({"id": s.id, "serial": s.serial, "material": m.code if m else "?", "material_name": m.name if m else "", "status": s.status,
                    "location": loc.code if loc else None, "order_id": s.order_id, "work_order_id": s.work_order_id, "updated_at": s.updated_at})
    return out


# ================================================================== purchasing


def _po_total(db: Session, po: MmPurchaseOrder) -> float:
    return round(sum(l.quantity * (l.unit_cost or 0) for l in db.query(MmPurchaseOrderLine).filter(MmPurchaseOrderLine.purchase_order_id == po.id)), 2)


def po_out(db: Session, tenant_id: int, po: MmPurchaseOrder) -> dict[str, Any]:
    v = db.get(MmVendor, po.vendor_id) if po.vendor_id else None
    loc = db.get(MmLocation, po.location_id) if po.location_id else None
    lines = []
    for l in db.query(MmPurchaseOrderLine).filter(MmPurchaseOrderLine.purchase_order_id == po.id).order_by(MmPurchaseOrderLine.id):
        m = db.get(MmMaterial, l.material_id)
        lines.append({"id": l.id, "material_id": l.material_id, "material": m.code if m else "?", "material_name": m.name if m else "",
                      "unit": m.unit if m else "", "serialised": bool(m and m.serialised), "quantity": l.quantity, "received_qty": l.received_qty,
                      "open_qty": max(l.quantity - l.received_qty, 0.0), "unit_cost": l.unit_cost})
    docs = db.query(MmVendorDoc).filter(MmVendorDoc.tenant_id == tenant_id, MmVendorDoc.purchase_order_id == po.id).order_by(MmVendorDoc.id).all()
    return {"id": po.id, "number": po.number, "status": po.status, "vendor_id": po.vendor_id, "vendor": v.name if v else None,
            "location_id": po.location_id, "location": loc.code if loc else None, "reason": po.reason, "order_id": po.order_id,
            "expected_date": po.expected_date, "note": po.note, "created_at": po.created_at, "ordered_at": po.ordered_at,
            "received_at": po.received_at, "lines": lines, "total": _po_total(db, po), "kind": "requisition" if po.status in ("requested", "approved") else "order",
            "channel": po.channel or "", "sent_at": po.sent_at, "vendor_ref": po.vendor_ref or "", "acknowledged_at": po.acknowledged_at,
            "promised_date": po.promised_date, "invoice_status": po.invoice_status or "none", "erp_ref": po.erp_ref or "",
            "vendor_integration": v.integration if v else None,
            "documents": [{"id": d.id, "kind": d.kind, "direction": d.direction, "number": d.number, "status": d.status, "channel": d.channel,
                           "amount": d.amount, "note": d.note, "at": d.created_at} for d in docs]}


def list_pos(db: Session, tenant_id: int, status: str = "", order_id: int | None = None) -> list[dict[str, Any]]:
    query = db.query(MmPurchaseOrder).filter(MmPurchaseOrder.tenant_id == tenant_id)
    if status == "open":
        query = query.filter(MmPurchaseOrder.status.in_(("requested", "approved", "ordered", "partially_received")))
    elif status:
        query = query.filter(MmPurchaseOrder.status == status)
    if order_id:
        query = query.filter(MmPurchaseOrder.order_id == order_id)
    return [po_out(db, tenant_id, po) for po in query.order_by(MmPurchaseOrder.id.desc()).limit(300)]


def get_po(db: Session, tenant_id: int, ref: Any) -> MmPurchaseOrder:
    text = str(ref or "").strip()
    query = db.query(MmPurchaseOrder).filter(MmPurchaseOrder.tenant_id == tenant_id)
    po = query.filter(MmPurchaseOrder.id == int(text)).first() if text.isdigit() else query.filter(func.lower(MmPurchaseOrder.number) == text.lower()).first()
    if po is None:
        raise ValueError(f"No purchase order '{text}'")
    return po


def create_po(db: Session, tenant_id: int, lines: list[dict[str, Any]], vendor_ref: Any = None, location_ref: Any = None, reason: str = "manual",
              order_id: int | None = None, note: str = "", user_id: int | None = None, approve: bool | None = None) -> MmPurchaseOrder:
    """A purchase requisition. Approved at once when the tenant doesn't approve requisitions (Setup)."""
    if not lines:
        raise ValueError("A requisition needs at least one material")
    s = settings(db, tenant_id)
    loc = location(db, tenant_id, location_ref) if location_ref not in (None, "") else default_location(db, tenant_id)
    if loc is None:
        raise ValueError("Where is it delivered? Add a warehouse under Material Management -> Setup")
    items = []
    for line in lines:
        m = material(db, tenant_id, line.get("material") or line.get("material_id"))
        if (m.lifecycle or "active") != "active":
            successor = db.get(MmMaterial, m.successor_id) if m.successor_id else None
            raise ValueError(f"{m.code} is {(m.lifecycle or '').replace('_', ' ')} - it isn't bought any more"
                             + (f"; buy its successor {successor.code}" if successor else ""))
        items.append((m, _num(line.get("quantity"), f"The quantity of {m.code}"), line.get("unit_cost")))
    # the vendor named, else the material's own, else its preferred offer on a vendor price list
    offer = best_offer(db, tenant_id, items[0][0])
    v = (vendor(db, tenant_id, vendor_ref) if vendor_ref not in (None, "") else
         db.get(MmVendor, items[0][0].vendor_id) if items[0][0].vendor_id else db.get(MmVendor, offer.vendor_id) if offer else None)
    prices: dict[int, float] = {}
    for m, _, cost in items:
        o = db.query(MmVendorItem).filter(MmVendorItem.vendor_id == v.id, MmVendorItem.material_id == m.id).first() if v else None
        if cost in (None, "") and o is not None and o.unit_price:
            prices[m.id] = o.unit_price  # the vendor's price-list price
    lead = max([m.lead_time_days or 0 for m, _, _ in items] + [v.lead_time_days if v else 0])
    po = MmPurchaseOrder(tenant_id=tenant_id, number=_next(db, tenant_id, MmPurchaseOrder, "PO"), status="requested", vendor_id=v.id if v else None,
                         location_id=loc.id, reason=reason, order_id=order_id, note=str(note or "")[:400], created_by=user_id, created_at=utcnow(),
                         expected_date=utcnow().date() + dt.timedelta(days=lead or 7))
    db.add(po)
    db.flush()
    for m, qty, cost in items:
        db.add(MmPurchaseOrderLine(tenant_id=tenant_id, purchase_order_id=po.id, material_id=m.id, quantity=qty,
                                   unit_cost=_num(cost, "The unit cost", allow_zero=True) if cost not in (None, "") else prices.get(m.id, m.standard_cost)))
    if approve if approve is not None else not s.approve_requisitions:
        po.status, po.approved_by = "approved", user_id
    db.flush()
    return po


def decide_po(db: Session, tenant_id: int, po: MmPurchaseOrder, action: str, user_id: int | None = None, note: str = "") -> MmPurchaseOrder:
    """approve (a requisition) / order (send it to the vendor) / cancel."""
    if action == "approve":
        if po.status != "requested":
            raise ValueError(f"{po.number} is {po.status.replace('_', ' ')} - only a requested one is approved")
        po.status, po.approved_by = "approved", user_id
    elif action == "order":
        if po.status == "requested":
            po.approved_by = user_id
        elif po.status != "approved":
            raise ValueError(f"{po.number} is {po.status.replace('_', ' ')} - it can't be ordered")
        if po.vendor_id is None:
            raise ValueError(f"Choose the vendor for {po.number} before ordering")
        po.status, po.ordered_at = "ordered", utcnow()
        db.flush()
        # to the vendor: through the Integration Hub (acknowledged with its order number and date), or recorded to send by hand
        from app.crm_core import material_vendor

        material_vendor.transmit_po(db, tenant_id, po, user_id)
    elif action == "cancel":
        if po.status in ("received", "partially_received", "cancelled"):
            raise ValueError(f"{po.number} is {po.status.replace('_', ' ')} - it can't be cancelled")
        po.status = "cancelled"
    else:
        raise ValueError("approve, order or cancel?")
    if note:
        po.note = (f"{po.note} · " if po.note else "") + note[:200]
    db.flush()
    return po


def receive_po(db: Session, tenant_id: int, po: MmPurchaseOrder, lines: list[dict[str, Any]] | None = None, user_id: int | None = None) -> dict[str, Any]:
    """Goods in against a purchase order - all that is open, or the quantities given per line (with serials for
    serialised materials)."""
    if po.status not in ("approved", "ordered", "partially_received"):
        raise ValueError(f"{po.number} is {po.status.replace('_', ' ')} - nothing to receive")
    loc = db.get(MmLocation, po.location_id) if po.location_id else default_location(db, tenant_id)
    if loc is None:
        raise ValueError("Where is it received? Set the purchase order's location")
    given = {int(l["line_id"]): l for l in (lines or []) if l.get("line_id")}
    received, filled = [], []
    for line in db.query(MmPurchaseOrderLine).filter(MmPurchaseOrderLine.purchase_order_id == po.id).order_by(MmPurchaseOrderLine.id):
        open_qty = max(line.quantity - line.received_qty, 0.0)
        if open_qty <= EPS or (given and line.id not in given):
            continue
        spec = given.get(line.id, {})
        qty = _num(spec.get("quantity"), "The received quantity") if spec.get("quantity") not in (None, "") else open_qty
        if qty > open_qty + EPS:
            raise ValueError(f"Only {_q(open_qty)} are open on that line")
        out = receive(db, tenant_id, line.material_id, loc.id, qty, spec.get("serials"), line.unit_cost, reference=po.number,
                      user_id=user_id, purchase_order_id=po.id)
        line.received_qty += qty
        received.append(out["movement"])
        filled += out["filled"]
    if not received:
        raise ValueError("Nothing was received")
    rows = db.query(MmPurchaseOrderLine).filter(MmPurchaseOrderLine.purchase_order_id == po.id).all()
    po.status = "received" if all(l.received_qty + EPS >= l.quantity for l in rows) else "partially_received"
    if po.status == "received":
        po.received_at = utcnow()
    if po.ordered_at is None:
        po.ordered_at = utcnow()
    db.flush()
    return {"purchase_order": po_out(db, tenant_id, po), "received": received, "filled": filled}


def open_po_for(db: Session, tenant_id: int, m: MmMaterial, reason: str | None = None, order_id: int | None = None) -> MmPurchaseOrder | None:
    query = db.query(MmPurchaseOrder).join(MmPurchaseOrderLine, MmPurchaseOrderLine.purchase_order_id == MmPurchaseOrder.id).filter(
        MmPurchaseOrder.tenant_id == tenant_id, MmPurchaseOrderLine.material_id == m.id,
        MmPurchaseOrder.status.in_(("requested", "approved", "ordered", "partially_received")))
    if reason:
        query = query.filter(MmPurchaseOrder.reason == reason)
    if order_id:
        query = query.filter(MmPurchaseOrder.order_id == order_id)
    return query.order_by(MmPurchaseOrder.id).first()


def check_reorder(db: Session, tenant_id: int, m: MmMaterial, user_id: int | None = None) -> MmPurchaseOrder | None:
    """A material at or below its reorder point (available plus on order) gets a requisition - once. One no longer bought
    (phased out, end of life) doesn't: its successor is bought instead."""
    if not m.active or not m.reorder_point or not settings(db, tenant_id).raise_requisitions or (m.lifecycle or "active") != "active":
        return None
    t = totals_of(db, tenant_id, m.id)
    if t["available"] + t["on_order"] - t["short"] > m.reorder_point + EPS:
        return None
    if open_po_for(db, tenant_id, m, reason="reorder") is not None:
        return None
    qty = max(m.reorder_qty or 0, m.reorder_point - (t["available"] + t["on_order"] - t["short"]) + (m.reorder_qty or 0), 1.0)
    try:
        return create_po(db, tenant_id, [{"material_id": m.id, "quantity": qty}], reason="reorder", user_id=user_id,
                         note=f"{m.code} at its reorder point ({_q(t['available'])} available, reorder at {_q(m.reorder_point)})")
    except ValueError:
        return None  # no warehouse yet - the overview shows it below its reorder point


def replenish(db: Session, tenant_id: int, user_id: int | None = None) -> list[dict[str, Any]]:
    out = []
    for m in db.query(MmMaterial).filter(MmMaterial.tenant_id == tenant_id, MmMaterial.active.is_(True), MmMaterial.reorder_point > 0):
        po = check_reorder(db, tenant_id, m, user_id)
        if po is not None:
            out.append(po_out(db, tenant_id, po))
    return out


# ================================================================== product material lists


def product_material_out(db: Session, row: MmProductMaterial) -> dict[str, Any]:
    m = db.get(MmMaterial, row.material_id)
    return {"id": row.id, "product": row.product, "service_type": row.service_type, "installation": row.installation, "segment": row.segment,
            "material_id": row.material_id, "material": m.code if m else "?", "material_name": m.name if m else "", "unit": m.unit if m else "",
            "quantity": row.quantity, "note": row.note}


def list_product_materials(db: Session, tenant_id: int) -> list[dict[str, Any]]:
    rows = db.query(MmProductMaterial).filter(MmProductMaterial.tenant_id == tenant_id).order_by(
        MmProductMaterial.product, MmProductMaterial.service_type, MmProductMaterial.id)
    return [product_material_out(db, r) for r in rows]


SERVICE_TYPES = ("", "fixed", "fixed_voip", "fixed_wireless", "mobile")
INSTALLATIONS = ("any", "technician", "self")


def save_product_material(db: Session, tenant_id: int, data: dict[str, Any], row_id: int | None = None) -> MmProductMaterial:
    row = db.get(MmProductMaterial, row_id) if row_id else None
    if row_id and (row is None or row.tenant_id != tenant_id):
        raise ValueError("Line not found")
    m = material(db, tenant_id, data.get("material") or data.get("material_id")) if (data.get("material") or data.get("material_id") or row is None) else None
    product = str(data.get("product", row.product if row else "") or "").strip()[:200]
    service_type = str(data.get("service_type", row.service_type if row else "") or "").strip()
    if service_type not in SERVICE_TYPES:
        raise ValueError(f"Service type is one of {', '.join(s or 'any' for s in SERVICE_TYPES)}")
    if not product and not service_type:
        raise ValueError("Say which product it is for - or which service type (fixed, fixed wireless, mobile)")
    installation = str(data.get("installation", row.installation if row else "any") or "any")
    if installation not in INSTALLATIONS:
        raise ValueError(f"Installation is one of {', '.join(INSTALLATIONS)}")
    segment = str(data.get("segment", row.segment if row else "") or "").upper()
    if segment not in ("", "B2B", "B2C"):
        raise ValueError("Segment is B2B, B2C or both")
    if row is None:
        row = MmProductMaterial(tenant_id=tenant_id, material_id=m.id)
        db.add(row)
    if m is not None:
        row.material_id = m.id
    row.product, row.service_type, row.installation, row.segment = product, service_type, installation, segment
    if data.get("quantity") not in (None, "") or row.quantity is None:
        row.quantity = _num(data.get("quantity", 1), "The quantity")
    if "note" in data:
        row.note = str(data.get("note") or "")[:300]
    db.flush()
    return row


# ================================================================== where an order is served from


def default_location(db: Session, tenant_id: int) -> MmLocation | None:
    s = settings(db, tenant_id)
    loc = db.get(MmLocation, s.default_location_id) if s.default_location_id else None
    if loc is not None and loc.active:
        return loc
    query = db.query(MmLocation).filter(MmLocation.tenant_id == tenant_id, MmLocation.active.is_(True), MmLocation.kind.in_(("warehouse", "store")))
    return query.filter(MmLocation.is_default.is_(True)).first() or query.order_by(MmLocation.id).first()


def serving_locations(db: Session, tenant_id: int, address: str = "") -> list[MmLocation]:
    """The warehouses / stores that serve a site, nearest first: those whose region the address names, then the
    default one, then the others."""
    rows = db.query(MmLocation).filter(MmLocation.tenant_id == tenant_id, MmLocation.active.is_(True),
                                       MmLocation.kind.in_(("warehouse", "store"))).order_by(MmLocation.id).all()
    text = (address or "").lower()
    default = default_location(db, tenant_id)

    def rank(loc: MmLocation) -> tuple[int, int]:
        named = bool(loc.region) and any(part.strip() and part.strip().lower() in text for part in re.split(r"[,/;]", loc.region))
        return (0 if named else 1 if default is not None and loc.id == default.id else 2, loc.id)

    return sorted(rows, key=rank)


# ================================================================== overview


def overview(db: Session, tenant_id: int) -> dict[str, Any]:
    materials = db.query(MmMaterial).filter(MmMaterial.tenant_id == tenant_id).all()
    value = db.query(func.coalesce(func.sum(MmStock.on_hand * MmMaterial.standard_cost), 0)).join(
        MmMaterial, MmMaterial.id == MmStock.material_id).filter(MmStock.tenant_id == tenant_id).scalar() or 0
    below, out_of_stock = [], 0
    for m in materials:
        if not m.active:
            continue
        t = totals_of(db, tenant_id, m.id)
        if t["available"] <= EPS:
            out_of_stock += 1
        if m.reorder_point and t["available"] + t["on_order"] <= m.reorder_point:
            below.append({"id": m.id, "code": m.code, "name": m.name, "available": t["available"], "on_order": t["on_order"],
                          "reorder_point": m.reorder_point})
    short = db.query(MmReservation).filter(MmReservation.tenant_id == tenant_id, MmReservation.status == "short").order_by(MmReservation.id).all()
    shortages = []
    for r in short[:50]:
        m = db.get(MmMaterial, r.material_id)
        shortages.append({"order_id": r.order_id, "material": m.code if m else "?", "material_name": m.name if m else "",
                          "short": max(r.quantity - r.reserved_qty - r.issued_qty, 0.0), "since": r.created_at})
    today = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    moves_today = db.query(func.count(MmMovement.id)).filter(MmMovement.tenant_id == tenant_id, MmMovement.created_at >= today,
                                                             MmMovement.kind.notin_(("reserve", "release"))).scalar() or 0
    open_res = db.query(func.count(func.distinct(MmReservation.order_id))).filter(
        MmReservation.tenant_id == tenant_id, MmReservation.status.in_(("reserved", "short", "issued"))).scalar() or 0
    pos = db.query(MmPurchaseOrder).filter(MmPurchaseOrder.tenant_id == tenant_id,
                                           MmPurchaseOrder.status.in_(("requested", "approved", "ordered", "partially_received"))).all()
    errors = db.query(MmOrderEvent).filter(MmOrderEvent.tenant_id == tenant_id, MmOrderEvent.status == "error").order_by(MmOrderEvent.id.desc()).limit(10).all()
    return {
        "kpis": {"materials": len([m for m in materials if m.active]), "stock_value": round(float(value), 2), "out_of_stock": out_of_stock,
                 "below_reorder": len(below), "orders_waiting": len({r.order_id for r in short}), "orders_served": int(open_res),
                 "requisitions": len([p for p in pos if p.status in ("requested", "approved")]),
                 "purchase_orders": len([p for p in pos if p.status in ("ordered", "partially_received")]), "movements_today": int(moves_today),
                 "locations": db.query(func.count(MmLocation.id)).filter(MmLocation.tenant_id == tenant_id, MmLocation.active.is_(True)).scalar() or 0},
        "below_reorder": below[:30], "shortages": shortages,
        "to_approve": [po_out(db, tenant_id, p) for p in pos if p.status == "requested"][:20],
        "problems": [{"order_id": e.order_id, "event": e.event, "message": e.message, "at": e.created_at} for e in errors],
        "recent": movements(db, tenant_id, limit=12),
        "set_up": bool(materials) and default_location(db, tenant_id) is not None,
        "settings": settings_out(db, tenant_id),
    }


# ================================================================== a starting point (only when asked for)


STARTER_MATERIALS = [
    # code, name, category, unit, serialised, cost, reorder point, reorder qty, inventory type
    ("ONT-GPON", "GPON ONT (fibre terminal)", "cpe", "EA", True, 2400, 20, 50, "ont"),
    ("RTR-WIFI6", "Wi-Fi 6 home router", "cpe", "EA", True, 1800, 20, 50, ""),
    ("CPE-FWA-5G", "5G fixed-wireless router", "cpe", "EA", True, 6500, 10, 25, "fwa_cpe"),
    ("SIM-USIM", "USIM card (physical SIM)", "sim", "EA", True, 25, 200, 1000, "sim"),
    ("CBL-DROP-30", "Fibre drop cable, 30 m reel", "cable", "ROLL", False, 350, 30, 100, ""),
    ("PATCH-SCAPC", "SC/APC patch cord 1.5 m", "accessory", "EA", False, 60, 50, 200, ""),
    ("CONN-FAST", "Fibre fast connectors (pack of 10)", "consumable", "BOX", False, 450, 10, 40, ""),
    ("KIT-WALL", "Wall-mount kit for ONT/router", "accessory", "SET", False, 120, 30, 100, ""),
    ("SPL-1X8", "PLC splitter 1:8", "network", "EA", False, 900, 10, 30, ""),
]
STARTER_LISTS = [
    # service type, installation, material code, quantity
    ("fixed", "technician", "ONT-GPON", 1), ("fixed", "technician", "RTR-WIFI6", 1), ("fixed", "technician", "CBL-DROP-30", 1),
    ("fixed", "technician", "PATCH-SCAPC", 1), ("fixed", "technician", "KIT-WALL", 1),
    ("fixed", "self", "RTR-WIFI6", 1),
    ("fixed_voip", "technician", "ONT-GPON", 1), ("fixed_voip", "technician", "RTR-WIFI6", 1), ("fixed_voip", "technician", "CBL-DROP-30", 1),
    ("fixed_wireless", "any", "CPE-FWA-5G", 1), ("fixed_wireless", "any", "SIM-USIM", 1),
    ("mobile", "any", "SIM-USIM", 1),
]


def load_starter(db: Session, tenant_id: int, with_stock: bool = True, user_id: int | None = None) -> dict[str, Any]:
    """A starting catalog an administrator asks for (Setup -> Load a starting catalog): typical telecom materials, a central
    warehouse and a returns store, one vendor, material lists for fixed / fixed wireless / mobile, and - optionally - opening
    stock. Placeholder figures, every one editable; nothing already there is changed."""
    made = {"materials": 0, "locations": 0, "lists": 0, "vendors": 0, "stock": 0}
    v = db.query(MmVendor).filter(MmVendor.tenant_id == tenant_id).first()
    if v is None:
        v = save_vendor(db, tenant_id, {"name": "Default equipment supplier", "lead_time_days": 10})
        made["vendors"] += 1
    if not db.query(MmLocation.id).filter(MmLocation.tenant_id == tenant_id).first():
        save_location(db, tenant_id, {"code": "WH-CENTRAL", "name": "Central warehouse", "kind": "warehouse", "is_default": True})
        save_location(db, tenant_id, {"code": "RET-01", "name": "Returns store", "kind": "returns"})
        made["locations"] += 2
    for code, name, cat, unit, serial, cost, rp, rq, inv_type in STARTER_MATERIALS:
        if db.query(MmMaterial.id).filter(MmMaterial.tenant_id == tenant_id, MmMaterial.code == code).first():
            continue
        save_material(db, tenant_id, {"code": code, "name": name, "category": cat, "unit": unit, "serialised": serial, "standard_cost": cost,
                                      "reorder_point": rp, "reorder_qty": rq, "vendor_id": v.id, "inventory_type": inv_type})
        made["materials"] += 1
    if not db.query(MmProductMaterial.id).filter(MmProductMaterial.tenant_id == tenant_id).first():
        for service_type, installation, code, qty in STARTER_LISTS:
            save_product_material(db, tenant_id, {"service_type": service_type, "installation": installation, "material": code, "quantity": qty})
            made["lists"] += 1
    wh = default_location(db, tenant_id)
    if with_stock and wh is not None:
        for code, _name, _cat, _unit, serial, _cost, rp, rq, _t in STARTER_MATERIALS:
            m = material(db, tenant_id, code)
            if totals_of(db, tenant_id, m.id)["on_hand"] > 0:
                continue
            qty = int(rp + rq)
            serials = [f"{code.split('-')[0]}{m.id:02d}{n:05d}" for n in range(1, qty + 1)] if serial else None
            receive(db, tenant_id, m.id, wh.id, qty, serials, reference="Opening stock", user_id=user_id, fill=False)
            made["stock"] += 1
    db.flush()
    return made
