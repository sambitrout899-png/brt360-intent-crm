"""A CSR's contact with a customer (crm_core/csr_service.py): one call, chat, email or visit - who it was, why
they got in touch, whether their identity was verified, what was done for them (each action the CSR ran), the
notes and how it ended (wrap-up code)."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.timeutils import utcnow

CHANNELS = ("phone", "chat", "email", "walk_in", "social", "portal")
REASONS = ("billing", "payment", "technical", "new_service", "change_service", "relocation", "cancellation", "complaint", "order_status",
           "sim_or_number", "general")
WRAP_CODES = ("resolved", "follow_up", "escalated", "ticket_raised", "order_placed", "callback", "no_action", "transferred")


class CsrInteraction(Base):
    __tablename__ = "csr_interactions"
    __table_args__ = (Index("ix_csr_interactions_party", "tenant_id", "party_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    party_id: Mapped[int] = mapped_column(ForeignKey("parties.id"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    channel: Mapped[str] = mapped_column(String(20), default="phone")
    reason: Mapped[str] = mapped_column(String(30), default="general")
    caller_name: Mapped[str] = mapped_column(String(200), default="")  # who called (a business's contact)
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    verification_note: Mapped[str] = mapped_column(String(300), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    actions_json: Mapped[str] = mapped_column(Text, default="[]")  # [{code, label, at, result_ids}]
    status: Mapped[str] = mapped_column(String(10), default="open")  # open | closed
    wrap_code: Mapped[str] = mapped_column(String(20), default="")
    started_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    ended_at: Mapped[dt.datetime | None] = mapped_column(nullable=True)
