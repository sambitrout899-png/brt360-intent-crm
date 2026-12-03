"""Page versions - a draft per page, and every published version (app/models/pages.py PageVersion).

Revision ID: f2a4c6e8b0d3
Revises: e7f9a1c3b5d8
Create Date: 2026-11-26
"""

import sqlalchemy as sa
from alembic import op

revision = "f2a4c6e8b0d3"
down_revision = "e7f9a1c3b5d8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "page_versions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("page_key", sa.String(80), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="draft"),
        sa.Column("entity_type", sa.String(30), nullable=False),
        sa.Column("segment", sa.String(10), nullable=True),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("layout_json", sa.Text(), nullable=False, server_default='{"sections": []}'),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("note", sa.String(300), nullable=False, server_default=""),
        sa.Column("source", sa.String(30), nullable=False, server_default="designer"),
        sa.Column("based_on", sa.Integer(), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("published_by", sa.Integer(), nullable=True),
        sa.Column("published_at", sa.DateTime(), nullable=True),
        sa.Column("brt_id", sa.String(20), nullable=False),
        sa.Column("sys_created_at", sa.DateTime(), nullable=True),
        sa.Column("sys_created_by", sa.Integer(), nullable=True),
        sa.Column("sys_created_position_id", sa.Integer(), nullable=True),
        sa.Column("sys_department_id", sa.Integer(), nullable=True),
        sa.Column("sys_updated_at", sa.DateTime(), nullable=True),
        sa.Column("sys_updated_by", sa.Integer(), nullable=True),
        sa.UniqueConstraint("tenant_id", "page_key", "number", name="uq_page_versions_number"),
        sa.UniqueConstraint("brt_id", name="uq_page_versions_brt_id"),
    )
    op.create_index("ix_page_versions_tenant_id", "page_versions", ["tenant_id"])
    op.create_index("ix_page_versions_page_key", "page_versions", ["page_key"])


def downgrade() -> None:
    op.drop_table("page_versions")
