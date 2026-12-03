"""Campaign management (crm_core/campaign_service.py): a marketing campaign - its audience, channel, offer, budget and
schedule - its members (each targeted contact and how far they got: sent, opened, responded, lead, won), and the
lead every response becomes, with its prospect made on the way."""

from __future__ import annotations

import datetime as dt

from sqlalchemy import Date, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.timeutils import utcnow

CAMPAIGN_STATUSES = ("draft", "scheduled", "active", "paused", "completed", "cancelled")
CHANNELS = ("email", "sms", "whatsapp", "social", "web", "event", "telemarketing", "partner", "direct_mail")
MEMBER_STATUSES = ("targeted", "sent", "opened", "clicked", "responded", "lead", "converted", "opted_out", "bounced")


class Campaign(Base):
    __tablename__ = "campaigns"
    __table_args__ = (Index("ix_campaigns_tenant", "tenant_id", "status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    name: Mapped[str] = mapped_column(String(200))
    objective: Mapped[str] = mapped_column(String(30), default="acquisition")  # acquisition | upsell | retention | win_back | awareness
    segment: Mapped[str] = mapped_column(String(10), default="B2B")  # B2B | B2C
    channel: Mapped[str] = mapped_column(String(20), default="email")
    status: Mapped[str] = mapped_column(String(20), default="draft")
    start_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    budget: Mapped[float] = mapped_column(Float, default=0.0)
    actual_cost: Mapped[float] = mapped_column(Float, default=0.0)
    target_leads: Mapped[int] = mapped_column(Integer, default=0)
    offerings: Mapped[str] = mapped_column(Text, default="")  # product names it promotes, comma-separated
    subject: Mapped[str] = mapped_column(String(300), default="")
    message: Mapped[str] = mapped_column(Text, default="")
    region: Mapped[str] = mapped_column(String(100), default="")  # leads raised in it get this region when the contact has none
    audience_rule: Mapped[str] = mapped_column(Text, default="{}")  # how the audience was picked: {segment, industry, region, status}
    owner_name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class CampaignMember(Base):
    __tablename__ = "campaign_members"
    __table_args__ = (Index("ix_campaign_members_campaign", "campaign_id", "status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id"))
    party_id: Mapped[int | None] = mapped_column(ForeignKey("parties.id"), nullable=True)  # an existing customer / prospect; set once one is made
    name: Mapped[str] = mapped_column(String(200))
    company: Mapped[str] = mapped_column(String(200), default="")
    email: Mapped[str] = mapped_column(String(200), default="")
    phone: Mapped[str] = mapped_column(String(50), default="")
    status: Mapped[str] = mapped_column(String(20), default="targeted")
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id"), nullable=True)
    interest: Mapped[str] = mapped_column(String(200), default="")  # the offering they responded to
    note: Mapped[str] = mapped_column(Text, default="")
    sent_at: Mapped[dt.datetime | None] = mapped_column(nullable=True)
    responded_at: Mapped[dt.datetime | None] = mapped_column(nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
