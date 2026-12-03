"""Every run of a flow, however it ended - Flow Studio's run history and the audit trail's flow entries
(orchestration/flow_logs.py). Runs from before this table are read back from the event log on first view.

Revision ID: b3c5e7a9d1f4
Revises: a9b1d3f5c7e2
Create Date: 2026-11-25
"""

import sqlalchemy as sa
from alembic import op

revision = "b3c5e7a9d1f4"
down_revision = "a9b1d3f5c7e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "flow_run_logs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.Integer, sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("flow_id", sa.Integer, nullable=False),
        sa.Column("flow_name", sa.String(150), nullable=False, server_default=""),
        sa.Column("flow_version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("execution_id", sa.Integer, nullable=True),
        sa.Column("run_id", sa.Integer, nullable=True),
        sa.Column("trigger", sa.String(200), nullable=False, server_default=""),
        sa.Column("entity_type", sa.String(30), nullable=True),
        sa.Column("entity_id", sa.Integer, nullable=True),
        sa.Column("outcome", sa.String(20), nullable=False, server_default="completed"),
        sa.Column("undone", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("summary", sa.Text, nullable=False, server_default=""),
        sa.Column("error_code", sa.String(60), nullable=False, server_default=""),
        sa.Column("error_message", sa.Text, nullable=False, server_default=""),
        sa.Column("steps", sa.Integer, nullable=False, server_default="0"),
        sa.Column("calls", sa.Integer, nullable=False, server_default="0"),
        sa.Column("started_at", sa.DateTime, nullable=False),
        sa.Column("finished_at", sa.DateTime, nullable=True),
        sa.Column("duration_ms", sa.Integer, nullable=True),
        sa.Column("trace_json", sa.Text, nullable=False, server_default="[]"),
        sa.Column("source", sa.String(10), nullable=False, server_default="live"),
        sa.Column("event_id", sa.Integer, nullable=True),
        # every table carries the BRT_ID and the system audit columns (app/brt_id.py)
        sa.Column("brt_id", sa.String(20), nullable=False),
        sa.Column("sys_created_at", sa.DateTime(), nullable=True),
        sa.Column("sys_created_by", sa.Integer(), nullable=True),
        sa.Column("sys_created_position_id", sa.Integer(), nullable=True),
        sa.Column("sys_department_id", sa.Integer(), nullable=True),
        sa.Column("sys_updated_at", sa.DateTime(), nullable=True),
        sa.Column("sys_updated_by", sa.Integer(), nullable=True),
        sa.UniqueConstraint("brt_id", name="uq_flow_run_logs_brt_id"),
    )
    op.create_index("ix_flow_run_logs_tenant_started", "flow_run_logs", ["tenant_id", "started_at"])
    op.create_index("ix_flow_run_logs_flow_started", "flow_run_logs", ["flow_id", "started_at"])
    op.create_index("ix_flow_run_logs_event", "flow_run_logs", ["event_id"])


def downgrade() -> None:
    op.drop_index("ix_flow_run_logs_event", "flow_run_logs")
    op.drop_index("ix_flow_run_logs_flow_started", "flow_run_logs")
    op.drop_index("ix_flow_run_logs_tenant_started", "flow_run_logs")
    op.drop_table("flow_run_logs")
