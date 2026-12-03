"""Material Management, advanced - the material's life in the catalog (lifecycle, successor, manufacturer, warranty,
end of sale / support), each unit's life (vendor, purchase order, received, warranty, installed, condition, RMA) and its
events, vendors as trading partners (GSTIN, contact, how documents are exchanged - by hand, e-mail or the Integration
Hub - payment terms), vendor price lists, the documents exchanged with them (PO, acknowledgement, ASN, invoice, RMA,
credit note), returns to vendors (RMA), and the purchase order's vendor side (sent, vendor order no., promised date,
invoice match, ERP posting). See app/models/materials.py.

Revision ID: f2b4d6a8c1e3
Revises: a1b3c5d7e9f2
Create Date: 2026-12-02
"""

import sqlalchemy as sa
from alembic import op

revision = "f2b4d6a8c1e3"
down_revision = "a1b3c5d7e9f2"
branch_labels = None
depends_on = None


def _system(name: str) -> list:
    """Every table carries the BRT_ID and the system audit columns (app/brt_id.py)."""
    return [
        sa.Column("brt_id", sa.String(20), nullable=False),
        sa.Column("sys_created_at", sa.DateTime(), nullable=True),
        sa.Column("sys_created_by", sa.Integer(), nullable=True),
        sa.Column("sys_created_position_id", sa.Integer(), nullable=True),
        sa.Column("sys_department_id", sa.Integer(), nullable=True),
        sa.Column("sys_updated_at", sa.DateTime(), nullable=True),
        sa.Column("sys_updated_by", sa.Integer(), nullable=True),
        sa.UniqueConstraint("brt_id", name=f"uq_{name}_brt_id"),
    ]


def _tenant() -> sa.Column:
    return sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False)


def upgrade() -> None:
    with op.batch_alter_table("mm_materials") as batch:
        batch.add_column(sa.Column("lifecycle", sa.String(20), nullable=False, server_default="active"))
        batch.add_column(sa.Column("successor_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("manufacturer", sa.String(120), nullable=False, server_default=""))
        batch.add_column(sa.Column("mfr_part_no", sa.String(80), nullable=False, server_default=""))
        batch.add_column(sa.Column("hsn_code", sa.String(20), nullable=False, server_default=""))
        batch.add_column(sa.Column("warranty_months", sa.Integer(), nullable=False, server_default="12"))
        batch.add_column(sa.Column("end_of_sale", sa.Date(), nullable=True))
        batch.add_column(sa.Column("end_of_support", sa.Date(), nullable=True))
    with op.batch_alter_table("mm_serials") as batch:
        batch.add_column(sa.Column("vendor_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("purchase_order_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("received_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("warranty_until", sa.Date(), nullable=True))
        batch.add_column(sa.Column("installed_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("condition", sa.String(20), nullable=False, server_default="new"))
        batch.add_column(sa.Column("refurbished_count", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("rma_id", sa.Integer(), nullable=True))
    with op.batch_alter_table("mm_vendors") as batch:
        batch.add_column(sa.Column("code", sa.String(40), nullable=False, server_default=""))
        batch.add_column(sa.Column("gstin", sa.String(20), nullable=False, server_default=""))
        batch.add_column(sa.Column("contact_name", sa.String(120), nullable=False, server_default=""))
        batch.add_column(sa.Column("address", sa.String(400), nullable=False, server_default=""))
        batch.add_column(sa.Column("integration", sa.String(20), nullable=False, server_default="manual"))
        batch.add_column(sa.Column("hub_prefix", sa.String(30), nullable=False, server_default="VENDOR"))
        batch.add_column(sa.Column("payment_terms_days", sa.Integer(), nullable=False, server_default="30"))
        batch.add_column(sa.Column("currency", sa.String(3), nullable=False, server_default="INR"))
        batch.add_column(sa.Column("notes", sa.Text(), nullable=False, server_default=""))
    with op.batch_alter_table("mm_purchase_orders") as batch:
        batch.add_column(sa.Column("channel", sa.String(20), nullable=False, server_default=""))
        batch.add_column(sa.Column("sent_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("vendor_ref", sa.String(60), nullable=False, server_default=""))
        batch.add_column(sa.Column("acknowledged_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("promised_date", sa.Date(), nullable=True))
        batch.add_column(sa.Column("invoice_status", sa.String(20), nullable=False, server_default="none"))
        batch.add_column(sa.Column("erp_ref", sa.String(60), nullable=False, server_default=""))

    op.create_table(
        "mm_serial_events",
        sa.Column("id", sa.Integer(), primary_key=True), _tenant(),
        sa.Column("serial_id", sa.Integer(), sa.ForeignKey("mm_serials.id"), nullable=False),
        sa.Column("event", sa.String(30), nullable=False),
        sa.Column("note", sa.String(300), nullable=False, server_default=""),
        sa.Column("reference", sa.String(80), nullable=False, server_default=""),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        *_system("mm_serial_events"),
    )
    op.create_index("ix_mm_serial_events_tenant_id", "mm_serial_events", ["tenant_id"])
    op.create_index("ix_mm_serial_events_serial_id", "mm_serial_events", ["serial_id"])

    op.create_table(
        "mm_vendor_items",
        sa.Column("id", sa.Integer(), primary_key=True), _tenant(),
        sa.Column("vendor_id", sa.Integer(), sa.ForeignKey("mm_vendors.id"), nullable=False),
        sa.Column("material_id", sa.Integer(), sa.ForeignKey("mm_materials.id"), nullable=False),
        sa.Column("vendor_part_no", sa.String(80), nullable=False, server_default=""),
        sa.Column("unit_price", sa.Float(), nullable=False, server_default="0"),
        sa.Column("moq", sa.Float(), nullable=False, server_default="1"),
        sa.Column("lead_time_days", sa.Integer(), nullable=False, server_default="7"),
        sa.Column("preferred", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.UniqueConstraint("vendor_id", "material_id", name="uq_mm_vendor_items"),
        *_system("mm_vendor_items"),
    )
    for col in ("tenant_id", "vendor_id", "material_id"):
        op.create_index(f"ix_mm_vendor_items_{col}", "mm_vendor_items", [col])

    op.create_table(
        "mm_vendor_docs",
        sa.Column("id", sa.Integer(), primary_key=True), _tenant(),
        sa.Column("vendor_id", sa.Integer(), nullable=True),
        sa.Column("purchase_order_id", sa.Integer(), nullable=True),
        sa.Column("rma_id", sa.Integer(), nullable=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("direction", sa.String(3), nullable=False, server_default="in"),
        sa.Column("number", sa.String(60), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="received"),
        sa.Column("channel", sa.String(20), nullable=False, server_default="manual"),
        sa.Column("amount", sa.Float(), nullable=False, server_default="0"),
        sa.Column("lines_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("payload_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("note", sa.String(400), nullable=False, server_default=""),
        sa.Column("correlation_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        *_system("mm_vendor_docs"),
    )
    for col in ("tenant_id", "vendor_id", "purchase_order_id"):
        op.create_index(f"ix_mm_vendor_docs_{col}", "mm_vendor_docs", [col])

    op.create_table(
        "mm_rmas",
        sa.Column("id", sa.Integer(), primary_key=True), _tenant(),
        sa.Column("number", sa.String(20), nullable=False, server_default=""),
        sa.Column("vendor_id", sa.Integer(), nullable=True),
        sa.Column("material_id", sa.Integer(), sa.ForeignKey("mm_materials.id"), nullable=False),
        sa.Column("location_id", sa.Integer(), nullable=True),
        sa.Column("quantity", sa.Float(), nullable=False, server_default="1"),
        sa.Column("serials", sa.Text(), nullable=False, server_default=""),
        sa.Column("reason", sa.String(30), nullable=False, server_default="faulty"),
        sa.Column("status", sa.String(20), nullable=False, server_default="requested"),
        sa.Column("vendor_rma", sa.String(60), nullable=False, server_default=""),
        sa.Column("replacement_serials", sa.Text(), nullable=False, server_default=""),
        sa.Column("credit_amount", sa.Float(), nullable=False, server_default="0"),
        sa.Column("note", sa.String(400), nullable=False, server_default=""),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("closed_at", sa.DateTime(), nullable=True),
        *_system("mm_rmas"),
    )
    op.create_index("ix_mm_rmas_tenant_id", "mm_rmas", ["tenant_id"])
    op.create_index("ix_mm_rmas_material_id", "mm_rmas", ["material_id"])


def downgrade() -> None:
    op.drop_table("mm_rmas")
    op.drop_table("mm_vendor_docs")
    op.drop_table("mm_vendor_items")
    op.drop_table("mm_serial_events")
    with op.batch_alter_table("mm_purchase_orders") as batch:
        for col in ("erp_ref", "invoice_status", "promised_date", "acknowledged_at", "vendor_ref", "sent_at", "channel"):
            batch.drop_column(col)
    with op.batch_alter_table("mm_vendors") as batch:
        for col in ("notes", "currency", "payment_terms_days", "hub_prefix", "integration", "address", "contact_name", "gstin", "code"):
            batch.drop_column(col)
    with op.batch_alter_table("mm_serials") as batch:
        for col in ("rma_id", "refurbished_count", "condition", "installed_at", "warranty_until", "received_at", "purchase_order_id", "vendor_id"):
            batch.drop_column(col)
    with op.batch_alter_table("mm_materials") as batch:
        for col in ("end_of_support", "end_of_sale", "warranty_months", "hsn_code", "mfr_part_no", "manufacturer", "successor_id", "lifecycle"):
            batch.drop_column(col)
