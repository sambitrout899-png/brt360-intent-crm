"""Product Master: SID product records, the service / resource catalog, decomposition links,
catalog publications and what each layer was last sent

Revision ID: e4b6d8f0a2c5
Revises: c9e1a3b5d7f0
Create Date: 2026-11-21 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e4b6d8f0a2c5'
down_revision: Union[str, Sequence[str], None] = 'c9e1a3b5d7f0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _system(table: str) -> list[sa.Column]:
    return [
        sa.Column("brt_id", sa.String(20), nullable=False),
        sa.Column("sys_created_at", sa.DateTime(), nullable=True),
        sa.Column("sys_created_by", sa.Integer(), nullable=True),
        sa.Column("sys_created_position_id", sa.Integer(), nullable=True),
        sa.Column("sys_department_id", sa.Integer(), nullable=True),
        sa.Column("sys_updated_at", sa.DateTime(), nullable=True),
        sa.Column("sys_updated_by", sa.Integer(), nullable=True),
        sa.UniqueConstraint("brt_id", name=f"uq_{table}_brt_id"),
    ]


def upgrade() -> None:
    op.create_table(
        "pm_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("code", sa.String(60), nullable=False, server_default=""),
        sa.Column("sid_type", sa.String(30), nullable=False, server_default="product_offering"),
        sa.Column("product_line", sa.String(100), nullable=False, server_default=""),
        sa.Column("family", sa.String(100), nullable=False, server_default=""),
        sa.Column("category", sa.String(200), nullable=False, server_default=""),
        sa.Column("lifecycle", sa.String(12), nullable=False, server_default="concept"),
        sa.Column("short_description", sa.String(300), nullable=False, server_default=""),
        sa.Column("long_description", sa.Text(), nullable=False, server_default=""),
        sa.Column("marketing_copy", sa.Text(), nullable=False, server_default=""),
        sa.Column("tags", sa.String(500), nullable=False, server_default=""),
        sa.Column("channels", sa.String(300), nullable=False, server_default=""),
        sa.Column("brand", sa.String(100), nullable=False, server_default=""),
        sa.Column("owner_name", sa.String(200), nullable=False, server_default=""),
        sa.Column("billing_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("provisioning_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("launch_date", sa.Date(), nullable=True),
        sa.Column("end_of_sale", sa.Date(), nullable=True),
        sa.Column("provenance_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("lifecycle_history_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "name", name="uq_pm_items_tenant_name"),
        *_system("pm_items"),
    )
    op.create_table(
        "pm_service_specs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("layer", sa.String(10), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("code", sa.String(60), nullable=False, server_default=""),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("technology", sa.String(100), nullable=False, server_default=""),
        sa.Column("system", sa.String(100), nullable=False, server_default=""),
        sa.Column("characteristics_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("lifecycle", sa.String(12), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "layer", "name", name="uq_pm_service_specs_name"),
        *_system("pm_service_specs"),
    )
    op.create_table(
        "pm_links",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("source_kind", sa.String(10), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("target_spec_id", sa.Integer(), sa.ForeignKey("pm_service_specs.id"), nullable=False),
        sa.Column("min_qty", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("max_qty", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("role", sa.String(100), nullable=False, server_default=""),
        sa.Column("condition", sa.String(300), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        *_system("pm_links"),
    )
    op.create_index("ix_pm_links_source", "pm_links", ["tenant_id", "source_kind", "source_id"])
    op.create_table(
        "pm_publications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("number", sa.String(20), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="published"),
        sa.Column("items_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("targets_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("results_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("payload_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("published_by", sa.String(200), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        *_system("pm_publications"),
    )
    op.create_index("ix_pm_publications_tenant", "pm_publications", ["tenant_id", "version"])
    op.create_table(
        "pm_sync",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("item_id", sa.Integer(), sa.ForeignKey("pm_items.id"), nullable=False),
        sa.Column("target", sa.String(15), nullable=False),
        sa.Column("publication_id", sa.Integer(), sa.ForeignKey("pm_publications.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("checksum", sa.String(64), nullable=False),
        sa.Column("published_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("item_id", "target", name="uq_pm_sync_item_target"),
        *_system("pm_sync"),
    )


def downgrade() -> None:
    op.drop_table("pm_sync")
    op.drop_index("ix_pm_publications_tenant", table_name="pm_publications")
    op.drop_table("pm_publications")
    op.drop_index("ix_pm_links_source", table_name="pm_links")
    op.drop_table("pm_links")
    op.drop_table("pm_service_specs")
    op.drop_table("pm_items")
