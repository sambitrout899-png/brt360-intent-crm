"""Material Management - materials, locations, stock, serials, movements, reservations for orders, product material
lists, vendors, purchase orders, settings and what was done for each order (app/models/materials.py).

Revision ID: e7f9a1c3b5d8
Revises: b3c5e7a9d1f4
Create Date: 2026-11-26
"""

import sqlalchemy as sa
from alembic import op

revision = "e7f9a1c3b5d8"
down_revision = "b3c5e7a9d1f4"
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
    op.create_table(
        "mm_materials",
        sa.Column("id", sa.Integer(), primary_key=True), _tenant(),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("category", sa.String(20), nullable=False, server_default="other"),
        sa.Column("unit", sa.String(10), nullable=False, server_default="EA"),
        sa.Column("serialised", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("standard_cost", sa.Float(), nullable=False, server_default="0"),
        sa.Column("reorder_point", sa.Float(), nullable=False, server_default="0"),
        sa.Column("reorder_qty", sa.Float(), nullable=False, server_default="0"),
        sa.Column("lead_time_days", sa.Integer(), nullable=False, server_default="7"),
        sa.Column("vendor_id", sa.Integer(), nullable=True),
        sa.Column("inventory_type", sa.String(60), nullable=False, server_default=""),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "code", name="uq_mm_materials_code"),
        *_system("mm_materials"),
    )
    op.create_index("ix_mm_materials_tenant_id", "mm_materials", ["tenant_id"])

    op.create_table(
        "mm_locations",
        sa.Column("id", sa.Integer(), primary_key=True), _tenant(),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False, server_default="warehouse"),
        sa.Column("region", sa.String(100), nullable=False, server_default=""),
        sa.Column("address", sa.String(400), nullable=False, server_default=""),
        sa.Column("technician_id", sa.Integer(), nullable=True),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "code", name="uq_mm_locations_code"),
        *_system("mm_locations"),
    )
    op.create_index("ix_mm_locations_tenant_id", "mm_locations", ["tenant_id"])

    op.create_table(
        "mm_stock",
        sa.Column("id", sa.Integer(), primary_key=True), _tenant(),
        sa.Column("material_id", sa.Integer(), sa.ForeignKey("mm_materials.id"), nullable=False),
        sa.Column("location_id", sa.Integer(), sa.ForeignKey("mm_locations.id"), nullable=False),
        sa.Column("on_hand", sa.Float(), nullable=False, server_default="0"),
        sa.Column("reserved", sa.Float(), nullable=False, server_default="0"),
        sa.Column("blocked", sa.Float(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("material_id", "location_id", name="uq_mm_stock"),
        *_system("mm_stock"),
    )
    for col in ("tenant_id", "material_id", "location_id"):
        op.create_index(f"ix_mm_stock_{col}", "mm_stock", [col])

    op.create_table(
        "mm_serials",
        sa.Column("id", sa.Integer(), primary_key=True), _tenant(),
        sa.Column("material_id", sa.Integer(), sa.ForeignKey("mm_materials.id"), nullable=False),
        sa.Column("serial", sa.String(80), nullable=False),
        sa.Column("location_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="in_stock"),
        sa.Column("order_id", sa.Integer(), nullable=True),
        sa.Column("work_order_id", sa.Integer(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "material_id", "serial", name="uq_mm_serials"),
        *_system("mm_serials"),
    )
    for col in ("tenant_id", "material_id", "order_id"):
        op.create_index(f"ix_mm_serials_{col}", "mm_serials", [col])

    op.create_table(
        "mm_movements",
        sa.Column("id", sa.Integer(), primary_key=True), _tenant(),
        sa.Column("number", sa.String(20), nullable=False, server_default=""),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("material_id", sa.Integer(), sa.ForeignKey("mm_materials.id"), nullable=False),
        sa.Column("quantity", sa.Float(), nullable=False),
        sa.Column("from_location_id", sa.Integer(), nullable=True),
        sa.Column("to_location_id", sa.Integer(), nullable=True),
        sa.Column("order_id", sa.Integer(), nullable=True),
        sa.Column("work_order_id", sa.Integer(), nullable=True),
        sa.Column("purchase_order_id", sa.Integer(), nullable=True),
        sa.Column("serials", sa.Text(), nullable=False, server_default=""),
        sa.Column("unit_cost", sa.Float(), nullable=False, server_default="0"),
        sa.Column("reference", sa.String(150), nullable=False, server_default=""),
        sa.Column("note", sa.String(400), nullable=False, server_default=""),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        *_system("mm_movements"),
    )
    for col in ("tenant_id", "material_id", "order_id", "created_at"):
        op.create_index(f"ix_mm_movements_{col}", "mm_movements", [col])

    op.create_table(
        "mm_reservations",
        sa.Column("id", sa.Integer(), primary_key=True), _tenant(),
        sa.Column("order_id", sa.Integer(), nullable=False),
        sa.Column("material_id", sa.Integer(), sa.ForeignKey("mm_materials.id"), nullable=False),
        sa.Column("location_id", sa.Integer(), nullable=True),
        sa.Column("quantity", sa.Float(), nullable=False),
        sa.Column("reserved_qty", sa.Float(), nullable=False, server_default="0"),
        sa.Column("issued_qty", sa.Float(), nullable=False, server_default="0"),
        sa.Column("consumed_qty", sa.Float(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(20), nullable=False, server_default="reserved"),
        sa.Column("source", sa.String(200), nullable=False, server_default=""),
        sa.Column("work_order_id", sa.Integer(), nullable=True),
        sa.Column("issued_to", sa.String(20), nullable=False, server_default=""),
        sa.Column("serials", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        *_system("mm_reservations"),
    )
    for col in ("tenant_id", "order_id", "material_id"):
        op.create_index(f"ix_mm_reservations_{col}", "mm_reservations", [col])

    op.create_table(
        "mm_product_materials",
        sa.Column("id", sa.Integer(), primary_key=True), _tenant(),
        sa.Column("product", sa.String(200), nullable=False, server_default=""),
        sa.Column("service_type", sa.String(30), nullable=False, server_default=""),
        sa.Column("installation", sa.String(20), nullable=False, server_default="any"),
        sa.Column("segment", sa.String(10), nullable=False, server_default=""),
        sa.Column("material_id", sa.Integer(), sa.ForeignKey("mm_materials.id"), nullable=False),
        sa.Column("quantity", sa.Float(), nullable=False, server_default="1"),
        sa.Column("note", sa.String(300), nullable=False, server_default=""),
        *_system("mm_product_materials"),
    )
    for col in ("tenant_id", "material_id"):
        op.create_index(f"ix_mm_product_materials_{col}", "mm_product_materials", [col])

    op.create_table(
        "mm_vendors",
        sa.Column("id", sa.Integer(), primary_key=True), _tenant(),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("email", sa.String(200), nullable=False, server_default=""),
        sa.Column("phone", sa.String(40), nullable=False, server_default=""),
        sa.Column("lead_time_days", sa.Integer(), nullable=False, server_default="7"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_system("mm_vendors"),
    )
    op.create_index("ix_mm_vendors_tenant_id", "mm_vendors", ["tenant_id"])

    op.create_table(
        "mm_purchase_orders",
        sa.Column("id", sa.Integer(), primary_key=True), _tenant(),
        sa.Column("number", sa.String(20), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="requested"),
        sa.Column("vendor_id", sa.Integer(), nullable=True),
        sa.Column("location_id", sa.Integer(), nullable=True),
        sa.Column("reason", sa.String(20), nullable=False, server_default="manual"),
        sa.Column("order_id", sa.Integer(), nullable=True),
        sa.Column("expected_date", sa.Date(), nullable=True),
        sa.Column("note", sa.String(400), nullable=False, server_default=""),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("approved_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("ordered_at", sa.DateTime(), nullable=True),
        sa.Column("received_at", sa.DateTime(), nullable=True),
        *_system("mm_purchase_orders"),
    )
    op.create_index("ix_mm_purchase_orders_tenant_id", "mm_purchase_orders", ["tenant_id"])

    op.create_table(
        "mm_purchase_order_lines",
        sa.Column("id", sa.Integer(), primary_key=True), _tenant(),
        sa.Column("purchase_order_id", sa.Integer(), sa.ForeignKey("mm_purchase_orders.id"), nullable=False),
        sa.Column("material_id", sa.Integer(), sa.ForeignKey("mm_materials.id"), nullable=False),
        sa.Column("quantity", sa.Float(), nullable=False),
        sa.Column("received_qty", sa.Float(), nullable=False, server_default="0"),
        sa.Column("unit_cost", sa.Float(), nullable=False, server_default="0"),
        *_system("mm_purchase_order_lines"),
    )
    for col in ("tenant_id", "purchase_order_id"):
        op.create_index(f"ix_mm_purchase_order_lines_{col}", "mm_purchase_order_lines", [col])

    op.create_table(
        "mm_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False, unique=True),
        sa.Column("auto_orders", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("issue_on_dispatch", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("raise_requisitions", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("approve_requisitions", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("default_location_id", sa.Integer(), nullable=True),
        *_system("mm_settings"),
    )

    op.create_table(
        "mm_order_events",
        sa.Column("id", sa.Integer(), primary_key=True), _tenant(),
        sa.Column("order_id", sa.Integer(), nullable=False),
        sa.Column("event", sa.String(30), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="ok"),
        sa.Column("message", sa.Text(), nullable=False, server_default=""),
        sa.Column("source", sa.String(60), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        *_system("mm_order_events"),
    )
    for col in ("tenant_id", "order_id"):
        op.create_index(f"ix_mm_order_events_{col}", "mm_order_events", [col])


def downgrade() -> None:
    for table in ("mm_order_events", "mm_settings", "mm_purchase_order_lines", "mm_purchase_orders", "mm_vendors",
                  "mm_product_materials", "mm_reservations", "mm_movements", "mm_serials", "mm_stock", "mm_locations", "mm_materials"):
        op.drop_table(table)
