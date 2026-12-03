"""An attribute option's price is monthly or one-time (attribute_price_impacts.charge), like a child product's

Revision ID: c7e9a1b3d5f8
Revises: a9c2e4f6b8d1
Create Date: 2026-11-14 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c7e9a1b3d5f8'
down_revision: Union[str, Sequence[str], None] = 'a9c2e4f6b8d1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("attribute_price_impacts") as batch:
        batch.add_column(sa.Column("charge", sa.String(length=20), nullable=False, server_default="recurring"))


def downgrade() -> None:
    with op.batch_alter_table("attribute_price_impacts") as batch:
        batch.drop_column("charge")
