"""The KPIs the performance index is built from - each one read from the work the platform already records, never
self-reported, and each value carrying the records behind it (evidence), so a dispute is settled on facts.

    KPIS["booking"].compute(ctx) -> (value, evidence)        ctx: Ctx(db, tenant_id, payee, start, end, params)

Who a record belongs to: its owner (Assign / hand over) - else whoever created it. A field engineer's jobs are the
work orders assigned to the technician that is them (Technician.user_id). A partner's or vendor's KPIs are captured
from their reports (performance_service.record_measure) until a feed brings them in.

Scores: each KPI scores 0-100 against its target - value / target for "more is better", target / value for "less is
better" (0 of a "less is better" KPI scores 100). The index is the weighted average of the scores.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any, Callable

from sqlalchemy.orm import Session

CLOSED_TICKET = ("resolved", "closed", "cancelled")
# hours a ticket of each severity is to be resolved in, when its service request has no committed time
SLA_HOURS = {"critical": 4, "high": 8, "medium": 24, "low": 72}
EVIDENCE_CAP = 50


@dataclass
class Ctx:
    db: Session
    tenant_id: int
    payee: Any  # PiPayee
    start: dt.datetime
    end: dt.datetime  # exclusive
    params: dict[str, Any] = field(default_factory=dict)

    @property
    def user_id(self) -> int | None:
        return self.payee.user_id


@dataclass
class Kpi:
    key: str
    label: str
    family: str
    unit: str  # pct | count | money | hours | days | score
    better: str  # high | low
    target: float
    compute: Callable[[Ctx], tuple[float | None, list[dict[str, Any]]]] | None
    help: str = ""
    additive: bool = False  # a sum or a count - forecast to period end in proportion to the time gone

    def score(self, value: float | None, target: float) -> float | None:
        if value is None:
            return None
        if self.better == "high":
            return max(0.0, min(100.0, 100.0 * value / target)) if target > 0 else (100.0 if value > 0 else 0.0)
        if value <= 0:
            return 100.0
        return max(0.0, min(100.0, 100.0 * target / value))


def _ev(kind: str, rid: int, label: str) -> dict[str, Any]:
    return {"entity_type": kind, "entity_id": rid, "label": label}


def _owners(db: Session, tenant_id: int, entity_type: str, ids: list[int]) -> dict[int, int | None]:
    from app.models.lifecycle import EntityRecordMeta

    if not ids:
        return {}
    rows = db.query(EntityRecordMeta.entity_id, EntityRecordMeta.owner_user_id).filter(
        EntityRecordMeta.tenant_id == tenant_id, EntityRecordMeta.entity_type == entity_type, EntityRecordMeta.entity_id.in_(ids)).all()
    return {eid: uid for eid, uid in rows if uid}


def _mine(ctx: Ctx, rows: list[Any], entity_type: str) -> list[Any]:
    """The rows that are the payee's: owned by them - or, with no owner, created by them."""
    if ctx.user_id is None:
        return []
    owners = _owners(ctx.db, ctx.tenant_id, entity_type, [r.id for r in rows])
    return [r for r in rows if owners.get(r.id, getattr(r, "sys_created_by", None)) == ctx.user_id]


def _pct(part: float, whole: float) -> float | None:
    return round(100.0 * part / whole, 1) if whole else None


# ------------------------------------------------------------------ sales

def _orders(ctx: Ctx) -> list[Any]:
    from app.models.orders import Order, OrderStatus

    rows = ctx.db.query(Order).filter(Order.tenant_id == ctx.tenant_id, Order.created_at >= ctx.start, Order.created_at < ctx.end,
                                      Order.status.notin_([OrderStatus.cancelled, OrderStatus.rejected])).all()
    return _mine(ctx, rows, "order")


def booking(ctx: Ctx):
    orders = _orders(ctx)
    return round(sum(o.monthly_price or 0 for o in orders), 2), [_ev("order", o.id, f"Order #{o.id} · MRC {o.monthly_price:,.0f}") for o in orders]


def new_logos(ctx: Ctx):
    from sqlalchemy import func

    from app.models.orders import Order

    orders = _orders(ctx)
    firsts = dict(ctx.db.query(Order.party_id, func.min(Order.id)).filter(Order.tenant_id == ctx.tenant_id,
                                                                          Order.party_id.in_({o.party_id for o in orders} or {0}))
                  .group_by(Order.party_id).all())
    new = [o for o in orders if firsts.get(o.party_id) == o.id]
    return float(len(new)), [_ev("party", o.party_id, f"Customer #{o.party_id} - first order #{o.id}") for o in new]


def collections(ctx: Ctx):
    from app.models.comms import CmInvoice
    from app.models.orders import Order

    all_orders = ctx.db.query(Order).filter(Order.tenant_id == ctx.tenant_id).all()
    parties = {o.party_id for o in _mine(ctx, all_orders, "order")}
    if not parties:
        return None, []
    due = ctx.db.query(CmInvoice).filter(CmInvoice.tenant_id == ctx.tenant_id, CmInvoice.party_id.in_(parties),
                                         CmInvoice.due_date >= ctx.start.date(), CmInvoice.due_date < ctx.end.date()).all()
    if not due:
        return None, []
    ok = [i for i in due if i.status == "paid" and not i.late_fee_applied]
    return _pct(len(ok), len(due)), [_ev("invoice", i.id, f"{i.invoice_number or i.id}: {i.status}") for i in due]


def discount_leakage(ctx: Ctx):
    from app.models.crm import Quote

    authority = float(ctx.params.get("authority_pct", 10))
    quotes = _mine(ctx, ctx.db.query(Quote).filter(Quote.tenant_id == ctx.tenant_id, Quote.created_at >= ctx.start, Quote.created_at < ctx.end).all(),
                   "quote")
    if not quotes:
        return None, []
    over = [q for q in quotes if (q.requested_discount_pct or 0) > authority]
    leak = sum(max(0.0, (q.requested_discount_pct or 0) - authority) for q in quotes) / len(quotes)
    return round(leak, 2), [_ev("quote", q.id, f"Quote #{q.id}: {q.requested_discount_pct:g}% discount (authority {authority:g}%)") for q in over]


def win_rate(ctx: Ctx):
    from app.models.crm import Opportunity
    from app.models.lifecycle import EntityStateHistory

    moves = ctx.db.query(EntityStateHistory).filter(EntityStateHistory.tenant_id == ctx.tenant_id, EntityStateHistory.entity_type == "opportunity",
                                                    EntityStateHistory.to_state.in_(("won", "lost")), EntityStateHistory.created_at >= ctx.start,
                                                    EntityStateHistory.created_at < ctx.end).all()
    opps = {o.id: o for o in ctx.db.query(Opportunity).filter(Opportunity.id.in_({m.entity_id for m in moves} or {0})).all()}
    mine = {o.id for o in _mine(ctx, list(opps.values()), "opportunity")}
    last = {m.entity_id: m.to_state for m in sorted(moves, key=lambda m: m.id) if m.entity_id in mine}
    if not last:
        return None, []
    won = [k for k, v in last.items() if v == "won"]
    return _pct(len(won), len(last)), [_ev("opportunity", k, f"Opportunity #{k}: {v}") for k, v in last.items()]


def quote_to_order(ctx: Ctx):
    from app.models.crm import Quote

    orders = [o for o in _orders(ctx) if o.quote_id]
    quotes = {q.id: q for q in ctx.db.query(Quote).filter(Quote.id.in_({o.quote_id for o in orders} or {0})).all()}
    days = [((o.created_at - quotes[o.quote_id].created_at).total_seconds() / 86400, o) for o in orders if o.quote_id in quotes]
    if not days:
        return None, []
    return round(sum(d for d, _ in days) / len(days), 1), [_ev("order", o.id, f"Order #{o.id}: {d:.1f} days from quote") for d, o in days]


# ------------------------------------------------------------------ leads: conversion, cost, cycle time (lead_tracking_service)

def _lead_stats(ctx: Ctx) -> dict[str, Any]:
    from app.crm_core import lead_tracking_service as lts

    return lts.payee_stats(ctx.db, ctx.tenant_id, ctx.user_id, ctx.start, ctx.end)


def lead_conversion(ctx: Ctx):
    closed = _lead_stats(ctx)["closed"]
    if not closed:
        return None, []
    won = [c for c in closed if c["status"] == "won"]
    return _pct(len(won), len(closed)), [_ev("lead", c["lead_id"], f"Lead #{c['lead_id']}: {c['status']} after {c['days']:g} days") for c in closed]


def lead_cost_per_win(ctx: Ctx):
    from app.crm_core import lead_tracking_service as lts

    s = _lead_stats(ctx)
    cost = lts.cost_of(s["logs"])
    wins = sum(1 for c in s["closed"] if c["status"] == "won")
    if not cost and not wins:
        return None, []
    ev = [_ev("lead", w.lead_id, f"Lead #{w.lead_id}: {w.kind} {w.minutes} min, {w.travel_km:g} km - {w.labour_cost + w.travel_cost + w.other_cost:,.0f}")
          for w in s["logs"]]
    # spent and won nothing: the whole spend is the cost of the next win
    return round(cost / wins, 2) if wins else cost, ev


def cost_of_sale(ctx: Ctx):
    from app.crm_core import lead_tracking_service as lts

    s = _lead_stats(ctx)
    cost = lts.cost_of(s["logs"])
    booked = sum(o.monthly_price or 0 for o in _orders(ctx)) * 12
    if not cost:
        return (0.0, []) if booked else (None, [])
    ev = [_ev("lead", w.lead_id, f"Lead #{w.lead_id}: {w.labour_cost + w.travel_cost + w.other_cost:,.0f} on {w.kind}") for w in s["logs"]]
    return (round(100 * cost / booked, 2) if booked else 100.0), ev


def lead_cycle(ctx: Ctx):
    won = [c for c in _lead_stats(ctx)["closed"] if c["status"] == "won"]
    if not won:
        return None, []
    return round(sum(c["days"] for c in won) / len(won), 1), [_ev("lead", c["lead_id"], f"Lead #{c['lead_id']}: won in {c['days']:g} days") for c in won]


# ------------------------------------------------------------------ service desk & NOC

def _tickets(ctx: Ctx, resolved_in_period: bool = True) -> list[Any]:
    from app.models.assurance import TroubleTicket

    q = ctx.db.query(TroubleTicket).filter(TroubleTicket.tenant_id == ctx.tenant_id)
    if resolved_in_period:
        q = q.filter(TroubleTicket.status.in_(CLOSED_TICKET), TroubleTicket.updated_at >= ctx.start, TroubleTicket.updated_at < ctx.end)
    else:
        q = q.filter(TroubleTicket.created_at >= ctx.start, TroubleTicket.created_at < ctx.end)
    return _mine(ctx, q.all(), "ticket")


def _hours(t) -> float:
    return max(0.0, ((t.updated_at or t.created_at) - t.created_at).total_seconds() / 3600)


def sla_met(ctx: Ctx):
    from app.models.field_service import FsRequestDetail

    tickets = [t for t in _tickets(ctx) if t.status != "cancelled"]
    if not tickets:
        return None, []
    details = {d.ticket_id: d for d in ctx.db.query(FsRequestDetail).filter(FsRequestDetail.ticket_id.in_([t.id for t in tickets])).all()}
    met, ev = 0, []
    for t in tickets:
        d = details.get(t.id)
        if d is not None and d.committed_at is not None:
            ok = (d.closed_at or t.updated_at) <= d.committed_at
        else:
            ok = _hours(t) <= SLA_HOURS.get((t.severity or "medium").lower(), 24)
        met += ok
        ev.append(_ev("ticket", t.id, f"Ticket #{t.id}: {'met' if ok else 'breached'} ({_hours(t):.1f} h, {t.severity})"))
    return _pct(met, len(tickets)), ev


def mttr(ctx: Ctx):
    tickets = [t for t in _tickets(ctx) if t.status != "cancelled"]
    if not tickets:
        return None, []
    return round(sum(_hours(t) for t in tickets) / len(tickets), 1), [_ev("ticket", t.id, f"Ticket #{t.id}: {_hours(t):.1f} h") for t in tickets]


def repeat_faults(ctx: Ctx):
    from app.models.assurance import TroubleTicket

    tickets = [t for t in _tickets(ctx, resolved_in_period=False) if t.party_id]
    if not tickets:
        return None, []
    repeats = []
    for t in tickets:
        before = ctx.db.query(TroubleTicket.id).filter(TroubleTicket.tenant_id == ctx.tenant_id, TroubleTicket.party_id == t.party_id,
                                                       TroubleTicket.id != t.id, TroubleTicket.created_at < t.created_at,
                                                       TroubleTicket.created_at >= t.created_at - dt.timedelta(days=30)).first()
        if before is not None:
            repeats.append((t, before[0]))
    return _pct(len(repeats), len(tickets)), [_ev("ticket", t.id, f"Ticket #{t.id} repeats #{b} within 30 days") for t, b in repeats]


def fcr(ctx: Ctx):
    from app.models.assurance import WorkOrder

    tickets = [t for t in _tickets(ctx) if t.status != "cancelled"]
    if not tickets:
        return None, []
    dispatched = {w for (w,) in ctx.db.query(WorkOrder.ticket_id).filter(WorkOrder.ticket_id.in_([t.id for t in tickets])).all()}
    first = [t for t in tickets if t.id not in dispatched]
    return _pct(len(first), len(tickets)), [_ev("ticket", t.id, f"Ticket #{t.id}: {'resolved without a visit' if t.id not in dispatched else 'needed a visit'}")
                                            for t in tickets]


def csat(ctx: Ctx):
    from app.models.comms import CmSurvey

    tickets = _tickets(ctx)
    if not tickets:
        return None, []
    surveys = ctx.db.query(CmSurvey).filter(CmSurvey.tenant_id == ctx.tenant_id, CmSurvey.ticket_id.in_([t.id for t in tickets])).all()
    if not surveys:
        return None, []
    scores = [s.score if s.score else (s.overall or 0) * 20 for s in surveys]
    return round(sum(scores) / len(scores), 1), [_ev("ticket", s.ticket_id, f"Survey on ticket #{s.ticket_id}: {sc:.0f}") for s, sc in zip(surveys, scores)]


# ------------------------------------------------------------------ field service

def _jobs(ctx: Ctx) -> list[tuple[Any, Any]]:
    """(work order, field activity or None) of the engineer's jobs finished in the period."""
    from app.models.assurance import CompletionEvidence, Technician, TechnicianAssignment, WorkOrder
    from app.models.field_service import FsActivity

    if ctx.user_id is None:
        return []
    techs = [t for (t,) in ctx.db.query(Technician.id).filter(Technician.tenant_id == ctx.tenant_id, Technician.user_id == ctx.user_id).all()]
    if not techs:
        return []
    wos = (ctx.db.query(WorkOrder).join(TechnicianAssignment, TechnicianAssignment.work_order_id == WorkOrder.id)
           .filter(TechnicianAssignment.technician_id.in_(techs), WorkOrder.status.in_(("complete", "completed", "closed"))).all())
    acts = {a.work_order_id: a for a in ctx.db.query(FsActivity).filter(FsActivity.work_order_id.in_([w.id for w in wos] or [0])).all()}
    ev = {e.work_order_id: e for e in ctx.db.query(CompletionEvidence).filter(CompletionEvidence.work_order_id.in_([w.id for w in wos] or [0])).all()}
    out = []
    for w in wos:
        a = acts.get(w.id)
        done = (a.actual_end if a is not None and a.actual_end else None) or (ev[w.id].completed_at if w.id in ev else None) or w.updated_at
        if done is not None and ctx.start <= done < ctx.end:
            out.append((w, a))
    return out


def first_time_fix(ctx: Ctx):
    from app.models.assurance import WorkOrder

    jobs = [(w, a) for w, a in _jobs(ctx) if w.ticket_id]
    if not jobs:
        return None, []
    fixed, ev = 0, []
    for w, _a in jobs:
        again = ctx.db.query(WorkOrder.id).filter(WorkOrder.ticket_id == w.ticket_id, WorkOrder.id > w.id).first()
        fixed += again is None
        ev.append(_ev("work_order", w.id, f"Work order #{w.id} (ticket #{w.ticket_id}): {'fixed first time' if again is None else 'needed another visit'}"))
    return _pct(fixed, len(jobs)), ev


def on_time_arrival(ctx: Ctx):
    from app.crm_core import gis_service

    jobs = [(w, a) for w, a in _jobs(ctx) if a is not None and a.planned_start is not None]
    if not jobs:
        return None, []
    grace = dt.timedelta(minutes=float(ctx.params.get("grace_minutes", 15)))
    arrivals = gis_service.on_time_arrivals(ctx.db, ctx.tenant_id, [a.id for _, a in jobs])
    ok, ev = 0, []
    for w, a in jobs:
        arr = arrivals.get(a.id)
        good = bool(arr and arr["inside"] is not False and arr["at"] <= a.planned_start + grace)
        ok += good
        why = "no geo-fenced arrival" if not arr else "outside the site fence" if arr["inside"] is False else \
            ("on time" if good else f"late ({arr['at']:%H:%M} vs {a.planned_start:%H:%M})")
        ev.append(_ev("work_order", w.id, f"Job #{w.id}: {why}"))
    return _pct(ok, len(jobs)), ev


def install_turnaround(ctx: Ctx):
    from app.models.orders import Order

    jobs = [(w, a) for w, a in _jobs(ctx) if w.order_id and w.kind == "installation"]
    if not jobs:
        return None, []
    orders = {o.id: o for o in ctx.db.query(Order).filter(Order.id.in_({w.order_id for w, _ in jobs})).all()}
    hours = []
    for w, a in jobs:
        o = orders.get(w.order_id)
        end = (a.actual_end if a is not None and a.actual_end else None) or w.updated_at
        if o is not None and end is not None:
            hours.append(((end - o.created_at).total_seconds() / 3600, w))
    if not hours:
        return None, []
    return round(sum(h for h, _ in hours) / len(hours), 1), [_ev("work_order", w.id, f"Installation #{w.id}: {h:.0f} h from order") for h, w in hours]


def material_accuracy(ctx: Ctx):
    from app.models.materials import MmReservation

    jobs = [w for w, _ in _jobs(ctx) if w.order_id]
    if not jobs:
        return None, []
    res = ctx.db.query(MmReservation).filter(MmReservation.tenant_id == ctx.tenant_id,
                                              MmReservation.order_id.in_({w.order_id for w in jobs}), MmReservation.issued_qty > 0).all()
    issued = sum(r.issued_qty for r in res)
    if not issued:
        return None, []
    consumed = sum(min(r.consumed_qty, r.issued_qty) for r in res)
    return _pct(consumed, issued), [_ev("order", r.order_id, f"Order #{r.order_id}: issued {r.issued_qty:g}, installed {r.consumed_qty:g}") for r in res]


def signoff(ctx: Ctx):
    from app.models.assurance import CompletionEvidence

    jobs = _jobs(ctx)
    if not jobs:
        return None, []
    ev = {e.work_order_id: e for e in ctx.db.query(CompletionEvidence).filter(CompletionEvidence.work_order_id.in_([w.id for w, _ in jobs])).all()}
    signed = [w for w, _ in jobs if w.id in ev and (ev[w.id].signature or "").strip()]
    return _pct(len(signed), len(jobs)), [_ev("work_order", w.id, f"Job #{w.id}: {'signed' if w in signed else 'no customer signature'}") for w, _ in jobs]


# ------------------------------------------------------------------ the catalogue

KPIS: dict[str, Kpi] = {k.key: k for k in (
    Kpi("booking", "Order booking (MRC) vs target", "sales", "money", "high", 500000, booking,
        "Monthly charges of the orders the payee owns, booked in the period", additive=True),
    Kpi("collections", "Collections within terms", "sales", "pct", "high", 95, collections,
        "Invoices of the payee's customers due in the period, paid in full without a late fee"),
    Kpi("discount_leakage", "Discount leakage vs authority", "sales", "pct", "low", 1, discount_leakage,
        "Average discount given above the payee's authority (params.authority_pct, default 10%) - percentage points"),
    Kpi("new_logos", "New logos", "sales", "count", "high", 2, new_logos, "Customers whose first order the payee booked", additive=True),
    Kpi("win_rate", "Win rate", "sales", "pct", "high", 30, win_rate, "Opportunities won of those closed in the period"),
    Kpi("quote_to_order", "Quote-to-order cycle time", "sales", "days", "low", 10, quote_to_order, "Days from quote to order"),
    Kpi("lead_conversion", "Lead-to-win conversion", "sales", "pct", "high", 25, lead_conversion,
        "Of the leads the payee owned when they closed in the period (won, lost or rejected), how many were won"),
    Kpi("lead_cost_per_win", "Cost per won lead", "sales", "money", "low", 25000, lead_cost_per_win,
        "The payee's lead costs logged in the period (time x hourly cost + travel km x rate + expenses) per lead won - "
        "all of it when nothing was won"),
    Kpi("cost_of_sale", "Cost of sale vs booking", "sales", "pct", "low", 5, cost_of_sale,
        "The payee's lead costs in the period as a % of the first year's revenue they booked (MRC x 12); 100% when they spent and booked nothing"),
    Kpi("lead_cycle", "Lead-to-win cycle time", "sales", "days", "low", 45, lead_cycle, "Average days from lead to won, for leads won in the period"),
    Kpi("sla_met", "SLA met - response and restore", "service", "pct", "high", 95, sla_met,
        "Tickets resolved by the committed time (or within the hours for their severity)"),
    Kpi("mttr", "Mean time to restore", "service", "hours", "low", 8, mttr, "Average hours from logged to resolved"),
    Kpi("repeat_faults", "Repeat faults within 30 days", "service", "pct", "low", 5, repeat_faults,
        "Tickets for a customer who had another within the 30 days before"),
    Kpi("fcr", "First-contact resolution", "service", "pct", "high", 70, fcr, "Tickets resolved without a field visit"),
    Kpi("csat", "Customer satisfaction (CSAT)", "service", "score", "high", 85, csat, "Survey score (0-100) on the payee's tickets"),
    Kpi("first_time_fix", "First-time fix", "field", "pct", "high", 85, first_time_fix, "Fault visits that needed no second visit"),
    Kpi("on_time_arrival", "On-time arrival (geo-fenced)", "field", "pct", "high", 90, on_time_arrival,
        "Jobs where the phone stamped arrival inside the site fence by the planned start (+ params.grace_minutes, default 15)"),
    Kpi("install_turnaround", "Installation turnaround", "field", "hours", "low", 72, install_turnaround, "Hours from order to installation done"),
    Kpi("material_accuracy", "Material accuracy - issued vs installed", "field", "pct", "high", 98, material_accuracy,
        "Of the materials issued for the engineer's orders, how much was installed"),
    Kpi("signoff", "Customer sign-off", "field", "pct", "high", 95, signoff, "Jobs closed with the customer's signature"),
    # partners and vendors - captured from their reports (record a measure) until a feed brings them in
    Kpi("order_to_install_days", "Order-to-install time", "partner", "days", "low", 7, None, "Days from order to installed (partner's orders)"),
    Kpi("first_time_right", "First-time-right", "partner", "pct", "high", 90, None, "Orders installed with no rework"),
    Kpi("doa_rate", "DOA rate", "vendor", "pct", "low", 1, None, "Units dead on arrival"),
    Kpi("repair_turnaround_days", "Repair turnaround", "vendor", "days", "low", 10, None, "Days a repair takes"),
    Kpi("sla_penalties", "SLA penalties", "vendor", "count", "low", 1, None, "SLA penalties incurred in the period"),
)}


def catalogue() -> list[dict[str, Any]]:
    return [{"key": k.key, "label": k.label, "family": k.family, "unit": k.unit, "better": k.better, "target": k.target,
             "computed": k.compute is not None, "help": k.help} for k in KPIS.values()]


# what each family is measured on out of the box (the deck's example weights) - a scheme sets its own
DEFAULT_KPIS: dict[str, list[tuple[str, float]]] = {
    "sales": [("booking", 30), ("collections", 10), ("discount_leakage", 10), ("new_logos", 10), ("win_rate", 5), ("quote_to_order", 5),
              ("lead_conversion", 10), ("lead_cost_per_win", 5), ("cost_of_sale", 10), ("lead_cycle", 5)],
    "service": [("sla_met", 35), ("mttr", 25), ("repeat_faults", 15), ("fcr", 15), ("csat", 10)],
    "field": [("first_time_fix", 30), ("on_time_arrival", 20), ("install_turnaround", 20), ("material_accuracy", 15), ("signoff", 15)],
    "partner": [("order_to_install_days", 40), ("first_time_right", 40), ("sla_penalties", 20)],
    "vendor": [("doa_rate", 35), ("repair_turnaround_days", 35), ("sla_penalties", 30)],
}
