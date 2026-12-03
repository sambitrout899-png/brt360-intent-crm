"""Lead effort, cost and geography (crm_core/lead_tracking_service.py).

work logs   who worked on a lead, when, for how long, and how far they travelled - a call, a meeting, a site visit.
            Its cost is worked out when it is logged (time x the person's hourly cost + km x the rate per km + other
            expenses) and kept, so a later change of rates never rewrites what a lead cost.
cost rates  a salesperson's hourly cost, travel rate per km and base location (where visits start from); a row with no
            user is the organisation's default.
lead geo    where a lead is: country, state, district, city, locality, PIN code and position - taken from the
            customer's address (or the GIS), and editable.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.timeutils import utcnow

WORK_KINDS = {"call": "Call", "email": "Email", "meeting": "Meeting", "visit": "Site visit", "demo": "Demo",
              "proposal": "Proposal / pricing", "research": "Research", "other": "Other"}
TRAVEL_MODES = {"car": "Car", "bike": "Two-wheeler", "public": "Public transport", "flight": "Flight", "none": "No travel"}


class LeadWorkLog(Base):
    __tablename__ = "lead_work_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    lead_id: Mapped[int] = mapped_column(Integer, index=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)  # the salesperson who did the work
    kind: Mapped[str] = mapped_column(String(20), default="call")
    worked_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
    minutes: Mapped[int] = mapped_column(Integer, default=0)
    travel_mode: Mapped[str] = mapped_column(String(20), default="none")
    travel_km: Mapped[float] = mapped_column(Float, default=0.0)
    distance_source: Mapped[str] = mapped_column(String(20), default="none")  # map | entered | none
    labour_cost: Mapped[float] = mapped_column(Float, default=0.0)
    travel_cost: Mapped[float] = mapped_column(Float, default=0.0)
    other_cost: Mapped[float] = mapped_column(Float, default=0.0)  # tolls, parking, meals, stay
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class SalesCostRate(Base):
    __tablename__ = "sales_cost_rates"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", name="uq_sales_cost_rates"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # None = the organisation's default
    hourly_cost: Mapped[float] = mapped_column(Float, default=0.0)
    per_km: Mapped[float] = mapped_column(Float, default=0.0)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    base_label: Mapped[str] = mapped_column(String(200), default="")  # "Koramangala office"
    base_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    base_lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class LeadGeo(Base):
    __tablename__ = "lead_geo"
    __table_args__ = (UniqueConstraint("lead_id", name="uq_lead_geo_lead"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    lead_id: Mapped[int] = mapped_column(Integer)
    country: Mapped[str] = mapped_column(String(80), default="")
    state: Mapped[str] = mapped_column(String(80), default="")
    district: Mapped[str] = mapped_column(String(80), default="")
    city: Mapped[str] = mapped_column(String(100), default="")
    locality: Mapped[str] = mapped_column(String(120), default="")
    postal_code: Mapped[str] = mapped_column(String(20), default="")
    address: Mapped[str] = mapped_column(String(400), default="")
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(20), default="address")  # address | gis | manual
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
