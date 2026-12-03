"""Out-of-the-box fulfillment plans by service and payment type: fulfillment_patterns.service_type / payment_type / standard_key

Revision ID: f8b1d3e5a7c9
Revises: e7a9c1d3f5b8
Create Date: 2026-11-13 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f8b1d3e5a7c9'
down_revision: Union[str, Sequence[str], None] = 'e7a9c1d3f5b8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("fulfillment_patterns") as batch:
        batch.add_column(sa.Column("service_type", sa.String(20), nullable=False, server_default=""))
        batch.add_column(sa.Column("payment_type", sa.String(20), nullable=False, server_default=""))
        batch.add_column(sa.Column("standard_key", sa.String(40), nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("fulfillment_patterns") as batch:
        batch.drop_column("standard_key")
        batch.drop_column("payment_type")
        batch.drop_column("service_type")
