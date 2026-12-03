"""Catalog synchronisation: the downstream systems the Product Master keeps in step (billing, provisioning,
orchestration, inventory), cross-references to their records, and sync runs

Revision ID: f5c7e9a1b3d6
Revises: e4b6d8f0a2c5
Create Date: 2026-11-22 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f5c7e9a1b3d6'
down_revision: Union[str, Sequence[str], None] = 'e4b6d8f0a2c5'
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
        "pm_systems",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("code", sa.String(40), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("kind", sa.String(15), nullable=False),
        sa.Column("delivery", sa.String(20), nullable=False, server_default="simulated"),
        sa.Column("entities", sa.String(60), nullable=False, server_default="product"),
        sa.Column("trigger", sa.String(15), nullable=False, server_default="manual"),
        sa.Column("filters_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("mapping_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("keep_unmapped", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("hub_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "code", name="uq_pm_systems_code"),
        *_system("pm_systems"),
    )
    op.create_table(
        "pm_xrefs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("system_id", sa.Integer(), sa.ForeignKey("pm_systems.id"), nullable=False),
        sa.Column("entity_kind", sa.String(10), nullable=False),
        sa.Column("entity_id", sa.Integer(), nullable=False),
        sa.Column("local_code", sa.String(60), nullable=False, server_default=""),
        sa.Column("external_id", sa.String(200), nullable=False, server_default=""),
        sa.Column("external_code", sa.String(200), nullable=False, server_default=""),
        sa.Column("external_version", sa.String(60), nullable=False, server_default=""),
        sa.Column("status", sa.String(10), nullable=False, server_default="linked"),
        sa.Column("checksum", sa.String(64), nullable=False, server_default=""),
        sa.Column("last_action", sa.String(10), nullable=False, server_default=""),
        sa.Column("last_error", sa.Text(), nullable=False, server_default=""),
        sa.Column("linked_by", sa.String(20), nullable=False, server_default="sync"),
        sa.Column("synced_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("system_id", "entity_kind", "entity_id", name="uq_pm_xrefs_entity"),
        *_system("pm_xrefs"),
    )
    op.create_index("ix_pm_xrefs_external", "pm_xrefs", ["system_id", "external_id"])
    op.create_table(
        "pm_sync_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("system_id", sa.Integer(), sa.ForeignKey("pm_systems.id"), nullable=False),
        sa.Column("number", sa.String(20), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False, server_default="push"),
        sa.Column("trigger", sa.String(15), nullable=False, server_default="manual"),
        sa.Column("status", sa.String(12), nullable=False, server_default="completed"),
        sa.Column("publication_id", sa.Integer(), nullable=True),
        sa.Column("counts_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("results_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("message", sa.Text(), nullable=False, server_default=""),
        sa.Column("started_by", sa.String(200), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        *_system("pm_sync_runs"),
    )
    op.create_index("ix_pm_sync_runs_system", "pm_sync_runs", ["tenant_id", "system_id"])


def downgrade() -> None:
    op.drop_index("ix_pm_sync_runs_system", table_name="pm_sync_runs")
    op.drop_table("pm_sync_runs")
    op.drop_index("ix_pm_xrefs_external", table_name="pm_xrefs")
    op.drop_table("pm_xrefs")
    op.drop_table("pm_systems")
