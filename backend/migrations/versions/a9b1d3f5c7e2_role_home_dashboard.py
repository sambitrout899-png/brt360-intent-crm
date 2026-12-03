"""A role's home dashboard: what its users land on - Sales, Customer service, Field & delivery, Finance or IT &
platform (crm_core/role_dashboards.py). Blank = worked out from the role, position and department names.

Revision ID: a9b1d3f5c7e2
Revises: f8a0c2e4b6d9
Create Date: 2026-11-25
"""

import sqlalchemy as sa
from alembic import op

revision = "a9b1d3f5c7e2"
down_revision = "f8a0c2e4b6d9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("app_roles", sa.Column("dashboard", sa.String(20), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("app_roles", "dashboard")
