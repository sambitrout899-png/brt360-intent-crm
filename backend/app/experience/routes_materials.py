"""Material Management (crm_core/material_service.py, material_orders.py) - a module of its own (licence
"material_management", page "materials"), served by the materials container when it is split out
(app/services/materials.py). Stock movements an order or a person makes run as intents (INT-182..186) so permissions,
flows and the audit trail apply; master data and setup are changed here.

  GET  /api/materials/overview                       KPIs, shortages, below reorder point, requisitions to approve, problems
  GET  /api/materials/meta                           categories, units, location kinds, movement kinds, service types
  GET/POST/PATCH /api/materials/items[/{id}]         materials (GET one: with its stock, movements and serials)
  GET/POST/PATCH /api/materials/locations[/{id}]     warehouses, stores, vans, returns
  GET/POST/PATCH /api/materials/vendors[/{id}]
  GET  /api/materials/stock | movements | serials
  POST /api/materials/stock/receive                  goods in (INT-185)
  POST /api/materials/stock/transfer | adjust | scrap | release-blocked
  GET/POST/PATCH/DELETE /api/materials/product-materials[/{id}]   what each product / service type needs
  GET/POST /api/materials/purchase-orders            requisitions and purchase orders (POST raises one: INT-186)
  POST /api/materials/purchase-orders/{id}/decide    approve / order / cancel
  POST /api/materials/purchase-orders/{id}/receive   goods in against it (INT-185)
  POST /api/materials/replenish                      requisitions for everything at its reorder point (INT-186)
  GET  /api/materials/orders                         the orders Material Management serves
  GET  /api/materials/orders/{order_id}              an order's Materials panel (also from Orders and Field Service)
  POST /api/materials/orders/{order_id}/{action}     reserve (INT-182) / issue (INT-183) / release (INT-184)
  GET/PUT /api/materials/settings                    how it takes part in the order journeys
  POST /api/materials/setup/starter                  a starting catalog (placeholder figures), when asked for
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.access import require_page
from app.auth import require_roles
from app.crm_core import material_orders, material_service as mm
from app.crm_core.access_service import Access
from app.db import get_db
from app.licensing import license_guard
from app.models.auth import UserRole
from app.models.materials import CATEGORIES, LOCATION_KINDS, MOVEMENT_KINDS, UNITS, MmProductMaterial

router = APIRouter(prefix="/api/materials", tags=["materials"], dependencies=[Depends(license_guard("material_management"))])
_PAGE = require_page("materials")
_ORDER_PAGE = require_page("materials", "orders", "field")
_ADMIN = [Depends(require_roles(UserRole.admin))]


def _bad(exc: ValueError) -> HTTPException:
    return HTTPException(400, str(exc))


def _intent(db: Session, access: Access, code: str, entities: dict[str, Any], text: str) -> dict[str, Any]:
    from app.capabilities import service

    try:
        return service("intents.run")(db, access.user, access, code, {k: v for k, v in entities.items() if v not in (None, "", {}, [])}, text)
    except ValueError as exc:
        db.rollback()
        raise _bad(exc)


def _do(db: Session, fn, *args, **kwargs):
    try:
        out = fn(*args, **kwargs)
        db.commit()
        return out
    except ValueError as exc:
        db.rollback()
        raise _bad(exc)


# ---------------------------------------------------------------- overview & meta


@router.get("/overview")
def overview(db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    out = mm.overview(db, access.tenant_id)
    db.commit()  # the settings row, made on first visit
    return out


@router.get("/meta")
def meta(access: Access = Depends(_PAGE)) -> dict[str, Any]:
    return {"categories": list(CATEGORIES), "units": list(UNITS), "location_kinds": list(LOCATION_KINDS),
            "movement_kinds": [{"key": k, "label": v} for k, v in MOVEMENT_KINDS.items()],
            "service_types": [{"key": k, "label": k.replace("_", " ") or "any"} for k in mm.SERVICE_TYPES],
            "installations": list(mm.INSTALLATIONS)}


# ---------------------------------------------------------------- materials


class MaterialIn(BaseModel):
    code: str | None = Field(default=None, max_length=40)
    name: str | None = Field(default=None, max_length=200)
    description: str | None = None
    category: str | None = None
    unit: str | None = None
    serialised: bool | None = None
    standard_cost: float | None = None
    reorder_point: float | None = None
    reorder_qty: float | None = None
    lead_time_days: int | None = None
    vendor_id: int | None = None
    inventory_type: str | None = Field(default=None, max_length=60)
    active: bool | None = None
    lifecycle: str | None = Field(default=None, pattern="^(draft|active)$")  # a new material; later steps: POST /items/{id}/lifecycle
    manufacturer: str | None = Field(default=None, max_length=120)
    mfr_part_no: str | None = Field(default=None, max_length=80)
    hsn_code: str | None = Field(default=None, max_length=20)
    warranty_months: int | None = Field(default=None, ge=0, le=240)


@router.get("/items")
def items(q: str = "", category: str = "", active_only: bool = False, db: Session = Depends(get_db),
          access: Access = Depends(_PAGE)) -> list[dict[str, Any]]:
    return mm.list_materials(db, access.tenant_id, q, category, active_only)


@router.get("/items/{material_id}")
def item(material_id: int, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    try:
        m = mm.material(db, access.tenant_id, material_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    from app.crm_core import material_lifecycle, material_vendor

    return {**mm.material_out(db, access.tenant_id, m), "stock": mm.stock_rows(db, access.tenant_id, material_id=m.id),
            "movements": mm.movements(db, access.tenant_id, material_id=m.id, limit=100),
            "serials": material_lifecycle.units(db, access.tenant_id, material_id=m.id, limit=200) if m.serialised else [],
            "lists": [r for r in mm.list_product_materials(db, access.tenant_id) if r["material_id"] == m.id],
            "offers": material_vendor.items(db, access.tenant_id, material_id=m.id),
            "next_states": list(material_lifecycle.NEXT.get(m.lifecycle or "active", ()))}


@router.post("/items", status_code=201)
def create_item(payload: MaterialIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    m = _do(db, mm.save_material, db, access.tenant_id, payload.model_dump(exclude_unset=True))
    return mm.material_out(db, access.tenant_id, m)


@router.patch("/items/{material_id}")
def update_item(material_id: int, payload: MaterialIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    m = _do(db, mm.save_material, db, access.tenant_id, payload.model_dump(exclude_unset=True), material_id)
    return mm.material_out(db, access.tenant_id, m)


# ---------------------------------------------------------------- locations & vendors


class LocationIn(BaseModel):
    code: str | None = Field(default=None, max_length=40)
    name: str | None = Field(default=None, max_length=150)
    kind: str | None = None
    region: str | None = Field(default=None, max_length=100)
    address: str | None = Field(default=None, max_length=400)
    technician_id: int | None = None
    is_default: bool | None = None
    active: bool | None = None


@router.get("/locations")
def locations(db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> list[dict[str, Any]]:
    return mm.list_locations(db, access.tenant_id)


@router.post("/locations", status_code=201)
def create_location(payload: LocationIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    loc = _do(db, mm.save_location, db, access.tenant_id, payload.model_dump(exclude_unset=True))
    return mm.location_out(db, access.tenant_id, loc)


@router.patch("/locations/{location_id}")
def update_location(location_id: int, payload: LocationIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    loc = _do(db, mm.save_location, db, access.tenant_id, payload.model_dump(exclude_unset=True), location_id)
    return mm.location_out(db, access.tenant_id, loc)


class VendorIn(BaseModel):
    name: str | None = Field(default=None, max_length=150)
    email: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=40)
    lead_time_days: int | None = None
    active: bool | None = None
    code: str | None = Field(default=None, max_length=40)
    gstin: str | None = Field(default=None, max_length=20)
    contact_name: str | None = Field(default=None, max_length=120)
    address: str | None = Field(default=None, max_length=400)
    integration: str | None = Field(default=None, pattern="^(manual|email|api)$")
    hub_prefix: str | None = Field(default=None, max_length=30)
    payment_terms_days: int | None = Field(default=None, ge=0, le=365)
    currency: str | None = Field(default=None, max_length=3)
    notes: str | None = Field(default=None, max_length=4000)


@router.get("/vendors")
def vendors(db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> list[dict[str, Any]]:
    from app.models.materials import MmVendor

    return [mm.vendor_out(v) for v in db.query(MmVendor).filter(MmVendor.tenant_id == access.tenant_id).order_by(MmVendor.name)]


@router.post("/vendors", status_code=201)
def create_vendor(payload: VendorIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    return mm.vendor_out(_do(db, mm.save_vendor, db, access.tenant_id, payload.model_dump(exclude_unset=True)))


@router.patch("/vendors/{vendor_id}")
def update_vendor(vendor_id: int, payload: VendorIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    return mm.vendor_out(_do(db, mm.save_vendor, db, access.tenant_id, payload.model_dump(exclude_unset=True), vendor_id))


# ---------------------------------------------------------------- stock


@router.get("/stock")
def stock(material_id: int | None = None, location_id: int | None = None, db: Session = Depends(get_db),
          access: Access = Depends(_PAGE)) -> list[dict[str, Any]]:
    return mm.stock_rows(db, access.tenant_id, material_id, location_id)


@router.get("/movements")
def movements(material_id: int | None = None, location_id: int | None = None, order_id: int | None = None, kind: str = "",
              limit: int = Query(200, ge=1, le=1000), db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> list[dict[str, Any]]:
    return mm.movements(db, access.tenant_id, material_id, location_id, order_id, kind, limit)


@router.get("/serials")
def serials(material_id: int | None = None, order_id: int | None = None, q: str = "", limit: int = Query(200, ge=1, le=1000),
            db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> list[dict[str, Any]]:
    return mm.serials_of(db, access.tenant_id, material_id, order_id, q, limit)


class ReceiveIn(BaseModel):
    material: str = Field(min_length=1, max_length=200)
    location: str | None = Field(default=None, max_length=150)
    quantity: float = Field(gt=0)
    serials: str | None = Field(default=None, max_length=20000)
    unit_cost: float | None = Field(default=None, ge=0)
    reference: str | None = Field(default=None, max_length=150)


@router.post("/stock/receive")
def stock_receive(payload: ReceiveIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    return _intent(db, access, "INT-185", payload.model_dump(), f"Goods receipt: {payload.quantity:g} {payload.material}")


class MoveIn(BaseModel):
    material: str = Field(min_length=1, max_length=200)
    location: str | None = Field(default=None, max_length=150)
    to_location: str | None = Field(default=None, max_length=150)
    quantity: float = Field(ge=0)
    serials: str | None = Field(default=None, max_length=20000)
    reason: str | None = Field(default=None, max_length=300)
    from_blocked: bool = True


@router.post("/stock/{action}")
def stock_move(action: str, payload: MoveIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    uid, t = access.user.id, access.tenant_id
    if action == "transfer":
        return _do(db, mm.transfer, db, t, payload.material, payload.location, payload.to_location, payload.quantity, payload.serials,
                   payload.reason or "", uid)
    if action == "adjust":
        return _do(db, mm.adjust, db, t, payload.material, payload.location, payload.quantity, payload.reason or "", uid)
    if action == "scrap":
        return _do(db, mm.scrap, db, t, payload.material, payload.location, payload.quantity, payload.from_blocked, payload.reason or "", uid)
    if action == "release-blocked":
        return _do(db, mm.release_blocked, db, t, payload.material, payload.location, payload.quantity, uid)
    raise HTTPException(404, "transfer, adjust, scrap or release-blocked")


# ---------------------------------------------------------------- product material lists


class ListLineIn(BaseModel):
    product: str | None = Field(default=None, max_length=200)
    service_type: str | None = None
    installation: str | None = None
    segment: str | None = None
    material: str | None = Field(default=None, max_length=200)
    quantity: float | None = Field(default=None, gt=0)
    note: str | None = Field(default=None, max_length=300)


@router.get("/product-materials")
def product_materials(db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    from app.models.catalog import ProductOffering

    products = sorted({n for (n,) in db.query(ProductOffering.name).filter(ProductOffering.tenant_id == access.tenant_id)})
    return {"lines": mm.list_product_materials(db, access.tenant_id), "products": products}


@router.post("/product-materials", status_code=201)
def add_list_line(payload: ListLineIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    row = _do(db, mm.save_product_material, db, access.tenant_id, payload.model_dump(exclude_unset=True))
    return mm.product_material_out(db, row)


@router.patch("/product-materials/{row_id}")
def update_list_line(row_id: int, payload: ListLineIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    row = _do(db, mm.save_product_material, db, access.tenant_id, payload.model_dump(exclude_unset=True), row_id)
    return mm.product_material_out(db, row)


@router.delete("/product-materials/{row_id}", status_code=204)
def delete_list_line(row_id: int, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> None:
    row = db.get(MmProductMaterial, row_id)
    if row is None or row.tenant_id != access.tenant_id:
        raise HTTPException(404, "Line not found")
    db.delete(row)
    db.commit()


# ---------------------------------------------------------------- purchasing


class PoIn(BaseModel):
    material: str | None = Field(default=None, max_length=200)
    quantity: float | None = Field(default=None, gt=0)
    location: str | None = Field(default=None, max_length=150)
    vendor: str | None = Field(default=None, max_length=150)
    note: str | None = Field(default=None, max_length=400)


@router.get("/purchase-orders")
def purchase_orders(status: str = "", order_id: int | None = None, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> list[dict[str, Any]]:
    return mm.list_pos(db, access.tenant_id, status, order_id)


@router.get("/purchase-orders/{po_id}")
def purchase_order(po_id: int, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    try:
        return mm.po_out(db, access.tenant_id, mm.get_po(db, access.tenant_id, po_id))
    except ValueError as exc:
        raise HTTPException(404, str(exc))


@router.post("/purchase-orders")
def raise_requisition(payload: PoIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    if not payload.material:
        raise HTTPException(400, "Which material?")
    return _intent(db, access, "INT-186", payload.model_dump(), f"Raise a purchase requisition for {payload.quantity or 1:g} {payload.material}")


class DecideIn(BaseModel):
    action: str = Field(pattern="^(approve|order|cancel)$")
    note: str | None = Field(default=None, max_length=200)
    vendor: str | None = Field(default=None, max_length=150)


@router.post("/purchase-orders/{po_id}/decide")
def decide(po_id: int, payload: DecideIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    if payload.action == "approve" and access.user.role != UserRole.admin and "admin" not in access.pages:
        # a requisition is approved by a manager (an administrator) - the one who buys is not the one who approves
        raise HTTPException(403, "Only a manager (administrator) approves a requisition")

    def run():
        po = mm.get_po(db, access.tenant_id, po_id)
        if payload.vendor:
            po.vendor_id = mm.vendor(db, access.tenant_id, payload.vendor).id
        return mm.po_out(db, access.tenant_id, mm.decide_po(db, access.tenant_id, po, payload.action, access.user.id, payload.note or ""))

    return _do(db, run)


class ReceiveLine(BaseModel):
    line_id: int
    quantity: float | None = Field(default=None, gt=0)
    serials: str | None = Field(default=None, max_length=20000)


class PoReceiveIn(BaseModel):
    lines: list[ReceiveLine] = Field(default=[], max_length=200)


@router.post("/purchase-orders/{po_id}/receive")
def receive_po(po_id: int, payload: PoReceiveIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    try:
        po = mm.get_po(db, access.tenant_id, po_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    return _intent(db, access, "INT-185", {"purchase_order": po.number, "lines": [l.model_dump() for l in payload.lines]}, f"Receive {po.number}")


@router.post("/replenish")
def replenish(db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    return _intent(db, access, "INT-186", {}, "Replenish the stock")


# ---------------------------------------------------------------- the orders


@router.get("/orders")
def orders(status: str = "", limit: int = Query(200, ge=1, le=500), db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> list[dict[str, Any]]:
    return material_orders.orders_overview(db, access.tenant_id, status, limit)


@router.get("/orders/{order_id}")
def order_materials(order_id: int, db: Session = Depends(get_db), access: Access = Depends(_ORDER_PAGE)) -> dict[str, Any]:
    from app.crm_core import access_service

    if not access_service.can_see(db, access, "order", order_id):
        raise HTTPException(404, f"Order {order_id} not found")
    try:
        out = material_orders.order_view(db, access.tenant_id, order_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    db.commit()
    return out


class OrderActionIn(BaseModel):
    to: str | None = Field(default=None, pattern="^(engineer|customer)$")
    work_order_id: int | None = None
    reason: str | None = Field(default=None, max_length=300)


@router.post("/orders/{order_id}/{action}")
def order_action(order_id: int, action: str, payload: OrderActionIn, db: Session = Depends(get_db),
                 access: Access = Depends(_ORDER_PAGE)) -> dict[str, Any]:
    codes = {"reserve": ("INT-182", "Reserve the materials for order"), "issue": ("INT-183", "Issue the materials for order"),
             "release": ("INT-184", "Release the materials of order")}
    if action not in codes:
        raise HTTPException(404, "reserve, issue or release")
    code, words = codes[action]
    _intent(db, access, code, {"order_id": order_id, **payload.model_dump()}, f"{words} {order_id}")
    return material_orders.order_view(db, access.tenant_id, order_id)


# ---------------------------------------------------------------- settings & setup


class SettingsIn(BaseModel):
    auto_orders: bool | None = None
    issue_on_dispatch: bool | None = None
    raise_requisitions: bool | None = None
    approve_requisitions: bool | None = None
    default_location_id: int | None = None


@router.get("/settings")
def get_settings(db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    out = mm.settings_out(db, access.tenant_id)
    db.commit()
    return out


@router.put("/settings", dependencies=_ADMIN)
def put_settings(payload: SettingsIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    return _do(db, mm.save_settings, db, access.tenant_id, payload.model_dump(exclude_unset=True))


class StarterIn(BaseModel):
    with_stock: bool = True


@router.post("/setup/starter", dependencies=_ADMIN)
def starter(payload: StarterIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    return _do(db, mm.load_starter, db, access.tenant_id, payload.with_stock, access.user.id)


# ================================================================ lifecycle (crm_core/material_lifecycle.py)


class LifecycleIn(BaseModel):
    state: str = Field(pattern="^(draft|active|phase_out|end_of_life|obsolete)$")
    successor: str | None = Field(default=None, max_length=200)
    end_of_sale: str | None = Field(default=None, max_length=10)
    end_of_support: str | None = Field(default=None, max_length=10)
    note: str | None = Field(default=None, max_length=300)


@router.get("/lifecycle")
def lifecycle_overview(db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    from app.crm_core import material_lifecycle

    return material_lifecycle.overview(db, access.tenant_id)


@router.post("/items/{material_id}/lifecycle")
def set_lifecycle(material_id: int, payload: LifecycleIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    from app.crm_core import material_lifecycle

    return _do(db, material_lifecycle.set_lifecycle, db, access.tenant_id, material_id, payload.state, payload.successor, payload.end_of_sale,
               payload.end_of_support, payload.note or "", access.user.id)


@router.get("/units")
def units(q: str = "", status: str = "", warranty: str = "", material_id: int | None = None, limit: int = Query(300, ge=1, le=1000),
          db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> list[dict[str, Any]]:
    from app.crm_core import material_lifecycle

    return material_lifecycle.units(db, access.tenant_id, q, status, warranty, material_id, limit)


@router.get("/units/{serial}")
def unit(serial: str, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    from app.crm_core import material_lifecycle

    try:
        return material_lifecycle.unit_history(db, access.tenant_id, serial)
    except ValueError as exc:
        raise HTTPException(404, str(exc))


class UnitActionIn(BaseModel):
    note: str | None = Field(default=None, max_length=300)
    certificate: str | None = Field(default=None, max_length=150)


@router.post("/units/{serial}/{action}")
def unit_action(serial: str, action: str, payload: UnitActionIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    from app.crm_core import material_lifecycle as ml

    uid, t = access.user.id, access.tenant_id
    if action == "refurbish":
        return _do(db, ml.refurbish, db, t, serial, payload.note or "", uid)
    if action == "faulty":
        return _do(db, ml.mark_faulty, db, t, serial, payload.note or "", uid)
    if action == "dispose":
        return _do(db, ml.dispose, db, t, serial, payload.certificate or "", payload.note or "", uid)
    raise HTTPException(404, "refurbish, faulty or dispose")


# ================================================================ vendors as trading partners (crm_core/material_vendor.py)


@router.get("/vendors/{vendor_id}")
def vendor_detail(vendor_id: int, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    from app.crm_core import material_vendor as mv

    try:
        v = mm.vendor(db, access.tenant_id, vendor_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    card = next((s for s in mv.scorecard(db, access.tenant_id) if s["vendor_id"] == v.id), None)
    return {**mm.vendor_out(v), "items": mv.items(db, access.tenant_id, vendor_id=v.id), "documents": mv.docs(db, access.tenant_id, vendor_id=v.id, limit=50),
            "purchase_orders": [p for p in mm.list_pos(db, access.tenant_id) if p["vendor_id"] == v.id][:30],
            "rmas": [r for r in mv.rmas(db, access.tenant_id) if r["vendor_id"] == v.id][:30], "scorecard": card}


@router.get("/vendor-scorecard")
def vendor_scorecard(db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> list[dict[str, Any]]:
    from app.crm_core import material_vendor

    return material_vendor.scorecard(db, access.tenant_id)


class VendorItemIn(BaseModel):
    vendor: str | None = Field(default=None, max_length=150)
    material: str | None = Field(default=None, max_length=200)
    vendor_part_no: str | None = Field(default=None, max_length=80)
    unit_price: float | None = Field(default=None, ge=0)
    moq: float | None = Field(default=None, ge=0)
    lead_time_days: int | None = Field(default=None, ge=0, le=365)
    preferred: bool | None = None
    valid_to: str | None = Field(default=None, max_length=10)


@router.get("/vendor-items")
def vendor_items(vendor_id: int | None = None, material_id: int | None = None, db: Session = Depends(get_db),
                 access: Access = Depends(_PAGE)) -> list[dict[str, Any]]:
    from app.crm_core import material_vendor

    return material_vendor.items(db, access.tenant_id, vendor_id, material_id)


@router.post("/vendor-items", status_code=201)
def add_vendor_item(payload: VendorItemIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    from app.crm_core import material_vendor

    o = _do(db, material_vendor.save_item, db, access.tenant_id, payload.model_dump(exclude_unset=True))
    return material_vendor.item_out(db, o)


@router.patch("/vendor-items/{item_id}")
def update_vendor_item(item_id: int, payload: VendorItemIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    from app.crm_core import material_vendor

    o = _do(db, material_vendor.save_item, db, access.tenant_id, payload.model_dump(exclude_unset=True), item_id)
    return material_vendor.item_out(db, o)


@router.delete("/vendor-items/{item_id}", status_code=204)
def delete_vendor_item(item_id: int, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> None:
    from app.models.materials import MmVendorItem

    row = db.get(MmVendorItem, item_id)
    if row is None or row.tenant_id != access.tenant_id:
        raise HTTPException(404, "Price-list line not found")
    db.delete(row)
    db.commit()


# ---------------------------------------------------------------- documents with the vendor


class AckIn(BaseModel):
    vendor_ref: str = Field(min_length=1, max_length=60)
    promised_date: str | None = Field(default=None, max_length=10)
    note: str | None = Field(default=None, max_length=300)


@router.post("/purchase-orders/{po_id}/{action}")
def po_vendor_action(po_id: int, action: str, payload: AckIn | None = None, db: Session = Depends(get_db),
                     access: Access = Depends(_PAGE)) -> dict[str, Any]:
    """send (again, to the vendor) / acknowledge (the vendor's order number and date, recorded by hand) / sync (ask the vendor's
    system for shipments and invoices)."""
    from app.crm_core import material_vendor as mv

    if action not in ("send", "acknowledge", "sync"):
        raise HTTPException(404, "send, acknowledge or sync")

    def run():
        po = mm.get_po(db, access.tenant_id, po_id)
        if action == "send":
            if po.status not in ("ordered", "partially_received"):
                raise ValueError(f"{po.number} is {po.status.replace('_', ' ')} - order it first")
            mv.transmit_po(db, access.tenant_id, po, access.user.id)
            return mm.po_out(db, access.tenant_id, po)
        if action == "acknowledge":
            if payload is None:
                raise ValueError("Give the vendor's order number")
            mv.record(db, access.tenant_id, "ack", po=po, number=payload.vendor_ref, promised=payload.promised_date, note=payload.note or "")
            return mm.po_out(db, access.tenant_id, po)
        return mv.sync_po(db, access.tenant_id, po)

    return _do(db, run)


class VendorDocIn(BaseModel):
    kind: str = Field(pattern="^(ack|asn|invoice|rma_ack|credit_note)$")
    purchase_order: str | None = Field(default=None, max_length=40)
    vendor: str | None = Field(default=None, max_length=150)
    number: str = Field(min_length=1, max_length=60)
    amount: float | None = Field(default=None, ge=0)
    promised_date: str | None = Field(default=None, max_length=10)
    lines: list[dict[str, Any]] = Field(default=[], max_length=500)
    note: str | None = Field(default=None, max_length=400)


@router.get("/vendor-docs")
def vendor_docs(vendor_id: int | None = None, po_id: int | None = None, kind: str = "", status: str = "", limit: int = Query(200, ge=1, le=1000),
                db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> list[dict[str, Any]]:
    from app.crm_core import material_vendor

    return material_vendor.docs(db, access.tenant_id, vendor_id, po_id, kind, status, limit)


@router.post("/vendor-docs", status_code=201)
def add_vendor_doc(payload: VendorDocIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    """A document the vendor sent by e-mail or its portal (or an integration flow) - an acknowledgement, a shipment notice
    with its serial numbers, an invoice, a credit note. Kept once per number."""
    from app.crm_core import material_vendor as mv

    def run():
        po = mm.get_po(db, access.tenant_id, payload.purchase_order) if payload.purchase_order else None
        v = mm.vendor(db, access.tenant_id, payload.vendor) if payload.vendor else None
        out = mv.record(db, access.tenant_id, payload.kind, po=po, vendor=v, number=payload.number, lines=payload.lines, amount=payload.amount or 0,
                        note=payload.note or "", promised=payload.promised_date)
        if out is None:
            raise ValueError(f"{payload.kind.replace('_', ' ')} {payload.number} is recorded already")
        return out

    return _do(db, run)


@router.post("/vendor-docs/{doc_id}/{action}")
def vendor_doc_action(doc_id: int, action: str, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    """receive (goods in from a shipment notice) / match (an invoice, three-way) / post (a matched invoice to the ERP)."""
    from app.crm_core import material_vendor as mv
    from app.models.materials import MmVendorDoc

    def doc() -> MmVendorDoc:
        d = db.get(MmVendorDoc, doc_id)
        if d is None or d.tenant_id != access.tenant_id:
            raise ValueError("Document not found")
        return d

    if action == "receive":
        return _do(db, mv.receive_asn, db, access.tenant_id, doc_id, access.user.id)
    if action == "match":
        return _do(db, lambda: mv.match_invoice(db, access.tenant_id, doc()))
    if action == "post":
        return _do(db, lambda: mv.post_invoice(db, access.tenant_id, doc()))
    raise HTTPException(404, "receive, match or post")


# ---------------------------------------------------------------- returns to the vendor (RMA)


class RmaIn(BaseModel):
    material: str = Field(min_length=1, max_length=200)
    location: str = Field(min_length=1, max_length=150)
    serials: str | None = Field(default=None, max_length=20000)
    quantity: float | None = Field(default=None, gt=0)
    reason: str = Field(default="faulty", pattern="^(dead_on_arrival|faulty|warranty|wrong_item|damaged)$")
    vendor: str | None = Field(default=None, max_length=150)
    note: str | None = Field(default=None, max_length=400)


class RmaActionIn(BaseModel):
    vendor_rma: str | None = Field(default=None, max_length=60)
    serials: str | None = Field(default=None, max_length=20000)
    amount: float | None = Field(default=None, ge=0)
    number: str | None = Field(default=None, max_length=60)
    awb: str | None = Field(default=None, max_length=60)
    reason: str | None = Field(default=None, max_length=200)


@router.get("/rmas")
def list_rmas(status: str = "", db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> list[dict[str, Any]]:
    from app.crm_core import material_vendor

    return material_vendor.rmas(db, access.tenant_id, status)


@router.post("/rmas", status_code=201)
def create_rma(payload: RmaIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    from app.crm_core import material_vendor

    return _do(db, material_vendor.create_rma, db, access.tenant_id, payload.material, payload.location, payload.serials, payload.quantity,
               payload.reason, payload.vendor, payload.note or "", access.user.id)


@router.post("/rmas/{rma_id}/{action}")
def rma_action(rma_id: int, action: str, payload: RmaActionIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    from app.crm_core import material_vendor

    return _do(db, material_vendor.rma_action, db, access.tenant_id, rma_id, action, payload.model_dump(exclude_unset=True), access.user.id)


# ---------------------------------------------------------------- integration set-up


@router.get("/integration")
def integration(db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    from app.crm_core import material_vendor

    return material_vendor.integration_status(db, access.tenant_id)


@router.post("/setup/connect-vendor-simulator", dependencies=_ADMIN)
def connect_vendor_simulator(db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    from app.crm_core import material_vendor

    return _do(db, material_vendor.connect_simulated, db, access.tenant_id)
