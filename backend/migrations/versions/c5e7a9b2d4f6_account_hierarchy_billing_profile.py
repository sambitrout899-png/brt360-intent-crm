"""Account hierarchy: the billing profile an order and an installed service are billed on

Revision ID: c5e7a9b2d4f6
Revises: b4d6f8a1c3e5
Create Date: 2026-11-12 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c5e7a9b2d4f6'
down_revision: Union[str, Sequence[str], None] = 'b4d6f8a1c3e5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("orders") as batch:
        batch.add_column(sa.Column("billing_profile_id", sa.Integer(), nullable=True))
    with op.batch_alter_table("assets") as batch:
        batch.add_column(sa.Column("billing_profile_id", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("assets") as batch:
        batch.drop_column("billing_profile_id")
    with op.batch_alter_table("orders") as batch:
        batch.drop_column("billing_profile_id")
