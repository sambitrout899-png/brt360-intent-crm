"""Performance Index & Incentives (crm_core/performance_service.py) - a separately licensed module ("performance_incentives").

payees      who is measured and paid: staff (a user), channel partners / LCOs and vendors / contractors
schemes     one per role family: its KPIs with weights and targets, the period, the index floor - and its incentive plan
            (plan amount, payout slabs, kickers, clawback rules, SLA offset, approval chain, payout taxes)
members     the payees a scheme measures (a target of their own, optionally)
periods     a scheme's month / quarter / year: open -> computed -> closed (frozen for payout) -> paid
scores      a payee's index for a period: every KPI's value, target, 0-100 score and the records behind it (evidence)
measures    KPI values captured from outside the platform (a partner's DOA rate from the vendor's RMA report) with a note
statements  what a payee earned in a period and why: earned, adjustments (clawbacks, SLA offsets, kickers), payable,
            maker-checker approval chain, dispute, payout reference
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.timeutils import utcnow

PAYEE_KINDS = {"staff": "Staff", "partner": "Channel partner / LCO", "vendor": "Vendor / contractor"}
FAMILIES = {"sales": "Sales", "service": "Service desk & NOC", "field": "Field service", "partner": "Channel partners", "vendor": "Vendors"}
PERIODS = ("monthly", "quarterly", "annual")
PERIOD_STATUSES = ("open", "computed", "closed", "paid")
STATEMENT_STATUSES = ("draft", "disputed", "in_approval", "approved", "rejected", "paid")


class PiPayee(Base):
    __tablename__ = "pi_payees"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20), default="staff")
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)  # staff - and a partner / vendor's portal user
    name: Mapped[str] = mapped_column(String(200))
    role_label: Mapped[str] = mapped_column(String(120), default="")  # "Key-account manager", "LCO Tier 2"
    circle: Mapped[str] = mapped_column(String(80), default="")  # region / circle
    tier: Mapped[str] = mapped_column(String(40), default="")
    vendor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # Material Management's vendor, for a vendor payee
    employee_code: Mapped[str] = mapped_column(String(40), default="")  # payroll
    gstin: Mapped[str] = mapped_column(String(15), default="")
    pan: Mapped[str] = mapped_column(String(10), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class PiScheme(Base):
    __tablename__ = "pi_schemes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(150))
    family: Mapped[str] = mapped_column(String(20), default="sales")
    payee_kind: Mapped[str] = mapped_column(String(20), default="staff")
    period: Mapped[str] = mapped_column(String(20), default="monthly")
    kpis_json: Mapped[str] = mapped_column(Text, default="[]")  # [{"key", "weight", "target"}]
    achievement_kpi: Mapped[str] = mapped_column(String(40), default="")  # achievement % = this KPI vs its target ("" = the index)
    index_floor: Mapped[float] = mapped_column(Float, default=70.0)  # gate: no payout below it
    # the incentive plan
    plan_amount: Mapped[float] = mapped_column(Float, default=0.0)  # on target, per period
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    slabs_json: Mapped[str] = mapped_column(Text, default="[]")  # [{"from", "to", "mode": none|pro_rata|multiplier, "multiplier"}]
    cap_multiplier: Mapped[float] = mapped_column(Float, default=1.5)
    kickers_json: Mapped[str] = mapped_column(Text, default="[]")  # [{"name", "keywords", "amount", "pct_of_mrc"}]
    clawback_lock_in_days: Mapped[int] = mapped_column(Integer, default=180)  # an order cancelled within it is clawed back
    clawback_mrc_multiple: Mapped[float] = mapped_column(Float, default=1.0)  # how much of its MRC
    clawback_unpaid_days: Mapped[int] = mapped_column(Integer, default=90)  # an invoice unpaid this long is clawed back
    clawback_unpaid_pct: Mapped[float] = mapped_column(Float, default=10.0)  # of what is outstanding
    sla_offset_per_breach: Mapped[float] = mapped_column(Float, default=0.0)
    # % of the payee's lead costs in the period (time, travel, expenses - lead_tracking_service) taken off the payout
    cost_of_sale_pct: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    approval_chain_json: Mapped[str] = mapped_column(Text, default="[]")  # position names, in order - [] = any administrator
    dispute_days: Mapped[int] = mapped_column(Integer, default=5)
    gst_pct: Mapped[float] = mapped_column(Float, default=18.0)  # partners' GST invoice
    tds_pct: Mapped[float] = mapped_column(Float, default=2.0)  # partners: TDS on commission (s.194H)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class PiMember(Base):
    __tablename__ = "pi_members"
    __table_args__ = (UniqueConstraint("scheme_id", "payee_id", name="uq_pi_members"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    scheme_id: Mapped[int] = mapped_column(ForeignKey("pi_schemes.id"), index=True)
    payee_id: Mapped[int] = mapped_column(ForeignKey("pi_payees.id"))
    targets_json: Mapped[str] = mapped_column(Text, default="{}")  # {"booking": 500000} - the payee's own targets
    plan_amount: Mapped[float | None] = mapped_column(Float, nullable=True)  # the payee's own on-target amount
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class PiPeriod(Base):
    __tablename__ = "pi_periods"
    __table_args__ = (UniqueConstraint("scheme_id", "start", name="uq_pi_periods"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    scheme_id: Mapped[int] = mapped_column(ForeignKey("pi_schemes.id"), index=True)
    start: Mapped[dt.date] = mapped_column(Date)
    end: Mapped[dt.date] = mapped_column(Date)  # inclusive
    status: Mapped[str] = mapped_column(String(20), default="open")
    computed_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    dispute_until: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    closed_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    paid_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)


class PiScore(Base):
    __tablename__ = "pi_scores"
    __table_args__ = (UniqueConstraint("period_id", "payee_id", name="uq_pi_scores"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    period_id: Mapped[int] = mapped_column(ForeignKey("pi_periods.id"), index=True)
    payee_id: Mapped[int] = mapped_column(ForeignKey("pi_payees.id"), index=True)
    index_value: Mapped[float] = mapped_column(Float, default=0.0)
    achievement_pct: Mapped[float] = mapped_column(Float, default=0.0)
    forecast_index: Mapped[float | None] = mapped_column(Float, nullable=True)
    rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kpis_json: Mapped[str] = mapped_column(Text, default="[]")  # [{key, label, value, target, score, weight, unit, evidence: [...]}]
    computed_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class PiMeasure(Base):
    __tablename__ = "pi_measures"
    __table_args__ = (UniqueConstraint("period_id", "payee_id", "kpi", name="uq_pi_measures"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    period_id: Mapped[int] = mapped_column(ForeignKey("pi_periods.id"))
    payee_id: Mapped[int] = mapped_column(ForeignKey("pi_payees.id"))
    kpi: Mapped[str] = mapped_column(String(40))
    value: Mapped[float] = mapped_column(Float)
    note: Mapped[str] = mapped_column(String(400), default="")
    recorded_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    recorded_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class PiStatement(Base):
    __tablename__ = "pi_statements"
    __table_args__ = (UniqueConstraint("period_id", "payee_id", name="uq_pi_statements"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    number: Mapped[str] = mapped_column(String(20), index=True)  # INC-000012
    period_id: Mapped[int] = mapped_column(ForeignKey("pi_periods.id"), index=True)
    payee_id: Mapped[int] = mapped_column(ForeignKey("pi_payees.id"), index=True)
    index_value: Mapped[float] = mapped_column(Float, default=0.0)
    achievement_pct: Mapped[float] = mapped_column(Float, default=0.0)
    earned: Mapped[float] = mapped_column(Float, default=0.0)
    adjustments_json: Mapped[str] = mapped_column(Text, default="[]")  # [{kind, label, amount, evidence}]
    payable: Mapped[float] = mapped_column(Float, default=0.0)
    explain: Mapped[str] = mapped_column(Text, default="")  # how it was worked out, in words
    status: Mapped[str] = mapped_column(String(20), default="draft")
    maker_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    approvals_json: Mapped[str] = mapped_column(Text, default="[]")  # [{step, position, decision, by, at, note}]
    dispute_note: Mapped[str] = mapped_column(Text, default="")
    payout_ref: Mapped[str] = mapped_column(String(60), default="")
    paid_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
