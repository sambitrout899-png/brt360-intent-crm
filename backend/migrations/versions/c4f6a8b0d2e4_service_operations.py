"""Service Operations: network events, outages / maintenance, impacts, customer notifications, preferences, problems

Revision ID: c4f6a8b0d2e4
Revises: b3e5a7c9d1f2
Create Date: 2026-11-23
"""

import sqlalchemy as sa
from alembic import op

revision = "c4f6a8b0d2e4"
down_revision = "b3e5a7c9d1f2"
branch_labels = None
depends_on = None


def _id():
    return sa.Column("id", sa.Integer(), primary_key=True)


def _tenant(unique: bool = False):
    return sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False, unique=unique, index=not unique)


def upgrade() -> None:
    op.create_table(
        "so_settings", _id(), _tenant(unique=True),
        sa.Column("data_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "so_outages", _id(), _tenant(),
        sa.Column("number", sa.String(20), nullable=False, index=True),
        sa.Column("kind", sa.String(20), nullable=False, server_default="unplanned"),
        sa.Column("title", sa.String(300), nullable=False, server_default=""),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="detected", index=True),
        sa.Column("severity", sa.String(10), nullable=False, server_default="sev2"),
        sa.Column("root_item_id", sa.Integer(), nullable=True, index=True),
        sa.Column("item_ids_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("region", sa.String(200), nullable=False, server_default=""),
        sa.Column("service_types", sa.String(200), nullable=False, server_default=""),
        sa.Column("cause", sa.String(300), nullable=False, server_default=""),
        sa.Column("cause_code", sa.String(40), nullable=False, server_default=""),
        sa.Column("customer_summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("ai_notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("source", sa.String(30), nullable=False, server_default="manual"),
        sa.Column("starts_at", sa.DateTime(), nullable=True),
        sa.Column("ends_at", sa.DateTime(), nullable=True),
        sa.Column("eta", sa.DateTime(), nullable=True),
        sa.Column("eta_source", sa.String(30), nullable=False, server_default=""),
        sa.Column("detected_at", sa.DateTime(), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.Column("last_event_at", sa.DateTime(), nullable=True),
        sa.Column("parent_ticket_id", sa.Integer(), nullable=True),
        sa.Column("problem_id", sa.Integer(), nullable=True, index=True),
        sa.Column("customers", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("services", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tickets", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("impact_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("messages_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("stages_sent", sa.String(200), nullable=False, server_default=""),
        sa.Column("auto_notify", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.String(200), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "so_outage_updates", _id(), _tenant(),
        sa.Column("outage_id", sa.Integer(), sa.ForeignKey("so_outages.id"), nullable=False, index=True),
        sa.Column("at", sa.DateTime(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False, server_default="note"),
        sa.Column("status", sa.String(20), nullable=False, server_default=""),
        sa.Column("text", sa.Text(), nullable=False, server_default=""),
        sa.Column("public", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("by", sa.String(200), nullable=False, server_default=""),
    )
    op.create_table(
        "so_events", _id(), _tenant(),
        sa.Column("source", sa.String(60), nullable=False, server_default="manual"),
        sa.Column("external_id", sa.String(120), nullable=False, server_default=""),
        sa.Column("dedupe_key", sa.String(300), nullable=False, server_default="", index=True),
        sa.Column("node", sa.String(200), nullable=False, server_default=""),
        sa.Column("item_id", sa.Integer(), nullable=True, index=True),
        sa.Column("region", sa.String(200), nullable=False, server_default=""),
        sa.Column("event_type", sa.String(60), nullable=False, server_default=""),
        sa.Column("severity", sa.String(20), nullable=False, server_default="major"),
        sa.Column("service_type", sa.String(60), nullable=False, server_default=""),
        sa.Column("message", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="open", index=True),
        sa.Column("outage_id", sa.Integer(), nullable=True, index=True),
        sa.Column("correlation", sa.String(300), nullable=False, server_default=""),
        sa.Column("count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("raised_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.Column("cleared_at", sa.DateTime(), nullable=True),
        sa.Column("raw_json", sa.Text(), nullable=False, server_default="{}"),
    )
    op.create_table(
        "so_impacts", _id(), _tenant(),
        sa.Column("outage_id", sa.Integer(), sa.ForeignKey("so_outages.id"), nullable=False, index=True),
        sa.Column("party_id", sa.Integer(), nullable=False, index=True),
        sa.Column("name", sa.String(200), nullable=False, server_default=""),
        sa.Column("segment", sa.String(20), nullable=False, server_default=""),
        sa.Column("services_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("service_types", sa.String(200), nullable=False, server_default=""),
        sa.Column("how", sa.String(30), nullable=False, server_default="network"),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="50"),
        sa.Column("priority_reasons", sa.String(400), nullable=False, server_default=""),
        sa.Column("ticket_id", sa.Integer(), nullable=True),
        sa.Column("stages", sa.String(200), nullable=False, server_default=""),
        sa.Column("messages", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_notified_at", sa.DateTime(), nullable=True),
        sa.Column("credit_due", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "so_notifications", _id(), _tenant(),
        sa.Column("outage_id", sa.Integer(), nullable=False, index=True),
        sa.Column("impact_id", sa.Integer(), nullable=True),
        sa.Column("party_id", sa.Integer(), nullable=True, index=True),
        sa.Column("contact_id", sa.Integer(), nullable=True),
        sa.Column("recipient", sa.String(200), nullable=False, server_default=""),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("address", sa.String(200), nullable=False, server_default=""),
        sa.Column("stage", sa.String(20), nullable=False),
        sa.Column("language", sa.String(10), nullable=False, server_default="en"),
        sa.Column("subject", sa.String(300), nullable=False, server_default=""),
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column("why", sa.String(400), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="queued", index=True),
        sa.Column("scheduled_for", sa.DateTime(), nullable=False),
        sa.Column("sent_at", sa.DateTime(), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("provider", sa.String(30), nullable=False, server_default=""),
        sa.Column("provider_ref", sa.String(120), nullable=False, server_default=""),
        sa.Column("detail", sa.String(500), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "so_preferences", _id(), _tenant(),
        sa.Column("party_id", sa.Integer(), nullable=False, index=True),
        sa.Column("channels", sa.String(100), nullable=False, server_default=""),
        sa.Column("opted_out", sa.String(100), nullable=False, server_default=""),
        sa.Column("quiet_start", sa.String(5), nullable=False, server_default=""),
        sa.Column("quiet_end", sa.String(5), nullable=False, server_default=""),
        sa.Column("language", sa.String(10), nullable=False, server_default=""),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "so_problems", _id(), _tenant(),
        sa.Column("number", sa.String(20), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="new"),
        sa.Column("item_id", sa.Integer(), nullable=True),
        sa.Column("root_cause", sa.Text(), nullable=False, server_default=""),
        sa.Column("workaround", sa.Text(), nullable=False, server_default=""),
        sa.Column("fix", sa.Text(), nullable=False, server_default=""),
        sa.Column("source", sa.String(30), nullable=False, server_default="manual"),
        sa.Column("occurrences", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("minutes_down", sa.Float(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    for table in ("so_problems", "so_preferences", "so_notifications", "so_impacts", "so_events", "so_outage_updates", "so_outages", "so_settings"):
        op.drop_table(table)
