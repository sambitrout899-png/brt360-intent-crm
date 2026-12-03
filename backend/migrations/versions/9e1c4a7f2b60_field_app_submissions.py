"""The mobile app for sales executives and field delivery agents (app/models/field_app.py).

- field_app_submissions: each entry a phone sent, under the phone's own reference, with what it answered - so an
  entry sent again after the phone was offline is never saved twice

Revision ID: 9e1c4a7f2b60
Revises: f2b4d6a8c1e3
Create Date: 2026-12-03
"""

import sqlalchemy as sa
from alembic import op

revision = "9e1c4a7f2b60"
down_revision = "f2b4d6a8c1e3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    name = "field_app_submissions"
    op.create_table(
        name,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("client_ref", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("result_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        # every table carries the BRT_ID and the system audit columns (app/brt_id.py)
        sa.Column("brt_id", sa.String(20), nullable=False),
        sa.Column("sys_created_at", sa.DateTime(), nullable=True),
        sa.Column("sys_created_by", sa.Integer(), nullable=True),
        sa.Column("sys_created_position_id", sa.Integer(), nullable=True),
        sa.Column("sys_department_id", sa.Integer(), nullable=True),
        sa.Column("sys_updated_at", sa.DateTime(), nullable=True),
        sa.Column("sys_updated_by", sa.Integer(), nullable=True),
        sa.UniqueConstraint("brt_id", name=f"uq_{name}_brt_id"),
        sa.UniqueConstraint("tenant_id", "user_id", "client_ref", name="uq_field_app_submission"),
    )
    op.create_index(f"ix_{name}_tenant_id", name, ["tenant_id"])
    op.create_index(f"ix_{name}_user_id", name, ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_field_app_submissions_user_id", table_name="field_app_submissions")
    op.drop_index("ix_field_app_submissions_tenant_id", table_name="field_app_submissions")
    op.drop_table("field_app_submissions")
