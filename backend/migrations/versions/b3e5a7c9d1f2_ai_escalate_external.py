"""ai_settings.escalate_external - our own model first, the external API for the hard requests

Revision ID: b3e5a7c9d1f2
Revises: a7d9f1b3c5e8
Create Date: 2026-11-23
"""

import sqlalchemy as sa
from alembic import op

revision = "b3e5a7c9d1f2"
down_revision = "a7d9f1b3c5e8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("ai_settings") as batch_op:
        batch_op.add_column(sa.Column("escalate_external", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    with op.batch_alter_table("ai_settings") as batch_op:
        batch_op.drop_column("escalate_external")
