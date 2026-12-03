"""Quote and order revisions - one record per change to a deal, whether it is asked for on the quote or found
in the field while the order is being installed (crm_core/deal_revision.py does the work).

  deal_revisions          REV-...: what changed (each parameter, old -> new, whether it changes the price and/or
                          how the service is built), the price impact, the stage the order had reached (its point
                          of no return), the path the change takes (Presales -> approval -> proposal -> customer ->
                          applied), the quote version it made, the change opportunity Presales checked, the order
                          revision it became - and its timeline
  deal_revision_settings  per tenant: when Presales is asked, when the customer must accept, the points of no
                          return, what happens to the installation while a price change is requoted (JSON)
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.timeutils import utcnow

# draft -> presales -> approval -> customer -> (applied | scheduled -> applied) ; or closed early
STATUSES = ("draft", "presales", "approval", "customer", "accepted", "scheduled", "applied",
            "not_feasible", "rejected", "declined", "withdrawn", "replaced")
OPEN_STATUSES = ("draft", "presales", "approval", "customer", "accepted", "scheduled")
SOURCES = ("quote", "installation", "order")


class DealRevisionSettings(Base):
    __tablename__ = "deal_revision_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), unique=True)
    data_json: Mapped[str] = mapped_column(Text, default="{}")
    updated_at: Mapped[dt.datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class DealRevision(Base):
    __tablename__ = "deal_revisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    number: Mapped[str] = mapped_column(String(20), default="", index=True)
    # where it was raised: on the quote, on the site during installation, or on the order desk
    source: Mapped[str] = mapped_column(String(20), default="quote")
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    # the quote version it started from and the version it made (same quote number, next revision)
    base_quote_id: Mapped[int | None] = mapped_column(ForeignKey("quotes.id"), nullable=True, index=True)
    quote_id: Mapped[int | None] = mapped_column(ForeignKey("quotes.id"), nullable=True, index=True)
    quote_number: Mapped[str] = mapped_column(String(30), default="")
    # the order it changes (None while the deal is still a quote) and the work order it was found on
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), nullable=True, index=True)
    work_order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # the change opportunity Presales checks a technical change on
    change_opportunity_id: Mapped[int | None] = mapped_column(ForeignKey("opportunities.id"), nullable=True, index=True)
    # commercial (price) / technical (how it is built) / both
    kind: Mapped[str] = mapped_column(String(20), default="commercial")
    # the stage the order had reached when it was raised, and the path chosen: in_flight | after_activation | quote
    stage: Mapped[str] = mapped_column(String(30), default="quote")
    strategy: Mapped[str] = mapped_column(String(30), default="quote")
    reason: Mapped[str] = mapped_column(Text, default="")
    # [{"parameter", "old", "new", "kind": pricing|technical|commercial|product|site, "affects_price", "affects_provisioning"}]
    changes_json: Mapped[str] = mapped_column(Text, default="[]")
    # {"monthly": {"old", "new", "delta"}, "one_time": {...}, "needs_presales", "needs_customer", "why": [...]}
    impact_json: Mapped[str] = mapped_column(Text, default="{}")
    # what applying it did to the order: lines, work orders, fulfilment tasks, the order revision
    applied_json: Mapped[str] = mapped_column(Text, default="{}")
    timeline_json: Mapped[str] = mapped_column(Text, default="[]")
    monthly_delta: Mapped[float] = mapped_column(Float, default=0.0)
    one_time_delta: Mapped[float] = mapped_column(Float, default=0.0)
    order_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    raised_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(default=utcnow, onupdate=utcnow)
    closed_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
