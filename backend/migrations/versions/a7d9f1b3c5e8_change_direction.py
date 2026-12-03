"""Asset changes record whether they are an upgrade or a downgrade (the monthly price goes up / down)

Revision ID: a7d9f1b3c5e8
Revises: f5c7e9a1b3d6
Create Date: 2026-11-22 14:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a7d9f1b3c5e8'
down_revision: Union[str, Sequence[str], None] = 'f5c7e9a1b3d6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("asset_changes") as batch:
        batch.add_column(sa.Column("direction", sa.String(20), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("asset_changes") as batch:
        batch.drop_column("direction")
