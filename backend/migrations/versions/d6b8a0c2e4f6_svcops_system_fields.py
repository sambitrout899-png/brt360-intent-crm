"""Service Operations tables get the BRT_ID and system fields every table carries (c4f6a8b0d2e4 left them out:
the app read so_notifications.brt_id and failed). Only what is missing is added; rows already there get their BRT_ID.

Revision ID: d6b8a0c2e4f6
Revises: c4f6a8b0d2e4
Create Date: 2026-11-23
"""

import datetime as dt

import sqlalchemy as sa
from alembic import op

revision = "d6b8a0c2e4f6"
down_revision = "c4f6a8b0d2e4"
branch_labels = None
depends_on = None

TABLES = ("so_settings", "so_outages", "so_outage_updates", "so_events", "so_impacts", "so_notifications", "so_preferences", "so_problems")
SYSTEM_COLUMNS = [
    ("sys_created_at", sa.DateTime()),
    ("sys_created_by", sa.Integer()),
    ("sys_created_position_id", sa.Integer()),
    ("sys_department_id", sa.Integer()),
    ("sys_updated_at", sa.DateTime()),
    ("sys_updated_by", sa.Integer()),
]


def upgrade() -> None:
    from app import brt_id

    bind = op.get_bind()
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    for table in TABLES:
        inspector = sa.inspect(bind)
        if table not in inspector.get_table_names():
            continue
        columns = {c["name"] for c in inspector.get_columns(table)}
        had_brt_id = "brt_id" in columns
        if not had_brt_id:
            op.add_column(table, sa.Column("brt_id", sa.String(20), nullable=True))
        for name, type_ in SYSTEM_COLUMNS:
            if name not in columns:
                op.add_column(table, sa.Column(name, type_, nullable=True))
        if had_brt_id:
            continue
        created = "created_at" in columns
        rows = bind.execute(sa.text(f"SELECT id{', created_at' if created else ''} FROM {table} ORDER BY id")).fetchall()
        if rows:
            numbers = brt_id.reserve(bind, len(rows))
            for row, number in zip(rows, numbers):
                bind.execute(sa.text(f"UPDATE {table} SET brt_id = :b, sys_created_at = :c WHERE id = :i"),
                             {"b": brt_id.code_for(number, table), "c": (row[1] if created else None) or now, "i": row[0]})
        with op.batch_alter_table(table) as batch_op:
            batch_op.alter_column("brt_id", existing_type=sa.String(20), nullable=False)
            batch_op.create_unique_constraint(f"uq_{table}_brt_id", ["brt_id"])


def downgrade() -> None:
    for table in TABLES:
        with op.batch_alter_table(table) as batch_op:
            batch_op.drop_constraint(f"uq_{table}_brt_id", type_="unique")
            batch_op.drop_column("brt_id")
            for name, _ in SYSTEM_COLUMNS:
                batch_op.drop_column(name)
