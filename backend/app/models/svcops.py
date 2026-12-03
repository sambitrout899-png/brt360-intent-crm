"""Service Management - network alarms, outages, maintenance, problems and customer notifications
(crm_core/svcops_service.py, crm_core/svcops_notify.py).

  events         what monitoring (an NMS, an EMS, a probe, a person) reports about the network: an alarm on a node,
                 deduplicated (the same alarm again counts up), cleared, suppressed inside a maintenance window, and
                 correlated into the outage it belongs to
  outages        one row per network incident (INC-..., unplanned) or planned maintenance (CHG-...): what is down,
                 its root item, where, how bad, since when, until when, why, its network (parent) ticket and the CSR
                 team's child tickets
  updates        the outage's timeline: status changes, ETAs, notes, notifications - public ones go to customers
  impacts        each affected customer: their services, priority, child ticket, what they were told and when
  notifications  each message to a customer - channel, address, stage, text, status (scheduled for quiet hours,
                 sent, failed, skipped and why)
  preferences    how a customer wants to hear from us: channels in order, opt-outs, quiet hours, language
  problems       PRB-...: the cause behind recurring outages, its workaround and known error
  settings       per tenant: auto-raise, correlation, CSR team, notification policy (JSON)

Times are naive UTC.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.timeutils import utcnow

UNPLANNED_STATUSES = ("detected", "investigating", "identified", "monitoring", "resolved", "cancelled")
PLANNED_STATUSES = ("scheduled", "in_progress", "completed", "cancelled")
CLOSED_STATUSES = ("resolved", "completed", "cancelled")
SEVERITIES = ("sev1", "sev2", "sev3", "sev4")
EVENT_SEVERITIES = ("critical", "major", "minor", "warning", "info", "clear")
CHANNELS = ("email", "sms", "whatsapp")
STAGES = ("advance", "reminder", "started", "update", "resolved", "cancelled", "extended")


class SoSettings(Base):
    __tablename__ = "so_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), unique=True)
    data_json: Mapped[str] = mapped_column(Text, default="{}")
    updated_at: Mapped[dt.datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class SoOutage(Base):
    __tablename__ = "so_outages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    number: Mapped[str] = mapped_column(String(20), index=True)
    kind: Mapped[str] = mapped_column(String(20), default="unplanned")  # unplanned / planned
    title: Mapped[str] = mapped_column(String(300), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="detected", index=True)
    severity: Mapped[str] = mapped_column(String(10), default="sev2")
    root_item_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)  # inventory item at the root of it
    item_ids_json: Mapped[str] = mapped_column(Text, default="[]")  # every item named down / in the work
    region: Mapped[str] = mapped_column(String(200), default="")  # where, when no inventory item is known (city, area, PIN)
    service_types: Mapped[str] = mapped_column(String(200), default="")  # broadband, mobile, voice, tv ... comma-separated
    cause: Mapped[str] = mapped_column(String(300), default="")
    cause_code: Mapped[str] = mapped_column(String(40), default="")  # fibre_cut / power / equipment / congestion / software / maintenance
    customer_summary: Mapped[str] = mapped_column(Text, default="")  # plain words for customers
    ai_notes: Mapped[str] = mapped_column(Text, default="")  # how the AI (or the rules) read it
    source: Mapped[str] = mapped_column(String(30), default="manual")  # monitoring / manual / intent / integration
    starts_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)  # planned window / detected
    ends_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)  # planned window end
    eta: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)  # expected restoration
    eta_source: Mapped[str] = mapped_column(String(30), default="")  # history / default / engineer / planned
    detected_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    acknowledged_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    resolved_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    last_event_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    parent_ticket_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # the network ticket
    problem_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    customers: Mapped[int] = mapped_column(Integer, default=0)
    services: Mapped[int] = mapped_column(Integer, default=0)
    tickets: Mapped[int] = mapped_column(Integer, default=0)
    impact_json: Mapped[str] = mapped_column(Text, default="{}")  # the last impact analysis, summarised
    messages_json: Mapped[str] = mapped_column(Text, default="{}")  # composed texts per stage / language (reused for every customer)
    stages_sent: Mapped[str] = mapped_column(String(200), default="")  # stages already sent to everyone
    auto_notify: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class SoOutageUpdate(Base):
    __tablename__ = "so_outage_updates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    outage_id: Mapped[int] = mapped_column(ForeignKey("so_outages.id"), index=True)
    at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    kind: Mapped[str] = mapped_column(String(20), default="note")  # status / eta / note / alarm / impact / ticket / notification / ai
    status: Mapped[str] = mapped_column(String(20), default="")
    text: Mapped[str] = mapped_column(Text, default="")
    public: Mapped[bool] = mapped_column(Boolean, default=False)  # customers are told
    by: Mapped[str] = mapped_column(String(200), default="")


class SoEvent(Base):
    __tablename__ = "so_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    source: Mapped[str] = mapped_column(String(60), default="manual")  # nms / ems / probe / manual / integration code
    external_id: Mapped[str] = mapped_column(String(120), default="")
    dedupe_key: Mapped[str] = mapped_column(String(300), default="", index=True)
    node: Mapped[str] = mapped_column(String(200), default="")  # as reported
    item_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)  # the inventory item it is on
    region: Mapped[str] = mapped_column(String(200), default="")
    event_type: Mapped[str] = mapped_column(String(60), default="")  # link_down / node_down / power / fibre_cut / high_latency ...
    severity: Mapped[str] = mapped_column(String(20), default="major")
    service_type: Mapped[str] = mapped_column(String(60), default="")
    message: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)  # open / cleared / suppressed / ignored
    outage_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    correlation: Mapped[str] = mapped_column(String(300), default="")  # why it went to that outage (or didn't)
    count: Mapped[int] = mapped_column(Integer, default=1)
    raised_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    last_seen_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    cleared_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    raw_json: Mapped[str] = mapped_column(Text, default="{}")


class SoImpact(Base):
    __tablename__ = "so_impacts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    outage_id: Mapped[int] = mapped_column(ForeignKey("so_outages.id"), index=True)
    party_id: Mapped[int] = mapped_column(Integer, index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    segment: Mapped[str] = mapped_column(String(20), default="")
    services_json: Mapped[str] = mapped_column(Text, default="[]")  # [{"id", "identifier", "label", "type"}]
    service_types: Mapped[str] = mapped_column(String(200), default="")
    how: Mapped[str] = mapped_column(String(30), default="network")  # network (inventory links) / area (address in coverage)
    priority: Mapped[int] = mapped_column(Integer, default=50)  # 0..100, higher first
    priority_reasons: Mapped[str] = mapped_column(String(400), default="")
    ticket_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stages: Mapped[str] = mapped_column(String(200), default="")  # stages told
    messages: Mapped[int] = mapped_column(Integer, default=0)
    last_notified_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    credit_due: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)  # False = no longer affected after a re-analysis
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)


class SoNotification(Base):
    __tablename__ = "so_notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    outage_id: Mapped[int] = mapped_column(Integer, index=True)
    impact_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    party_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    contact_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    recipient: Mapped[str] = mapped_column(String(200), default="")  # name
    channel: Mapped[str] = mapped_column(String(20))
    address: Mapped[str] = mapped_column(String(200), default="")
    stage: Mapped[str] = mapped_column(String(20))
    language: Mapped[str] = mapped_column(String(10), default="en")
    subject: Mapped[str] = mapped_column(String(300), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    why: Mapped[str] = mapped_column(String(400), default="")  # why this channel, this time
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)  # queued / scheduled / sent / simulated / failed / skipped
    scheduled_for: Mapped[dt.datetime] = mapped_column(default=utcnow)
    sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    provider: Mapped[str] = mapped_column(String(30), default="")
    provider_ref: Mapped[str] = mapped_column(String(120), default="")
    detail: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)


class SoPreference(Base):
    __tablename__ = "so_preferences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    party_id: Mapped[int] = mapped_column(Integer, index=True)
    channels: Mapped[str] = mapped_column(String(100), default="")  # preferred order, e.g. "whatsapp,email"
    opted_out: Mapped[str] = mapped_column(String(100), default="")  # channels never to use, or "all"
    quiet_start: Mapped[str] = mapped_column(String(5), default="")  # HH:MM local - blank = the tenant's
    quiet_end: Mapped[str] = mapped_column(String(5), default="")
    language: Mapped[str] = mapped_column(String(10), default="")
    updated_at: Mapped[dt.datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class SoProblem(Base):
    __tablename__ = "so_problems"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    number: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(20), default="new")  # new / investigating / known_error / resolved / closed
    item_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    root_cause: Mapped[str] = mapped_column(Text, default="")
    workaround: Mapped[str] = mapped_column(Text, default="")
    fix: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(30), default="manual")  # manual / recurring (raised by the pattern check)
    occurrences: Mapped[int] = mapped_column(Integer, default=0)
    minutes_down: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(default=utcnow, onupdate=utcnow)
