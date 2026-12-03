"""Field engineers are people: technicians.user_id links an engineer to the user holding the Installer Engineer position
or the Network Team role (crm_core/fs_roster.py). Engineers without a user - the sample ones - are retired by the roster
the first time it runs; their past visits keep their name.

Revision ID: e7c9b1d3f5a8
Revises: d6b8a0c2e4f6
Create Date: 2026-11-24
"""

import sqlalchemy as sa
from alembic import op

revision = "e7c9b1d3f5a8"
down_revision = "d6b8a0c2e4f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("technicians") as batch_op:
        batch_op.add_column(sa.Column("user_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key("fk_technicians_user_id", "users", ["user_id"], ["id"])
        batch_op.create_index("ix_technicians_user_id", ["user_id"])


def downgrade() -> None:
    with op.batch_alter_table("technicians") as batch_op:
        batch_op.drop_index("ix_technicians_user_id")
        batch_op.drop_constraint("fk_technicians_user_id", type_="foreignkey")
        batch_op.drop_column("user_id")
