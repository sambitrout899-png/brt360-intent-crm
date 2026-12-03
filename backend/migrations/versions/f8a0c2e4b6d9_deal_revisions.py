"""Quote and order revisions (REV-...): one record per change to a deal - asked for on the quote or found on site
during installation - with what changed, its price impact, the stage the order had reached and the path it takes
(crm_core/deal_revision.py). Every table carries BRT_ID and the system fields.

Revision ID: f8a0c2e4b6d9
Revises: e7c9b1d3f5a8
Create Date: 2026-11-25
"""

import sqlalchemy as sa
from alembic import op

revision = "f8a0c2e4b6d9"
down_revision = "e7c9b1d3f5a8"
branch_labels = None
depends_on = None


def _system() -> list[sa.Column]:
    return [
        sa.Column("brt_id", sa.String(20), nullable=False, unique=True),
        sa.Column("sys_created_at", sa.DateTime(), nullable=True),
        sa.Column("sys_created_by", sa.Integer(), nullable=True),
        sa.Column("sys_created_position_id", sa.Integer(), nullable=True),
        sa.Column("sys_department_id", sa.Integer(), nullable=True),
        sa.Column("sys_updated_at", sa.DateTime(), nullable=True),
        sa.Column("sys_updated_by", sa.Integer(), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "deal_revision_settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False, unique=True),
        sa.Column("data_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        *_system(),
    )
    op.create_table(
        "deal_revisions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("number", sa.String(20), nullable=False, server_default=""),
        sa.Column("source", sa.String(20), nullable=False, server_default="quote"),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("base_quote_id", sa.Integer(), sa.ForeignKey("quotes.id"), nullable=True),
        sa.Column("quote_id", sa.Integer(), sa.ForeignKey("quotes.id"), nullable=True),
        sa.Column("quote_number", sa.String(30), nullable=False, server_default=""),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id"), nullable=True),
        sa.Column("work_order_id", sa.Integer(), nullable=True),
        sa.Column("change_opportunity_id", sa.Integer(), sa.ForeignKey("opportunities.id"), nullable=True),
        sa.Column("kind", sa.String(20), nullable=False, server_default="commercial"),
        sa.Column("stage", sa.String(30), nullable=False, server_default="quote"),
        sa.Column("strategy", sa.String(30), nullable=False, server_default="quote"),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("changes_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("impact_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("applied_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("timeline_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("monthly_delta", sa.Float(), nullable=False, server_default="0"),
        sa.Column("one_time_delta", sa.Float(), nullable=False, server_default="0"),
        sa.Column("order_revision", sa.Integer(), nullable=True),
        sa.Column("raised_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("closed_at", sa.DateTime(), nullable=True),
        *_system(),
    )
    for column in ("tenant_id", "number", "status", "base_quote_id", "quote_id", "order_id", "change_opportunity_id"):
        op.create_index(f"ix_deal_revisions_{column}", "deal_revisions", [column])


def downgrade() -> None:
    for column in ("tenant_id", "number", "status", "base_quote_id", "quote_id", "order_id", "change_opportunity_id"):
        op.drop_index(f"ix_deal_revisions_{column}", table_name="deal_revisions")
    op.drop_table("deal_revisions")
    op.drop_table("deal_revision_settings")
