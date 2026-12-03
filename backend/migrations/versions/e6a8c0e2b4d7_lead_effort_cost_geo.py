"""Lead effort, cost and geography (app/models/lead_tracking.py) - and the incentive's cost-of-sale deduction.

- lead_work_logs: each call / meeting / site visit on a lead - minutes, travel km, and its cost as priced when logged
- sales_cost_rates: hourly cost, rate per km and base location - the organisation's default and each salesperson's
- lead_geo: where a lead is - country, state, district, city, locality, PIN, position
- pi_schemes.cost_of_sale_pct: the share of a payee's lead costs taken off their incentive

Revision ID: e6a8c0e2b4d7
Revises: d4f6a8c0e2b5
Create Date: 2026-11-30
"""

import sqlalchemy as sa
from alembic import op

revision = "e6a8c0e2b4d7"
down_revision = "d4f6a8c0e2b5"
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


def _table(name: str, *cols) -> None:
    op.create_table(name, sa.Column("id", sa.Integer(), primary_key=True),
                    sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False), *cols, *_system(name))
    op.create_index(f"ix_{name}_tenant_id", name, ["tenant_id"])


def upgrade() -> None:
    _table("lead_work_logs",
           sa.Column("lead_id", sa.Integer(), nullable=False), sa.Column("user_id", sa.Integer(), nullable=False),
           sa.Column("kind", sa.String(20), nullable=False, server_default="call"), sa.Column("worked_at", sa.DateTime(), nullable=False),
           sa.Column("minutes", sa.Integer(), nullable=False, server_default="0"),
           sa.Column("travel_mode", sa.String(20), nullable=False, server_default="none"),
           sa.Column("travel_km", sa.Float(), nullable=False, server_default="0"),
           sa.Column("distance_source", sa.String(20), nullable=False, server_default="none"),
           sa.Column("labour_cost", sa.Float(), nullable=False, server_default="0"), sa.Column("travel_cost", sa.Float(), nullable=False, server_default="0"),
           sa.Column("other_cost", sa.Float(), nullable=False, server_default="0"), sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
           sa.Column("notes", sa.Text(), nullable=False, server_default=""), sa.Column("created_at", sa.DateTime(), nullable=False))
    op.create_index("ix_lead_work_logs_lead_id", "lead_work_logs", ["lead_id"])
    op.create_index("ix_lead_work_logs_user_id", "lead_work_logs", ["user_id"])
    _table("sales_cost_rates",
           sa.Column("user_id", sa.Integer(), nullable=True), sa.Column("hourly_cost", sa.Float(), nullable=False, server_default="0"),
           sa.Column("per_km", sa.Float(), nullable=False, server_default="0"), sa.Column("currency", sa.String(3), nullable=False, server_default="INR"),
           sa.Column("base_label", sa.String(200), nullable=False, server_default=""), sa.Column("base_lat", sa.Float(), nullable=True),
           sa.Column("base_lon", sa.Float(), nullable=True), sa.Column("updated_at", sa.DateTime(), nullable=False),
           sa.UniqueConstraint("tenant_id", "user_id", name="uq_sales_cost_rates"))
    _table("lead_geo",
           sa.Column("lead_id", sa.Integer(), nullable=False), sa.Column("country", sa.String(80), nullable=False, server_default=""),
           sa.Column("state", sa.String(80), nullable=False, server_default=""), sa.Column("district", sa.String(80), nullable=False, server_default=""),
           sa.Column("city", sa.String(100), nullable=False, server_default=""), sa.Column("locality", sa.String(120), nullable=False, server_default=""),
           sa.Column("postal_code", sa.String(20), nullable=False, server_default=""), sa.Column("address", sa.String(400), nullable=False, server_default=""),
           sa.Column("lat", sa.Float(), nullable=True), sa.Column("lon", sa.Float(), nullable=True),
           sa.Column("source", sa.String(20), nullable=False, server_default="address"), sa.Column("updated_at", sa.DateTime(), nullable=False),
           sa.UniqueConstraint("lead_id", name="uq_lead_geo_lead"))
    with op.batch_alter_table("pi_schemes") as batch:
        batch.add_column(sa.Column("cost_of_sale_pct", sa.Float(), nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("pi_schemes") as batch:
        batch.drop_column("cost_of_sale_pct")
    op.drop_table("lead_geo")
    op.drop_table("sales_cost_rates")
    op.drop_index("ix_lead_work_logs_user_id", table_name="lead_work_logs")
    op.drop_index("ix_lead_work_logs_lead_id", table_name="lead_work_logs")
    op.drop_table("lead_work_logs")
