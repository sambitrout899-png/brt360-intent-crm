"""Intents given to positions (intent_settings.position_ids); the requested service duration on opportunities and quotes
(opportunity_configs.service_term_months, quote_terms.service_term_months)

Revision ID: a9c2e4f6b8d1
Revises: f8b1d3e5a7c9
Create Date: 2026-11-13 19:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a9c2e4f6b8d1'
down_revision: Union[str, Sequence[str], None] = 'f8b1d3e5a7c9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("intent_settings") as batch:
        batch.add_column(sa.Column("position_ids", sa.Text(), nullable=False, server_default=""))
    with op.batch_alter_table("opportunity_configs") as batch:
        batch.add_column(sa.Column("service_term_months", sa.Integer(), nullable=True))
    with op.batch_alter_table("quote_terms") as batch:
        batch.add_column(sa.Column("service_term_months", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("quote_terms") as batch:
        batch.drop_column("service_term_months")
    with op.batch_alter_table("opportunity_configs") as batch:
        batch.drop_column("service_term_months")
    with op.batch_alter_table("intent_settings") as batch:
        batch.drop_column("position_ids")
