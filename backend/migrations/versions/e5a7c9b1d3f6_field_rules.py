"""Business rules on custom fields: text length, character type, number range

Revision ID: e5a7c9b1d3f6
Revises: d4f6a8c0e2b4
Create Date: 2026-11-18 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e5a7c9b1d3f6'
down_revision: Union[str, Sequence[str], None] = 'd4f6a8c0e2b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("custom_field_definitions") as t:
        t.add_column(sa.Column("max_length", sa.Integer(), nullable=True))
        t.add_column(sa.Column("char_type", sa.String(20), nullable=True))
        t.add_column(sa.Column("min_value", sa.Float(), nullable=True))
        t.add_column(sa.Column("max_value", sa.Float(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("custom_field_definitions") as t:
        t.drop_column("max_value")
        t.drop_column("min_value")
        t.drop_column("char_type")
        t.drop_column("max_length")
