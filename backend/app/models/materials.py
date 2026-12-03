"""Material Management - the stock BRT 360's order journeys use up: what is kept (materials), where (warehouses,
stores, engineers' vans, returns), how much (stock), which units (serial numbers), every movement in and out, what is
set aside for an order (reservations), what each product needs (product material lists), who supplies it (vendors)
and what is bought (purchase requisitions / orders). A separately licensed module ("material_management"), like the
LMS - crm_core/material_service.py does the work, crm_core/material_orders.py ties it to the order journeys.

  materials        code, name, category, unit, serialised, cost, reorder point / quantity, lead time, vendor, and the
                   network-inventory type its units answer to (an ONT, an FWA router, a SIM)
  locations        warehouse / store / van (an engineer's) / returns - with the region they serve
  stock            on hand, reserved for orders, blocked (returned / damaged) - per material and location; only
                   movements change it, and good stock never goes below zero
  serials          one row per unit of a serialised material, with where it is and the order it went to
  movements        the ledger: receipt, issue, transfer, adjust, return, scrap, consume, reserve, release
  reservations     what an order needs of a material: reserved, short (waiting for stock), issued, consumed, released
  product materials what a product needs - by product, or by service type (fixed / fixed wireless / mobile) and how it
                   is installed (technician / self)
  purchase orders  a requisition (raised by hand, by a shortage on an order or by the reorder point) -> approved ->
                   ordered -> received (in parts); receiving fills the orders waiting for that material
  order events     what Material Management did for each order, step by step - the order's Materials panel
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.timeutils import utcnow

CATEGORIES = ("cpe", "sim", "cable", "accessory", "consumable", "network", "other")
UNITS = ("EA", "M", "BOX", "SET", "KG", "ROLL")
LOCATION_KINDS = ("warehouse", "store", "van", "returns")
MOVEMENT_KINDS = {
    "receipt": "Goods receipt",
    "issue": "Goods issue",
    "transfer": "Stock transfer",
    "adjust": "Count adjustment",
    "return": "Return to stock",
    "block": "Moved to blocked",
    "scrap": "Scrapped",
    "consume": "Installed at the customer",
    "reserve": "Reserved for an order",
    "release": "Reservation released",
    "rma": "Returned to the vendor (RMA)",
}
RESERVATION_STATUSES = ("reserved", "short", "issued", "consumed", "released")
SERIAL_STATUSES = ("in_stock", "reserved", "issued", "installed", "returned", "blocked", "rma", "scrapped")
PO_STATUSES = ("requested", "approved", "ordered", "partially_received", "received", "cancelled")
# a material's life in the catalog: new ones are drafted, bought and used while active; phased out = no new buying, the stock
# is used up first, then its successor; end of life / obsolete = its successor is used instead (and nothing is bought)
LIFECYCLE = ("draft", "active", "phase_out", "end_of_life", "obsolete")
CONDITIONS = ("new", "refurbished", "faulty")
VENDOR_INTEGRATIONS = ("manual", "email", "api")
DOC_KINDS = ("po", "ack", "asn", "invoice", "rma", "rma_ack", "credit_note")
RMA_REASONS = ("dead_on_arrival", "faulty", "warranty", "wrong_item", "damaged")
RMA_STATUSES = ("requested", "authorised", "shipped", "replaced", "credited", "rejected", "cancelled")


class MmMaterial(Base):
    __tablename__ = "mm_materials"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_mm_materials_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(20), default="other")
    unit: Mapped[str] = mapped_column(String(10), default="EA")
    serialised: Mapped[bool] = mapped_column(Boolean, default=False)
    standard_cost: Mapped[float] = mapped_column(Float, default=0.0)
    reorder_point: Mapped[float] = mapped_column(Float, default=0.0)  # available at or below this -> a requisition
    reorder_qty: Mapped[float] = mapped_column(Float, default=0.0)
    lead_time_days: Mapped[int] = mapped_column(Integer, default=7)
    vendor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # the network-inventory item type its units are (ont, fwa_cpe, sim ...) - "" when it isn't tracked there
    inventory_type: Mapped[str] = mapped_column(String(60), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    # its life in the catalog (LIFECYCLE) and what replaces it
    lifecycle: Mapped[str] = mapped_column(String(20), default="active")
    successor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    manufacturer: Mapped[str] = mapped_column(String(120), default="")
    mfr_part_no: Mapped[str] = mapped_column(String(80), default="")
    hsn_code: Mapped[str] = mapped_column(String(20), default="")
    warranty_months: Mapped[int] = mapped_column(Integer, default=12)
    end_of_sale: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    end_of_support: Mapped[dt.date | None] = mapped_column(Date, nullable=True)


class MmLocation(Base):
    __tablename__ = "mm_locations"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_mm_locations_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(150))
    kind: Mapped[str] = mapped_column(String(20), default="warehouse")
    region: Mapped[str] = mapped_column(String(100), default="")  # the area it serves ("Bengaluru", "North") - matched to an order's site
    address: Mapped[str] = mapped_column(String(400), default="")
    technician_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # a van: whose
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class MmStock(Base):
    __tablename__ = "mm_stock"
    __table_args__ = (UniqueConstraint("material_id", "location_id", name="uq_mm_stock"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("mm_materials.id"), index=True)
    location_id: Mapped[int] = mapped_column(ForeignKey("mm_locations.id"), index=True)
    on_hand: Mapped[float] = mapped_column(Float, default=0.0)  # good stock, reserved included
    reserved: Mapped[float] = mapped_column(Float, default=0.0)  # of on_hand, set aside for orders
    blocked: Mapped[float] = mapped_column(Float, default=0.0)  # returned / damaged - not usable
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class MmSerial(Base):
    __tablename__ = "mm_serials"
    __table_args__ = (UniqueConstraint("tenant_id", "material_id", "serial", name="uq_mm_serials"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("mm_materials.id"), index=True)
    serial: Mapped[str] = mapped_column(String(80))
    location_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="in_stock")
    order_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    work_order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    # the unit's own life: who supplied it, when it came in, its warranty, when it was installed, its condition
    vendor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    purchase_order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    received_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    warranty_until: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    installed_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    condition: Mapped[str] = mapped_column(String(20), default="new")
    refurbished_count: Mapped[int] = mapped_column(Integer, default=0)
    rma_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class MmSerialEvent(Base):
    """What happened to one unit besides moving - tested, refurbished, sent back to the vendor, replaced, disposed of."""

    __tablename__ = "mm_serial_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    serial_id: Mapped[int] = mapped_column(ForeignKey("mm_serials.id"), index=True)
    event: Mapped[str] = mapped_column(String(30))
    note: Mapped[str] = mapped_column(String(300), default="")
    reference: Mapped[str] = mapped_column(String(80), default="")
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class MmMovement(Base):
    __tablename__ = "mm_movements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    number: Mapped[str] = mapped_column(String(20), default="")
    kind: Mapped[str] = mapped_column(String(20))
    material_id: Mapped[int] = mapped_column(ForeignKey("mm_materials.id"), index=True)
    quantity: Mapped[float] = mapped_column(Float)
    from_location_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    to_location_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    order_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    work_order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    purchase_order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    serials: Mapped[str] = mapped_column(Text, default="")  # comma-separated
    unit_cost: Mapped[float] = mapped_column(Float, default=0.0)
    reference: Mapped[str] = mapped_column(String(150), default="")
    note: Mapped[str] = mapped_column(String(400), default="")
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, index=True)


class MmReservation(Base):
    __tablename__ = "mm_reservations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    order_id: Mapped[int] = mapped_column(Integer, index=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("mm_materials.id"), index=True)
    location_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quantity: Mapped[float] = mapped_column(Float)  # what the order needs
    reserved_qty: Mapped[float] = mapped_column(Float, default=0.0)  # of it, set aside now (still in the store)
    issued_qty: Mapped[float] = mapped_column(Float, default=0.0)  # gone out to the engineer / customer
    consumed_qty: Mapped[float] = mapped_column(Float, default=0.0)  # installed
    status: Mapped[str] = mapped_column(String(20), default="reserved")
    source: Mapped[str] = mapped_column(String(200), default="")  # the product / line it is for
    work_order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    issued_to: Mapped[str] = mapped_column(String(20), default="")  # engineer | customer
    serials: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class MmProductMaterial(Base):
    """A line of a product's material list: the product (by name) - or, with no product, every product of a service
    type - needs `quantity` of the material, when installed that way, for that segment."""

    __tablename__ = "mm_product_materials"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    product: Mapped[str] = mapped_column(String(200), default="")  # "" = any product of the service type
    service_type: Mapped[str] = mapped_column(String(30), default="")  # fixed | fixed_voip | fixed_wireless | mobile | "" = any
    installation: Mapped[str] = mapped_column(String(20), default="any")  # any | technician | self
    segment: Mapped[str] = mapped_column(String(10), default="")  # B2B | B2C | "" = both
    material_id: Mapped[int] = mapped_column(ForeignKey("mm_materials.id"), index=True)
    quantity: Mapped[float] = mapped_column(Float, default=1.0)
    note: Mapped[str] = mapped_column(String(300), default="")


class MmVendor(Base):
    __tablename__ = "mm_vendors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(150))
    email: Mapped[str] = mapped_column(String(200), default="")
    phone: Mapped[str] = mapped_column(String(40), default="")
    lead_time_days: Mapped[int] = mapped_column(Integer, default=7)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    code: Mapped[str] = mapped_column(String(40), default="")
    gstin: Mapped[str] = mapped_column(String(20), default="")
    contact_name: Mapped[str] = mapped_column(String(120), default="")
    address: Mapped[str] = mapped_column(String(400), default="")
    # how documents go to and come from it: by hand, by e-mail, or system to system through the Integration Hub
    integration: Mapped[str] = mapped_column(String(20), default="manual")
    hub_prefix: Mapped[str] = mapped_column(String(30), default="VENDOR")  # its Hub operations: <prefix>_PO_SEND / _RMA_SEND / _STATUS
    payment_terms_days: Mapped[int] = mapped_column(Integer, default=30)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    notes: Mapped[str] = mapped_column(Text, default="")


class MmVendorItem(Base):
    """A vendor's offer for a material: its part number, price, minimum order and lead time - the preferred one is bought from."""

    __tablename__ = "mm_vendor_items"
    __table_args__ = (UniqueConstraint("vendor_id", "material_id", name="uq_mm_vendor_items"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("mm_vendors.id"), index=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("mm_materials.id"), index=True)
    vendor_part_no: Mapped[str] = mapped_column(String(80), default="")
    unit_price: Mapped[float] = mapped_column(Float, default=0.0)
    moq: Mapped[float] = mapped_column(Float, default=1.0)
    lead_time_days: Mapped[int] = mapped_column(Integer, default=7)
    preferred: Mapped[bool] = mapped_column(Boolean, default=False)
    valid_to: Mapped[dt.date | None] = mapped_column(Date, nullable=True)


class MmVendorDoc(Base):
    """A document exchanged with a vendor - the purchase order sent, its acknowledgement, a shipment notice (ASN) with
    serial numbers, an invoice, a return (RMA) and its authorisation, a credit note - with what it carried."""

    __tablename__ = "mm_vendor_docs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    vendor_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    purchase_order_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    rma_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kind: Mapped[str] = mapped_column(String(20))
    direction: Mapped[str] = mapped_column(String(3), default="in")  # out (to the vendor) | in (from it)
    number: Mapped[str] = mapped_column(String(60), default="")  # the vendor's own document number
    status: Mapped[str] = mapped_column(String(20), default="received")  # sent | recorded | received | open | applied | matched | mismatch | posted | failed
    channel: Mapped[str] = mapped_column(String(20), default="manual")  # api | email | manual
    amount: Mapped[float] = mapped_column(Float, default=0.0)
    lines_json: Mapped[str] = mapped_column(Text, default="[]")
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    note: Mapped[str] = mapped_column(String(400), default="")
    correlation_id: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class MmRma(Base):
    """Units going back to their vendor - dead on arrival, faulty, a warranty claim - and how it ended: replaced, credited
    or rejected."""

    __tablename__ = "mm_rmas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    number: Mapped[str] = mapped_column(String(20), default="")
    vendor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("mm_materials.id"), index=True)
    location_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quantity: Mapped[float] = mapped_column(Float, default=1.0)
    serials: Mapped[str] = mapped_column(Text, default="")
    reason: Mapped[str] = mapped_column(String(30), default="faulty")
    status: Mapped[str] = mapped_column(String(20), default="requested")
    vendor_rma: Mapped[str] = mapped_column(String(60), default="")
    replacement_serials: Mapped[str] = mapped_column(Text, default="")
    credit_amount: Mapped[float] = mapped_column(Float, default=0.0)
    note: Mapped[str] = mapped_column(String(400), default="")
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    closed_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)


class MmPurchaseOrder(Base):
    __tablename__ = "mm_purchase_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    number: Mapped[str] = mapped_column(String(20), default="")
    status: Mapped[str] = mapped_column(String(20), default="requested")
    vendor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    location_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # delivered to
    reason: Mapped[str] = mapped_column(String(20), default="manual")  # manual | shortage | reorder
    order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # the customer order a shortage is for
    expected_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    note: Mapped[str] = mapped_column(String(400), default="")
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    approved_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    ordered_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    received_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    # the vendor's side: how it was sent, the vendor's order number and promised date, the invoice match and its ERP posting
    channel: Mapped[str] = mapped_column(String(20), default="")
    sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    vendor_ref: Mapped[str] = mapped_column(String(60), default="")
    acknowledged_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    promised_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    invoice_status: Mapped[str] = mapped_column(String(20), default="none")  # none | matched | mismatch | posted
    erp_ref: Mapped[str] = mapped_column(String(60), default="")


class MmPurchaseOrderLine(Base):
    __tablename__ = "mm_purchase_order_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    purchase_order_id: Mapped[int] = mapped_column(ForeignKey("mm_purchase_orders.id"), index=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("mm_materials.id"))
    quantity: Mapped[float] = mapped_column(Float)
    received_qty: Mapped[float] = mapped_column(Float, default=0.0)
    unit_cost: Mapped[float] = mapped_column(Float, default=0.0)


class MmSettings(Base):
    """How Material Management takes part in the order journeys."""

    __tablename__ = "mm_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), unique=True)
    # the order journeys reserve / issue / consume materials on their own (also without material steps in a plan)
    auto_orders: Mapped[bool] = mapped_column(Boolean, default=True)
    issue_on_dispatch: Mapped[bool] = mapped_column(Boolean, default=True)  # an installation job takes its materials out
    raise_requisitions: Mapped[bool] = mapped_column(Boolean, default=True)  # a shortage / the reorder point raises one
    approve_requisitions: Mapped[bool] = mapped_column(Boolean, default=True)  # requisitions wait for approval
    default_location_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class MmOrderEvent(Base):
    __tablename__ = "mm_order_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    order_id: Mapped[int] = mapped_column(Integer, index=True)
    event: Mapped[str] = mapped_column(String(30))  # reserve | issue | consume | release | receive | error
    status: Mapped[str] = mapped_column(String(20), default="ok")  # ok | short | skipped | error
    message: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(60), default="")  # what asked: the fulfilment step, the B2C journey ...
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
