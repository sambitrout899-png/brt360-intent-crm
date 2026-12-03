"""Home dashboards by role: a customer-service agent lands on tickets, SLAs and
outages, a field / delivery team on jobs and fallout, finance on billing and
collections, IT on intents, integrations and sign-ins - not on the sales
dashboard (crm_core/dashboard_service.py, which stays the "sales" one).

Which one a user lands on (home()):
1. a role of theirs that names it (Admin -> Roles & access -> Home dashboard);
2. otherwise the names of their roles, then their position, then its department
   ("Customer Service Agent", "Billing Ops", "IT Support", "Installer Engineer" ...);
3. otherwise the pages they have (Sales Pipeline -> sales, Service Management or
   the CSR Desk -> service, Field Service -> field); admins and the rest: sales.
They may open only the dashboards their roles grant (one per role); administrators every one.

Every dashboard has the same shape so one page draws them all: KPIs with their
trend, "what stands out", charts (trend / breakdown), what needs attention (with
the records and the action to take), a table and the actions of that desk.
Figures are over the records the caller may see, as everywhere else.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import Counter
from typing import Any

from sqlalchemy.orm import Session

from app.crm_core import access_service
from app.crm_core.access_service import DASHBOARDS, Access
from app.models.auth import User, UserRole
from app.models.org import Department
from app.timeutils import utcnow

KINDS = tuple(DASHBOARDS)

# Words in a role / position / department name that say which desk it is, checked in this order
# (so "Billing Support" is finance, "Sales Operations" sales and "Service Delivery" field, before the plain "service").
KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("finance", ("finance", "billing", "collection", "credit", "receivable", "accounts", "accountant", "revenue assurance", "treasury", "cfo", "payment")),
    ("it", (r"\bit\b", "information technology", "platform", "system admin", "sysadmin", "integration", "devops", "developer", "technology", "security")),
    ("sales", ("sales", "account manager", "business development", "partner", "marketing", "commercial", "key account")),
    ("field", ("field", "engineer", "installer", "technician", "network team", r"\bnoc\b", "fulfil", "delivery", "provisioning", "installation", "operations")),
    ("service", ("service", "support", "care", r"\bcsr\b", "contact cent", "call cent", "helpdesk", "help desk", "complaint", "assurance", "retention")),
)
DONE_TICKET = ("resolved", "closed", "cancelled")
DONE_OUTAGE = ("resolved", "closed", "cancelled", "completed")


def _kind_of(name: str) -> str | None:
    text = f" {(name or '').lower()} "
    for kind, words in KEYWORDS:
        if any(re.search(w, text) for w in words):
            return kind
    return None


PAGE_HINTS = (("sales", "pipeline"), ("service", "tickets"), ("service", "csr"), ("field", "field"))


def _from_pages(pages) -> str | None:
    return next((kind for kind, page in PAGE_HINTS if page in pages), None)


def _role_kind(role) -> tuple[str | None, int, str]:
    """The one dashboard a role grants, how sure (0 set on it, 1 its name, 3 its pages) and why."""
    if (role.dashboard or "") in DASHBOARDS:
        return role.dashboard, 0, f"set on your role {role.name}"
    if kind := _kind_of(role.name):
        return kind, 1, f"from your role {role.name}"
    if kind := _from_pages(access_service.role_pages(role.pages)):
        return kind, 3, f"from the pages of your role {role.name}"
    return None, 9, ""


def home(db: Session, access: Access) -> dict[str, Any]:
    """The dashboard this user lands on, why, and the others they may open.

    Each role grants exactly one dashboard - the one set on it, else the one its name says, else its pages' - and a user
    may open only those (plus the one their position or department says). The pages a role happens to include don't
    widen it: a Customer Service role with Orders & Billing still sees only the service dashboard. Administrators may
    open every one."""
    user = access.user
    granted = sorted((r for r in (_role_kind(role) for role in access_service.user_roles(db, user)) if r[0]), key=lambda r: r[1])
    candidates = list(granted)
    position = access.active_position
    if position is not None:
        if kind := _kind_of(position.name):
            candidates.append((kind, 2, f"from your position {position.name}"))
        elif position.department_id and (dept := db.get(Department, position.department_id)) is not None and (kind := _kind_of(dept.name)):
            candidates.append((kind, 2, f"from your department {dept.name}"))
    if not granted and user.role != UserRole.admin and (kind := _from_pages(access.pages)):
        candidates.append((kind, 4, "from the pages you work in"))
    candidates.sort(key=lambda r: r[1])
    default, _, why = candidates[0] if candidates else ("sales", 9, "the standard dashboard")
    if user.role == UserRole.admin:
        available = list(KINDS)
    else:
        mine = {default} | {k for k, _, _ in granted}
        available = [k for k in KINDS if k in mine]
    return {"default": default, "why": why, "user_id": user.id,
            "available": [{"key": k, "label": DASHBOARDS[k][0], "description": DASHBOARDS[k][1]} for k in available]}


def allowed(db: Session, access: Access, kind: str) -> bool:
    return kind in {d["key"] for d in home(db, access)["available"]}


# ---------------------------------------------------------------- building blocks


def _pct(new: float, old: float) -> float | None:
    if not old:
        return None if not new else 100.0
    return round((new - old) / old * 100, 1)


def _days(a: dt.datetime | None, b: dt.datetime | None) -> float | None:
    return round((b - a).total_seconds() / 86400, 1) if a and b else None


def _kpi(key: str, label: str, value: float | None, fmt: str = "count", delta: float | None = None, hint: str = "",
         lower_is_better: bool = False, delta_points: bool = False) -> dict[str, Any]:
    return {"key": key, "label": label, "value": value, "format": fmt, "delta": delta, "hint": hint,
            "lower_is_better": lower_is_better, "delta_points": delta_points}


def _daily(days: int, now: dt.datetime, series: dict[str, list[dt.datetime | None]]) -> list[dict[str, Any]]:
    """A point per day (at most 30) with a count per series."""
    span = min(days, 30)
    keys = [(now - dt.timedelta(days=i)).strftime("%Y-%m-%d") for i in range(span - 1, -1, -1)]
    counts = {name: Counter(t.strftime("%Y-%m-%d") for t in stamps if t is not None) for name, stamps in series.items()}
    return [{"label": k[5:], **{name: counts[name][k] for name in series}} for k in keys]


def _monthly(now: dt.datetime, series: dict[str, list[tuple[dt.datetime | dt.date | None, float]]]) -> list[dict[str, Any]]:
    """Six months, a sum per series."""
    months = []
    m = now.replace(day=1)
    for _ in range(6):
        months.append((m.year, m.month))
        m = (m - dt.timedelta(days=1)).replace(day=1)
    months.reverse()
    out = []
    for y, mo in months:
        row: dict[str, Any] = {"label": dt.date(y, mo, 1).strftime("%b")}
        for name, rows in series.items():
            row[name] = round(sum(v for t, v in rows if t is not None and t.year == y and t.month == mo), 2)
        out.append(row)
    return out


def _breakdown(counter: Counter, top: int = 8, label=lambda k: str(k).replace("_", " ").capitalize()) -> list[dict[str, Any]]:
    total = sum(counter.values()) or 1
    return [{"name": label(k) if k else "Other", "value": round(v, 2), "share": round(v / total * 100, 1)} for k, v in counter.most_common(top) if v]


def _attention(title: str, rows: list, severity: str, label, *, entity_type: str = "", record_id=lambda r: r.id, age=None,
               intent: str | None = None, page: str | None = None, now: dt.datetime | None = None) -> dict[str, Any] | None:
    if not rows:
        return None
    return {"title": title, "count": len(rows), "severity": severity, "entity_type": entity_type, "intent": intent, "page": page,
            "records": [{"id": record_id(r), "label": label(r), "age_days": _days(age(r), now) if age and now else None} for r in rows[:6]]}


def _finish(kind: str, days: int, now: dt.datetime, access: Access, *, kpis, insights, charts, attention, table=None, actions=()) -> dict[str, Any]:
    rank = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    attention = sorted((a for a in attention if a), key=lambda a: (rank[a["severity"]], -a["count"]))
    if not insights:
        insights = [{"tone": "info", "text": "Not much here yet - this page fills in as the work comes through."}]
    return {"kind": kind, "title": DASHBOARDS[kind][0], "subtitle": DASHBOARDS[kind][1], "period_days": days, "as_of": now,
            "scope": access.scope, "kpis": kpis, "insights": insights[:6], "charts": charts, "attention": attention,
            "table": table, "actions": [{"code": c, "label": lbl} for c, lbl in actions]}


def _visible_party(db: Session, access: Access):
    ids = access_service.visible_ids(db, access, "party")
    return (lambda party_id: True) if ids is None else (lambda party_id: party_id is None or party_id in ids)


# ---------------------------------------------------------------- customer service


def service(db: Session, tenant_id: int, access: Access, days: int) -> dict[str, Any]:
    from app.models.assurance import TroubleTicket
    from app.models.comms import CmTicketDetail
    from app.models.csr import CsrInteraction
    from app.models.sla import SlaClock, SlaClockStatus
    from app.models.svcops import SoOutage

    now = utcnow()
    start, prev_start = now - dt.timedelta(days=days), now - dt.timedelta(days=2 * days)
    sees = _visible_party(db, access)
    tickets = [t for t in db.query(TroubleTicket).filter(TroubleTicket.tenant_id == tenant_id).all() if sees(t.party_id)]
    details = {d.ticket_id: d for d in db.query(CmTicketDetail).filter(CmTicketDetail.tenant_id == tenant_id)}
    open_t = [t for t in tickets if t.status not in DONE_TICKET]
    urgent = [t for t in open_t if t.severity in ("critical", "high")]

    def closed_at(t) -> dt.datetime | None:
        d = details.get(t.id)
        return (d.closed_at if d and d.closed_at else t.updated_at) if t.status in DONE_TICKET else None

    opened = [t for t in tickets if t.created_at >= start]
    opened_prev = [t for t in tickets if prev_start <= t.created_at < start]
    resolved = [t for t in tickets if (c := closed_at(t)) is not None and c >= start]
    hours = [(closed_at(t) - t.created_at).total_seconds() / 3600 for t in resolved if closed_at(t) and closed_at(t) >= t.created_at]
    resolved_prev = [t for t in tickets if (c := closed_at(t)) is not None and prev_start <= c < start]
    hours_prev = [(closed_at(t) - t.created_at).total_seconds() / 3600 for t in resolved_prev if closed_at(t) >= t.created_at]
    mttr = round(sum(hours) / len(hours), 1) if hours else None
    mttr_prev = round(sum(hours_prev) / len(hours_prev), 1) if hours_prev else None
    reopened = [t for t in tickets if (d := details.get(t.id)) is not None and d.reopened_count and t.updated_at >= start]

    ticket_ids = {t.id for t in tickets}
    clocks = [c for c in db.query(SlaClock).filter(SlaClock.tenant_id == tenant_id, SlaClock.entity_type.like("%ticket%"))
              if c.entity_id in ticket_ids]
    met = sum(1 for c in clocks if c.status == SlaClockStatus.completed and c.resolved_at and c.resolved_at >= start)
    breached = [c for c in clocks if c.status == SlaClockStatus.breached and (c.resolved_at or c.deadline) >= start]
    running = [c for c in clocks if c.status == SlaClockStatus.running]
    late = [c for c in running if c.deadline < now]
    at_risk = [c for c in running if now <= c.deadline < now + dt.timedelta(hours=4)]
    sla_met = round(met / (met + len(breached)) * 100, 1) if (met + len(breached)) else None

    contacts_q = db.query(CsrInteraction).filter(CsrInteraction.tenant_id == tenant_id, CsrInteraction.started_at >= prev_start)
    if access.scope == "own" and not access.unrestricted:
        contacts_q = contacts_q.filter(CsrInteraction.user_id == access.user.id)
    contacts = [c for c in contacts_q.all() if sees(c.party_id)]
    period_contacts = [c for c in contacts if c.started_at >= start]
    prev_contacts = [c for c in contacts if c.started_at < start]
    wrapped = [c for c in period_contacts if c.status == "closed" and c.wrap_code]
    fcr = round(sum(1 for c in wrapped if c.wrap_code in ("resolved", "order_placed")) / len(wrapped) * 100, 1) if wrapped else None
    follow_ups = [c for c in contacts if c.wrap_code in ("follow_up", "callback") or (c.status == "open" and _days(c.started_at, now) >= 1)]

    outages = db.query(SoOutage).filter(SoOutage.tenant_id == tenant_id).all()
    down = [o for o in outages if o.kind != "planned" and o.status not in DONE_OUTAGE]
    planned = [o for o in outages if o.kind == "planned" and o.status not in DONE_OUTAGE]
    affected = sum(o.customers or 0 for o in down)

    kpis = [
        _kpi("open_tickets", "Open tickets", len(open_t), delta=_pct(len(opened), len(opened_prev)), lower_is_better=True,
             hint=f"{len(opened)} opened · {len(resolved)} resolved ({days} days)"),
        _kpi("urgent", "Critical & high open", len(urgent), lower_is_better=True,
             hint=f"{sum(1 for t in urgent if t.severity == 'critical')} critical"),
        _kpi("sla", "Tickets within SLA", sla_met, "pct", hint=f"{len(breached)} breached · {len(late) + len(at_risk)} late or at risk"),
        _kpi("mttr", "Time to resolve", mttr, "hours", delta=_pct(mttr or 0, mttr_prev or 0) if mttr and mttr_prev else None,
             lower_is_better=True, hint=f"average over {len(hours)} tickets" if hours else "nothing resolved yet"),
        _kpi("fcr", "Resolved on first contact", fcr, "pct", hint=f"{len(wrapped)} contacts wrapped up"),
        _kpi("contacts", f"Customer contacts ({days} days)", len(period_contacts), delta=_pct(len(period_contacts), len(prev_contacts)),
             hint=f"{sum(1 for c in period_contacts if c.verified)} verified callers"),
        _kpi("outages", "Network incidents now", len(down), lower_is_better=True,
             hint=f"{affected} customers affected · {len(planned)} maintenance planned"),
        _kpi("reopened", f"Reopened ({days} days)", len(reopened), lower_is_better=True, hint="tickets the customer came back on"),
    ]

    insights = []
    if down:
        insights.append({"tone": "bad", "text": f"{len(down)} network incident{'s are' if len(down) > 1 else ' is'} live, affecting {affected} "
                                                f"customers - expect calls about {', '.join(sorted({o.service_types or 'service' for o in down}))[:80]}."})
    if late:
        insights.append({"tone": "bad", "text": f"{len(late)} ticket{'s have' if len(late) > 1 else ' has'} passed the SLA deadline and "
                                                f"{len(at_risk)} more will within 4 hours."})
    elif at_risk:
        insights.append({"tone": "warn", "text": f"{len(at_risk)} ticket{'s' if len(at_risk) > 1 else ''} will breach the SLA within 4 hours."})
    if sla_met is not None:
        insights.append({"tone": "good" if sla_met >= 90 else "warn", "text": f"{sla_met:g}% of tickets were handled within SLA over {days} days."})
    reasons = Counter(c.reason for c in period_contacts)
    if reasons:
        top, n = reasons.most_common(1)[0]
        insights.append({"tone": "info", "text": f"Most customers got in touch about {top.replace('_', ' ')} ({n} of {len(period_contacts)})."})
    cats = Counter(t.category for t in open_t)
    if cats:
        top, n = cats.most_common(1)[0]
        insights.append({"tone": "info", "text": f"Biggest share of the open queue: {top or 'uncategorised'} ({n} of {len(open_t)})."})
    if fcr is not None:
        insights.append({"tone": "good" if fcr >= 70 else "warn", "text": f"{fcr:g}% of contacts were settled on the first call."})

    charts = [
        {"type": "trend", "key": "tickets", "title": "Tickets opened and resolved", "sub": "Per day", "span": 2,
         "series": [{"key": "opened", "label": "opened", "tone": "warn"}, {"key": "resolved", "label": "resolved", "tone": "good"}],
         "points": _daily(days, now, {"opened": [t.created_at for t in opened], "resolved": [closed_at(t) for t in resolved]})},
        {"type": "breakdown", "title": "Why customers get in touch", "sub": f"Contacts, {days} days", "items": _breakdown(reasons)},
        {"type": "breakdown", "title": "Open tickets by type", "sub": "What the queue is about", "items": _breakdown(cats)},
        {"type": "breakdown", "title": "Open tickets by severity", "items": _breakdown(Counter(t.severity for t in open_t))},
        {"type": "breakdown", "title": "Channels", "sub": f"How they reached us, {days} days", "items": _breakdown(Counter(c.channel for c in period_contacts))},
    ]
    by_id = {t.id: t for t in tickets}

    def tlabel(t) -> str:
        d = details.get(t.id)
        return f"{d.ticket_number if d and d.ticket_number else f'#{t.id}'} {t.severity} · {(t.description or t.category or '')[:45]}"

    old = sorted((t for t in open_t if _days(t.created_at, now) >= 3), key=lambda t: t.created_at)
    attention = [
        _attention("Critical / high tickets open", sorted(urgent, key=lambda t: t.created_at), "critical", tlabel, age=lambda t: t.created_at,
                   page="tickets", intent="INT-11", entity_type="ticket", now=now),
        _attention("Past the SLA deadline", [by_id[c.entity_id] for c in sorted(late, key=lambda c: c.deadline)], "critical", tlabel,
                   age=lambda t: t.created_at, page="tickets", intent="INT-96", entity_type="ticket", now=now),
        _attention("Will breach the SLA within 4 hours", [by_id[c.entity_id] for c in sorted(at_risk, key=lambda c: c.deadline)], "high", tlabel,
                   age=lambda t: t.created_at, page="tickets", intent="INT-96", entity_type="ticket", now=now),
        _attention("Network incidents in progress", down, "high", lambda o: f"{o.number} {o.title[:50]} · {o.customers} customers",
                   age=lambda o: o.detected_at or o.created_at, page="tickets", intent="INT-178", entity_type="outage", now=now),
        _attention("Tickets open more than 3 days", old, "medium", tlabel, age=lambda t: t.created_at, page="tickets", entity_type="ticket", now=now),
        _attention("Customers waiting for a call back", sorted(follow_ups, key=lambda c: c.started_at), "medium",
                   lambda c: f"{c.caller_name or 'Customer'} · {c.reason.replace('_', ' ')}", record_id=lambda c: c.party_id,
                   age=lambda c: c.started_at, entity_type="party", page="csr", now=now),
    ]
    table = {"title": "Network incidents and maintenance", "sub": "What customers may call about", "page": "tickets",
             "columns": ["Number", "What", "Status", "Customers", "Back by"],
             "rows": [{"cells": [o.number, o.title or o.cause or o.region, o.status.replace("_", " "), o.customers,
                                 (o.eta or o.ends_at).strftime("%d %b %H:%M") if (o.eta or o.ends_at) else "—"]}
                      for o in sorted(down + planned, key=lambda o: (o.kind == "planned", o.starts_at or o.created_at))[:8]],
             "empty": "No incidents or maintenance - all quiet on the network."}
    return _finish("service", days, now, access, kpis=kpis, insights=insights, charts=charts, attention=attention, table=table,
                   actions=[("INT-10", "Log a complaint"), ("INT-11", "Diagnose a ticket"), ("INT-96", "Resolve a ticket"),
                            ("INT-12", "Send a technician"), ("INT-99", "Find a solution"), ("INT-95", "Link tickets to a parent"),
                            ("INT-176", "Report an outage"), ("INT-179", "Notify affected customers"), ("INT-97", "Record a survey")])


# ---------------------------------------------------------------- field & delivery


def field(db: Session, tenant_id: int, access: Access, days: int) -> dict[str, Any]:
    from app.models.assurance import TroubleTicket, WorkOrder
    from app.models.fulfillment_orders import FulfillmentOrder, FulfillmentTask
    from app.models.orders import Order, OrderStatus
    from app.models.revision import OPEN_STATUSES, DealRevision

    now = utcnow()
    start, prev_start = now - dt.timedelta(days=days), now - dt.timedelta(days=2 * days)
    orders = access_service.apply(db.query(Order).filter(Order.tenant_id == tenant_id), Order, db, access, "order").all()
    order_ids = {o.id for o in orders}
    sees = _visible_party(db, access)
    ticket_ids = {t.id for t in db.query(TroubleTicket).filter(TroubleTicket.tenant_id == tenant_id) if sees(t.party_id)}
    jobs = [w for w in db.query(WorkOrder).filter(WorkOrder.tenant_id == tenant_id)
            if (w.order_id in order_ids) or (w.ticket_id in ticket_ids) or (w.order_id is None and w.ticket_id is None)]
    open_jobs = [w for w in jobs if w.status not in ("complete", "cancelled")]
    done = [w for w in jobs if w.status == "complete" and w.updated_at >= start]
    done_prev = [w for w in jobs if w.status == "complete" and prev_start <= w.updated_at < start]
    install_days = [d for w in done if w.kind == "installation" and (d := _days(w.created_at, w.updated_at)) is not None]
    in_flight = [o for o in orders if o.status in (OrderStatus.created, OrderStatus.activating)]
    went_live = [o for o in orders if o.status in (OrderStatus.active, OrderStatus.completed, OrderStatus.changed) and o.updated_at >= start]
    went_live_prev = [o for o in orders if o.status in (OrderStatus.active, OrderStatus.completed, OrderStatus.changed) and prev_start <= o.updated_at < start]
    fos = {f.id: f for f in db.query(FulfillmentOrder).filter(FulfillmentOrder.tenant_id == tenant_id) if f.crm_order_id in order_ids}
    tasks = [t for t in db.query(FulfillmentTask).filter(FulfillmentTask.tenant_id == tenant_id, FulfillmentTask.fulfillment_order_id.in_(list(fos) or [0]))]
    fallout = [t for t in tasks if t.status in ("fallout", "failed")]
    waiting = [t for t in tasks if t.status in ("waiting", "in_progress")]
    revisions = [r for r in db.query(DealRevision).filter(DealRevision.tenant_id == tenant_id, DealRevision.status.in_(OPEN_STATUSES))
                 if r.order_id in order_ids]
    status_counts = Counter(w.status for w in open_jobs)

    kpis = [
        _kpi("open_jobs", "Open field jobs", len(open_jobs), lower_is_better=True,
             hint=" · ".join(f"{n} {s.replace('_', ' ')}" for s, n in status_counts.most_common(3)) or "none"),
        _kpi("done", f"Jobs completed ({days} days)", len(done), delta=_pct(len(done), len(done_prev)),
             hint=f"{sum(1 for w in done if w.kind == 'installation')} installations"),
        _kpi("install_days", "Installation time", round(sum(install_days) / len(install_days), 1) if install_days else None, "days",
             lower_is_better=True, hint=f"order to installed, {len(install_days)} jobs" if install_days else "no installations yet"),
        _kpi("in_flight", "Orders in delivery", len(in_flight), hint=f"{sum(1 for o in in_flight if _days(o.created_at, now) >= 7)} older than a week"),
        _kpi("went_live", f"Went live ({days} days)", len(went_live), delta=_pct(len(went_live), len(went_live_prev)), hint="orders activated"),
        _kpi("fallout", "Fallout to fix", len(fallout), lower_is_better=True, hint=f"{len(waiting)} steps waiting on a system or the field"),
        _kpi("changes", "Changes in flight", len(revisions), hint="found on site or asked for - waiting to be settled"),
        _kpi("on_site", "Engineers on the way / on site", sum(1 for w in open_jobs if w.status in ("en_route", "on_site"))),
    ]
    insights = []
    if fallout:
        fn = Counter(t.label or t.function for t in fallout).most_common(1)[0]
        insights.append({"tone": "bad", "text": f"{len(fallout)} fulfilment step{'s have' if len(fallout) > 1 else ' has'} fallen out - most at '{fn[0]}' ({fn[1]})."})
    stale = [w for w in open_jobs if _days(w.created_at, now) >= 3]
    if stale:
        insights.append({"tone": "warn", "text": f"{len(stale)} field job{'s are' if len(stale) > 1 else ' is'} open for more than 3 days."})
    if install_days:
        avg = sum(install_days) / len(install_days)
        insights.append({"tone": "good" if avg <= 7 else "warn", "text": f"An installation takes {avg:.1f} days on average from the job being raised."})
    if revisions:
        insights.append({"tone": "info", "text": f"{len(revisions)} change{'s are' if len(revisions) > 1 else ' is'} in flight on orders - the installation waits only where the price changes."})
    if went_live:
        insights.append({"tone": "good", "text": f"{len(went_live)} order{'s' if len(went_live) > 1 else ''} went live in the last {days} days."})

    charts = [
        {"type": "trend", "key": "jobs", "title": "Field jobs raised and completed", "sub": "Per day", "span": 2,
         "series": [{"key": "raised", "label": "raised", "tone": "info"}, {"key": "completed", "label": "completed", "tone": "good"}],
         "points": _daily(days, now, {"raised": [w.created_at for w in jobs if w.created_at >= start], "completed": [w.updated_at for w in done]})},
        {"type": "breakdown", "title": "Open jobs by type", "items": _breakdown(Counter(w.kind for w in open_jobs))},
        {"type": "breakdown", "title": "Open jobs by status", "items": _breakdown(status_counts)},
        {"type": "breakdown", "title": "Where orders are waiting", "sub": "Fulfilment steps in progress", "items": _breakdown(Counter(t.label or t.function for t in waiting))},
    ]
    attention = [
        _attention("Fulfilment fallout", sorted(fallout, key=lambda t: t.started_at or now), "critical",
                   lambda t: f"{fos[t.fulfillment_order_id].number} · {t.label or t.function}", record_id=lambda t: fos[t.fulfillment_order_id].crm_order_id,
                   age=lambda t: t.started_at, entity_type="order", intent="INT-118", now=now),
        _attention("Field jobs open more than 3 days", sorted(stale, key=lambda w: w.created_at), "high",
                   lambda w: f"WO-{w.id} {w.kind.replace('_', ' ')} · {w.status.replace('_', ' ')}", record_id=lambda w: w.order_id or 0,
                   age=lambda w: w.created_at, entity_type="order", page="field", now=now),
        _attention("Orders not live after a week", sorted((o for o in in_flight if _days(o.created_at, now) >= 7), key=lambda o: o.created_at), "high",
                   lambda o: f"Order #{o.id} · {o.status.value}", age=lambda o: o.created_at, entity_type="order", intent="INT-117", now=now),
        _attention("Changes in flight to settle", revisions, "medium", lambda r: f"{r.number} · {r.status} · order #{r.order_id}",
                   record_id=lambda r: r.order_id, age=lambda r: r.created_at, entity_type="order", now=now),
    ]
    table = {"title": "Open field jobs", "sub": "Oldest first", "page": "field",
             "columns": ["Job", "Type", "For", "Status", "Window", "Age"],
             "rows": [{"cells": [f"WO-{w.id}", w.kind.replace("_", " "), f"Order #{w.order_id}" if w.order_id else f"Ticket #{w.ticket_id}" if w.ticket_id else "—",
                                 w.status.replace("_", " "), w.scheduled_window or "—", f"{_days(w.created_at, now):g} d"],
                       "entity_type": "order" if w.order_id else "", "id": w.order_id}
                      for w in sorted(open_jobs, key=lambda w: w.created_at)[:10]],
             "empty": "No open field jobs."}
    return _finish("field", days, now, access, kpis=kpis, insights=insights, charts=charts, attention=attention, table=table,
                   actions=[("INT-12", "Send a technician"), ("INT-26", "Complete installation"), ("INT-117", "Send an order to Fulfillment"),
                            ("INT-118", "Resolve a fallout"), ("INT-108", "Confirm fulfilment"), ("INT-180", "Change an order in flight")])


# ---------------------------------------------------------------- finance


def finance(db: Session, tenant_id: int, access: Access, days: int) -> dict[str, Any]:
    from app.models.comms import CmAdjustmentRequest, CmCreditAlert, CmFraudAlert, CmInvoice, CmPayment, CmPaymentArrangement
    from app.models.crm import Party

    now = utcnow()
    today = now.date()
    start, prev_start = now - dt.timedelta(days=days), now - dt.timedelta(days=2 * days)
    sees = _visible_party(db, access)
    names = {p.id: p.name for p in db.query(Party.id, Party.name).filter(Party.tenant_id == tenant_id)}
    invoices = [i for i in db.query(CmInvoice).filter(CmInvoice.tenant_id == tenant_id).all() if sees(i.party_id)]
    payments = [p for p in db.query(CmPayment).filter(CmPayment.tenant_id == tenant_id).all() if sees(p.party_id)]

    def owed(i) -> float:
        return 0.0 if i.status in ("paid", "written_off") else max(0.0, (i.total or 0) - (i.paid or 0) - (i.credited or 0))

    billed = [i for i in invoices if i.issue_date >= start.date()]
    billed_prev = [i for i in invoices if prev_start.date() <= i.issue_date < start.date()]
    posted = [p for p in payments if p.status == "posted"]
    collected = [p for p in posted if p.received_at >= start]
    collected_prev = [p for p in posted if prev_start <= p.received_at < start]
    failed_pay = [p for p in payments if p.status == "failed" and p.received_at >= start]
    billed_sum, collected_sum = sum(i.total for i in billed), sum(p.amount for p in collected)
    outstanding = [i for i in invoices if owed(i) > 0.005]
    overdue = [i for i in outstanding if i.due_date < today]
    out_sum, overdue_sum = sum(owed(i) for i in outstanding), sum(owed(i) for i in overdue)
    dso = round(out_sum / (billed_sum / days), 1) if billed_sum else None
    adjustments = [a for a in db.query(CmAdjustmentRequest).filter(CmAdjustmentRequest.tenant_id == tenant_id).all() if sees(a.party_id)]
    credited = sum(a.approved_amount for a in adjustments if a.adjustment_type == "credit" and a.status in ("posted", "partially_posted")
                   and (a.approved_at or a.created_at) >= start)
    waiting_adj = [a for a in adjustments if a.status in ("submitted", "pending_approval")]
    credit_alerts = [c for c in db.query(CmCreditAlert).filter(CmCreditAlert.tenant_id == tenant_id, CmCreditAlert.status.in_(("open", "pending"))) if sees(c.party_id)]
    fraud = [f for f in db.query(CmFraudAlert).filter(CmFraudAlert.tenant_id == tenant_id, CmFraudAlert.status.in_(("open", "investigating"))) if sees(f.party_id)]
    arrangements = [a for a in db.query(CmPaymentArrangement).filter(CmPaymentArrangement.tenant_id == tenant_id).all() if sees(a.party_id)]
    broken = [a for a in arrangements if a.status == "broken"]
    active_arr = [a for a in arrangements if a.status in ("approved", "active")]

    kpis = [
        _kpi("billed", f"Billed ({days} days)", round(billed_sum, 2), "money", _pct(billed_sum, sum(i.total for i in billed_prev)), f"{len(billed)} bills"),
        _kpi("collected", f"Collected ({days} days)", round(collected_sum, 2), "money", _pct(collected_sum, sum(p.amount for p in collected_prev)),
             f"{len(collected)} payments · {len(failed_pay)} failed"),
        _kpi("collection_rate", "Collection rate", round(collected_sum / billed_sum * 100, 1) if billed_sum else None, "pct", hint="collected ÷ billed in the period"),
        _kpi("outstanding", "Receivables", round(out_sum, 2), "money", hint=f"{len(outstanding)} unpaid bills", lower_is_better=True),
        _kpi("overdue", "Overdue", round(overdue_sum, 2), "money", hint=f"{len(overdue)} bills past due · {len({i.party_id for i in overdue})} accounts", lower_is_better=True),
        _kpi("dso", "Days sales outstanding", dso, "days", lower_is_better=True, hint="receivables ÷ daily billing"),
        _kpi("credits", f"Credits given ({days} days)", round(credited, 2), "money", lower_is_better=True, hint=f"{len(waiting_adj)} adjustments waiting"),
        _kpi("risk", "Credit & fraud alerts", len(credit_alerts) + len(fraud), lower_is_better=True,
             hint=f"{len(credit_alerts)} in collections · {len(fraud)} fraud · {len(active_arr)} payment plans"),
    ]

    aging: Counter = Counter()
    for i in outstanding:
        late = (today - i.due_date).days
        bucket = "Not yet due" if late <= 0 else "1–30 days" if late <= 30 else "31–60 days" if late <= 60 else "61–90 days" if late <= 90 else "Over 90 days"
        aging[bucket] += owed(i)
    order = ["Not yet due", "1–30 days", "31–60 days", "61–90 days", "Over 90 days"]
    total_aging = sum(aging.values()) or 1
    aging_items = [{"name": b, "value": round(aging[b], 2), "share": round(aging[b] / total_aging * 100, 1)} for b in order if aging[b]]
    mix = Counter()
    for i in billed:
        mix["recurring"] += i.recurring
        mix["one_time"] += i.one_time
        mix["usage"] += i.usage
        mix["taxes"] += i.taxes
    debt: dict[int, dict[str, Any]] = {}
    for i in outstanding:
        d = debt.setdefault(i.party_id, {"owed": 0.0, "overdue": 0.0, "oldest": None})
        d["owed"] += owed(i)
        if i.due_date < today:
            d["overdue"] += owed(i)
            d["oldest"] = max(d["oldest"] or 0, (today - i.due_date).days)

    insights = []
    if billed_sum:
        rate = collected_sum / billed_sum * 100
        insights.append({"tone": "good" if rate >= 90 else "warn", "text": f"{rate:.0f}% of what was billed in {days} days has been collected ({collected_sum:,.0f} of {billed_sum:,.0f})."})
    if overdue_sum:
        old90 = aging["Over 90 days"]
        insights.append({"tone": "bad" if old90 else "warn", "text": f"{overdue_sum:,.0f} is overdue across {len({i.party_id for i in overdue})} accounts"
                                                                      + (f" - {old90:,.0f} of it for more than 90 days." if old90 else ".")})
    if debt:
        top_party, d = max(debt.items(), key=lambda kv: kv[1]["owed"])
        if out_sum and d["owed"] / out_sum >= 0.3 and len(debt) > 1:
            insights.append({"tone": "warn", "text": f"{names.get(top_party, 'One account')} owes {d['owed'] / out_sum * 100:.0f}% of all receivables."})
    if broken:
        insights.append({"tone": "bad", "text": f"{len(broken)} payment plan{'s were' if len(broken) > 1 else ' was'} broken - collections should pick {'them' if len(broken) > 1 else 'it'} up."})
    if fraud:
        insights.append({"tone": "bad", "text": f"{len(fraud)} fraud alert{'s are' if len(fraud) > 1 else ' is'} open."})
    if dso is not None:
        insights.append({"tone": "good" if dso <= 45 else "warn", "text": f"Customers take about {dso:g} days to pay."})

    charts = [
        {"type": "trend", "key": "cash", "title": "Billed and collected", "sub": "By month", "format": "money", "span": 2,
         "series": [{"key": "billed", "label": "billed", "tone": "info"}, {"key": "collected", "label": "collected", "tone": "good"}],
         "points": _monthly(now, {"billed": [(i.issue_date, i.total) for i in invoices], "collected": [(p.received_at, p.amount) for p in posted]})},
        {"type": "breakdown", "title": "Receivables by age", "sub": "What is owed, by how late", "format": "money", "items": aging_items},
        {"type": "breakdown", "title": "What was billed", "sub": f"{days} days", "format": "money", "items": _breakdown(mix)},
        {"type": "breakdown", "title": "How customers pay", "sub": f"{days} days", "format": "money",
         "items": _breakdown(Counter({m: sum(p.amount for p in collected if p.method == m) for m in {p.method for p in collected}}))},
    ]
    attention = [
        _attention("Bills overdue more than 30 days", sorted((i for i in overdue if (today - i.due_date).days > 30), key=lambda i: i.due_date), "critical",
                   lambda i: f"{i.invoice_number or f'#{i.id}'} · {names.get(i.party_id, '')} · {owed(i):,.0f}", record_id=lambda i: i.party_id,
                   entity_type="party", intent="INT-91", now=now, age=lambda i: dt.datetime.combine(i.due_date, dt.time())),
        _attention("Fraud alerts open", fraud, "critical", lambda f: f"{f.alert_number} · {names.get(f.party_id, '')} · {f.fraud_type.replace('_', ' ')}",
                   record_id=lambda f: f.party_id, entity_type="party", intent="INT-94", age=lambda f: f.created_at, now=now),
        _attention("Broken payment plans", broken, "high", lambda a: f"{a.arrangement_number} · {names.get(a.party_id, '')} · {a.total_due:,.0f}",
                   record_id=lambda a: a.party_id, entity_type="party", intent="INT-87", age=lambda a: a.created_at, now=now),
        _attention("Accounts in collections", sorted(credit_alerts, key=lambda c: -c.amount_owed), "high",
                   lambda c: f"{c.alert_number} · {names.get(c.party_id, '')} · {c.amount_owed:,.0f} · {c.days_overdue} d",
                   record_id=lambda c: c.party_id, entity_type="party", intent="INT-92", age=lambda c: c.created_at, now=now),
        _attention("Adjustments waiting for a decision", waiting_adj, "medium",
                   lambda a: f"{a.request_number} · {names.get(a.party_id, '')} · {a.requested_amount:,.0f}", record_id=lambda a: a.party_id,
                   entity_type="party", age=lambda a: a.created_at, now=now),
        _attention(f"Failed payments ({days} days)", failed_pay, "medium", lambda p: f"{p.payment_number} · {names.get(p.party_id, '')} · {p.amount:,.0f}",
                   record_id=lambda p: p.party_id, entity_type="party", intent="INT-85", age=lambda p: p.received_at, now=now),
    ]
    table = {"title": "Who owes the most", "sub": "Unpaid bills by account", "page": "orders", "money_columns": [1, 2],
             "columns": ["Account", "Owed", "Overdue", "Oldest"],
             "rows": [{"cells": [names.get(pid, f"#{pid}"), round(d["owed"], 2), round(d["overdue"], 2), f"{d['oldest']} d late" if d["oldest"] else "not due"],
                       "entity_type": "party", "id": pid}
                      for pid, d in sorted(debt.items(), key=lambda kv: -kv[1]["owed"])[:8]],
             "empty": "Nobody owes anything."}
    return _finish("finance", days, now, access, kpis=kpis, insights=insights, charts=charts, attention=attention, table=table,
                   actions=[("INT-84", "Run a bill"), ("INT-85", "Take a payment"), ("INT-86", "Request an adjustment"),
                            ("INT-87", "Payment arrangement"), ("INT-91", "Run collections"), ("INT-92", "Work a credit alert"),
                            ("INT-93", "Check for fraud"), ("INT-90", "Explain a bill")])


# ---------------------------------------------------------------- IT & platform


def it(db: Session, tenant_id: int, access: Access, days: int) -> dict[str, Any]:
    from app.intent_engine import intent_registry
    from app.models.fulfillment_orders import FulfillmentTask
    from app.models.integration_hub import HubMessage
    from app.models.intent_log import IntentExecutionLog

    now = utcnow()
    start, prev_start = now - dt.timedelta(days=days), now - dt.timedelta(days=2 * days)
    logs = db.query(IntentExecutionLog).filter(IntentExecutionLog.tenant_id == tenant_id, IntentExecutionLog.created_at >= prev_start).all()
    period = [g for g in logs if g.created_at >= start]
    prev = [g for g in logs if g.created_at < start]

    def rate(rows, status) -> float | None:
        return round(sum(1 for g in rows if g.status == status) / len(rows) * 100, 1) if rows else None

    fail, fail_prev = rate(period, "failed"), rate(prev, "failed")
    straight, straight_prev = rate(period, "executed"), rate(prev, "executed")
    msgs = db.query(HubMessage).filter(HubMessage.tenant_id == tenant_id, HubMessage.created_at >= start).all()
    bad_msgs = [m for m in msgs if m.status in ("failed", "dead", "timed_out")]
    stuck = [m for m in db.query(HubMessage).filter(HubMessage.tenant_id == tenant_id, HubMessage.status.in_(("queued", "sending", "processing", "awaiting_reply")))
             if _days(m.created_at, now) >= 1 / 24]
    lat = [m.latency_ms for m in msgs if m.latency_ms is not None]
    users = db.query(User).filter(User.tenant_id == tenant_id, User.is_active.is_(True)).all()
    active7 = [u for u in users if u.last_seen_at and u.last_seen_at >= now - dt.timedelta(days=7)]
    locked = [u for u in users if u.locked_until and u.locked_until > now]
    no_mfa_admins = [u for u in users if u.role == UserRole.admin and not u.mfa_enabled]
    fallout = db.query(FulfillmentTask).filter(FulfillmentTask.tenant_id == tenant_id, FulfillmentTask.status.in_(("fallout", "failed"))).all()
    labels: dict[str, str] = {}

    def label_of(code: str) -> str:
        if code not in labels:
            labels[code] = intent_registry.label_of(db, tenant_id, code) or code
        return labels[code]

    failed_logs = [g for g in period if g.status == "failed"]
    kpis = [
        _kpi("intents", f"Intents run ({days} days)", len(period), delta=_pct(len(period), len(prev)), hint=f"{len({g.user_id for g in period if g.user_id})} people"),
        _kpi("failure", "Failure rate", fail, "pct", delta=round(fail - fail_prev, 1) if fail is not None and fail_prev is not None else None,
             delta_points=True, lower_is_better=True, hint=f"{len(failed_logs)} failed"),
        _kpi("straight", "Done straight through", straight, "pct", delta=round(straight - straight_prev, 1) if straight is not None and straight_prev is not None else None,
             delta_points=True, hint="no one had to step in"),
        _kpi("integration", f"Integration calls ({days} days)", len(msgs), hint=f"{len(bad_msgs)} failed · {len(stuck)} still waiting"),
        _kpi("latency", "Integration response", round(sum(lat) / len(lat)) if lat else None, "ms", lower_is_better=True, hint="average time to answer"),
        _kpi("users", "Active users (7 days)", len(active7), hint=f"of {len(users)} with access"),
        _kpi("mfa", "Two-step sign-in", round(sum(1 for u in users if u.mfa_enabled) / len(users) * 100, 1) if users else None, "pct",
             hint=f"{len(no_mfa_admins)} admins without it · {len(locked)} locked out"),
        _kpi("fallout", "Fulfilment fallout", len(fallout), lower_is_better=True, hint="steps a system refused"),
    ]
    insights = []
    if fail is not None:
        insights.append({"tone": "good" if fail <= 5 else "bad" if fail >= 15 else "warn", "text": f"{fail:g}% of the {len(period)} intents run in {days} days failed."})
    top_fail = Counter(g.intent_type for g in failed_logs).most_common(1)
    if top_fail:
        insights.append({"tone": "warn", "text": f"Fails most: {label_of(top_fail[0][0])} ({top_fail[0][1]} times)."})
    if bad_msgs:
        insights.append({"tone": "bad", "text": f"{len(bad_msgs)} integration call{'s' if len(bad_msgs) > 1 else ''} failed - check them in Admin -> Integration Hub."})
    if no_mfa_admins:
        insights.append({"tone": "warn", "text": f"{len(no_mfa_admins)} administrator{'s sign' if len(no_mfa_admins) > 1 else ' signs'} in without two-step sign-in."})
    if locked:
        insights.append({"tone": "warn", "text": f"{len(locked)} user{'s are' if len(locked) > 1 else ' is'} locked out after wrong passwords."})
    if users:
        insights.append({"tone": "info", "text": f"{len(active7)} of {len(users)} users signed in this week."})

    days_series = _daily(days, now, {"executed": [g.created_at for g in period if g.status == "executed"],
                                     "review": [g.created_at for g in period if g.status in ("needs_review", "pending")],
                                     "failed": [g.created_at for g in failed_logs]})
    charts = [
        {"type": "trend", "key": "intents", "title": "Intents run", "sub": "Per day", "span": 2, "stacked": True,
         "series": [{"key": "executed", "label": "done", "tone": "info"}, {"key": "review", "label": "for review", "tone": "warn"},
                    {"key": "failed", "label": "failed", "tone": "bad"}], "points": days_series},
        {"type": "breakdown", "title": "Failures by intent", "sub": f"{days} days", "items": _breakdown(Counter(g.intent_type for g in failed_logs), label=label_of)},
        {"type": "breakdown", "title": "Integration calls", "sub": "By result", "items": _breakdown(Counter(m.status for m in msgs))},
        {"type": "breakdown", "title": "Channels", "sub": "Where intents came from", "items": _breakdown(Counter(g.channel for g in period))},
    ]
    attention = [
        _attention("Integration calls that failed", sorted(bad_msgs, key=lambda m: m.created_at, reverse=True), "high",
                   lambda m: f"{m.direction} {m.service_code or m.source or m.kind} · {m.http_status or m.status}", age=lambda m: m.created_at,
                   entity_type="integration", page="admin", now=now),
        _attention("Integration calls still waiting", stuck, "medium", lambda m: f"{m.direction} {m.service_code or m.source or m.kind} · {m.status}",
                   age=lambda m: m.created_at, entity_type="integration", page="admin", now=now),
        _attention("Fulfilment steps a system refused", fallout, "high", lambda t: f"{t.label or t.function}", age=lambda t: t.started_at,
                   entity_type="fulfillment", intent="INT-118", now=now),
        _attention("Users locked out", locked, "medium", lambda u: u.name or u.email, entity_type="user", page="admin", now=now),
        _attention("Administrators without two-step sign-in", no_mfa_admins, "medium", lambda u: u.name or u.email, entity_type="user", page="admin", now=now),
        _attention(f"Intents that failed ({days} days)", list(reversed(failed_logs)), "low", lambda g: f"{label_of(g.intent_type)}: {(g.rationale or '')[:50]}",
                   age=lambda g: g.created_at, entity_type="intent", page="audit", now=now),
    ]
    names = {u.id: u.name or u.email for u in users}
    table = {"title": "Latest failures", "sub": "What went wrong and for whom", "page": "audit",
             "columns": ["When", "Intent", "Who", "Why"],
             "rows": [{"cells": [g.created_at.strftime("%d %b %H:%M"), label_of(g.intent_type), names.get(g.user_id, "system"), (g.rationale or "")[:90]]}
                      for g in sorted(failed_logs, key=lambda g: g.created_at, reverse=True)[:8]],
             "empty": "Nothing failed."}
    return _finish("it", days, now, access, kpis=kpis, insights=insights, charts=charts, attention=attention, table=table,
                   actions=[("INT-117", "Resend an order to Fulfillment"), ("INT-118", "Resolve a fallout"), ("INT-119", "Design a fulfilment process"),
                            ("INT-103", "Customize a page"), ("INT-158", "Design a record type"), ("INT-33", "Configure 360")])


BUILDERS = {"service": service, "field": field, "finance": finance, "it": it}


def build(db: Session, tenant_id: int, access: Access, kind: str, days: int = 30) -> dict[str, Any]:
    days = max(7, min(days, 365))
    if kind == "sales":
        from app.crm_core import dashboard_service

        return {"kind": "sales", **dashboard_service.insights(db, tenant_id, access, days)}
    return BUILDERS[kind](db, tenant_id, access, days)
