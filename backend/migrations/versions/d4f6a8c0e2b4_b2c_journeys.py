"""A consumer order's guided journey (eTOM Order Handling): b2c_journeys

Revision ID: d4f6a8c0e2b4
Revises: c7e9a1b3d5f8
Create Date: 2026-11-15 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd4f6a8c0e2b4'
down_revision: Union[str, Sequence[str], None] = 'c7e9a1b3d5f8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "b2c_journeys",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id"), nullable=False, unique=True),
        sa.Column("service_type", sa.String(20), nullable=False, server_default="fixed"),
        sa.Column("payment_type", sa.String(20), nullable=False, server_default="postpaid"),
        sa.Column("sim_type", sa.String(20), nullable=False, server_default=""),
        sa.Column("stage", sa.String(30), nullable=False, server_default="configure"),
        sa.Column("done_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("selection_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("advance_due", sa.Float(), nullable=False, server_default="0"),
        sa.Column("advance_paid", sa.Float(), nullable=False, server_default="0"),
        sa.Column("shipping", sa.String(20), nullable=False, server_default=""),
        sa.Column("shipping_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("approval_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("brt_id", sa.String(20), nullable=False),
        sa.Column("sys_created_at", sa.DateTime(), nullable=True),
        sa.Column("sys_created_by", sa.Integer(), nullable=True),
        sa.Column("sys_created_position_id", sa.Integer(), nullable=True),
        sa.Column("sys_department_id", sa.Integer(), nullable=True),
        sa.Column("sys_updated_at", sa.DateTime(), nullable=True),
        sa.Column("sys_updated_by", sa.Integer(), nullable=True),
        sa.UniqueConstraint("brt_id", name="uq_b2c_journeys_brt_id"),
    )
    op.create_index("ix_b2c_journeys_tenant", "b2c_journeys", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_b2c_journeys_tenant", table_name="b2c_journeys")
    op.drop_table("b2c_journeys")
