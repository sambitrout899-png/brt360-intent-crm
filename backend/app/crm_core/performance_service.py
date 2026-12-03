"""Performance Index & Incentives - one index per seller, engineer, partner and vendor, and pay on it.
A separately licensed module ("performance_incentives"); models/performance.py, the KPIs in performance_kpis.py.

1 Capture   KPIs read from deals, quotes, tickets, job cards, geo-fence stamps, stock movements, invoices, surveys -
            and partners' / vendors' reports recorded as measures
2 Compute   per scheme and period: every KPI's value against its target, scored 0-100, weighted into the index;
            achievement, rank and a forecast to period end (compute - INT-187)
3 Monitor   scorecards per payee and team (data scope applies), RAG, trend, the KPIs slipping, evidence per number
4 Act       a dispute window (INT-188), then close and freeze the period (INT-190): statements go through the scheme's
            maker-checker approval chain (INT-189) and are paid out (INT-191) - a payroll file for staff, a GST invoice
            with TDS for partners, a bonus or debit note for vendors

The payout: no payout below the index floor; the slab the achievement falls in gives none, pro-rata or a multiplier
(capped); kickers add for strategic lines; SLA breaches offset; orders cancelled within the lock-in and invoices unpaid
past the limit are clawed back. Each statement says how it was worked out.
"""

from __future__ import annotations

import calendar
import datetime as dt
import json
from typing import Any

from sqlalchemy.orm import Session

from app.crm_core import performance_kpis as kpis
from app.models.auth import User, UserRole
from app.models.performance import (FAMILIES, PAYEE_KINDS, PERIODS, PiMeasure, PiMember, PiPayee, PiPeriod, PiScheme, PiScore,
                                    PiStatement)
from app.timeutils import utcnow

MODULE = "performance_incentives"
FY_START_MONTH = 4  # quarters and years run April-March (Indian financial year)
DEFAULT_SLABS = [{"from": 0, "to": 80, "mode": "none"}, {"from": 80, "to": 100, "mode": "pro_rata"},
                 {"from": 100, "to": 120, "mode": "multiplier", "multiplier": 1.25}, {"from": 120, "to": None, "mode": "multiplier", "multiplier": 1.5}]


def enabled(db: Session, tenant_id: int) -> bool:
    from app import licensing

    return MODULE in licensing.enabled(db, tenant_id)


def _j(raw: str | None, default: Any) -> Any:
    try:
        return json.loads(raw) if raw else default
    except ValueError:
        return default


def _own(db: Session, model, tenant_id: int, rid: Any, what: str):
    try:
        row = db.get(model, int(rid))
    except (TypeError, ValueError):
        row = None
    if row is None or row.tenant_id != tenant_id:
        raise ValueError(f"No {what} #{rid}")
    return row


# ------------------------------------------------------------------ payees

def payee_out(p: PiPayee) -> dict[str, Any]:
    return {"id": p.id, "kind": p.kind, "kind_label": PAYEE_KINDS.get(p.kind, p.kind), "user_id": p.user_id, "name": p.name,
            "role_label": p.role_label, "circle": p.circle, "tier": p.tier, "vendor_id": p.vendor_id, "employee_code": p.employee_code,
            "gstin": p.gstin, "pan": p.pan, "active": p.active}


def save_payee(db: Session, tenant_id: int, data: dict[str, Any], payee_id: int | None = None) -> PiPayee:
    from app.crm_core import contact_format

    p = _own(db, PiPayee, tenant_id, payee_id, "payee") if payee_id else PiPayee(tenant_id=tenant_id)
    if data.get("kind") is not None:
        if data["kind"] not in PAYEE_KINDS:
            raise ValueError(f"Payee kind is one of: {', '.join(PAYEE_KINDS)}")
        p.kind = data["kind"]
    if data.get("user_id") is not None:
        user = db.get(User, int(data["user_id"])) if data["user_id"] else None
        if data["user_id"] and (user is None or user.tenant_id != tenant_id):
            raise ValueError(f"No user #{data['user_id']}")
        p.user_id = user.id if user else None
        if user is not None and not (data.get("name") or p.name):
            p.name = user.name
    for key, size in (("name", 200), ("role_label", 120), ("circle", 80), ("tier", 40), ("employee_code", 40)):
        if data.get(key) is not None:
            setattr(p, key, str(data[key]).strip()[:size])
    for key, check in (("gstin", "gstin"), ("pan", "pan")):
        if data.get(key):
            value = str(data[key]).strip().upper()
            problem = contact_format.format_problem(check, value)
            if problem:
                raise ValueError(f"{key.upper()} {problem}")
            setattr(p, key, value)
    if data.get("vendor_id") is not None:
        p.vendor_id = int(data["vendor_id"]) or None
    if data.get("active") is not None:
        p.active = bool(data["active"])
    if not (p.name or "").strip():
        raise ValueError("A payee needs a name (or a user)")
    if p.kind == "staff" and p.user_id is None:
        raise ValueError("A staff payee is a user - pick the user")
    if not payee_id:
        if p.user_id and db.query(PiPayee.id).filter(PiPayee.tenant_id == tenant_id, PiPayee.user_id == p.user_id, PiPayee.kind == p.kind).first():
            raise ValueError("That user is a payee already")
        db.add(p)
    db.flush()
    return p


def payees(db: Session, tenant_id: int) -> list[dict[str, Any]]:
    return [payee_out(p) for p in db.query(PiPayee).filter(PiPayee.tenant_id == tenant_id).order_by(PiPayee.kind, PiPayee.name)]


# ------------------------------------------------------------------ schemes

def scheme_out(db: Session, s: PiScheme) -> dict[str, Any]:
    members = db.query(PiMember).filter(PiMember.scheme_id == s.id).all()
    return {"id": s.id, "name": s.name, "family": s.family, "family_label": FAMILIES.get(s.family, s.family), "payee_kind": s.payee_kind,
            "period": s.period, "kpis": _kpis_of(s), "achievement_kpi": s.achievement_kpi, "index_floor": s.index_floor,
            "plan_amount": s.plan_amount, "currency": s.currency, "slabs": _j(s.slabs_json, []), "cap_multiplier": s.cap_multiplier,
            "kickers": _j(s.kickers_json, []), "clawback_lock_in_days": s.clawback_lock_in_days, "clawback_mrc_multiple": s.clawback_mrc_multiple,
            "clawback_unpaid_days": s.clawback_unpaid_days, "clawback_unpaid_pct": s.clawback_unpaid_pct,
            "sla_offset_per_breach": s.sla_offset_per_breach, "cost_of_sale_pct": s.cost_of_sale_pct or 0.0,
            "approval_chain": _j(s.approval_chain_json, []), "dispute_days": s.dispute_days,
            "gst_pct": s.gst_pct, "tds_pct": s.tds_pct, "active": s.active,
            "members": [{"id": m.id, "payee_id": m.payee_id, "targets": _j(m.targets_json, {}), "plan_amount": m.plan_amount, "active": m.active}
                        for m in members]}


def _kpis_of(s: PiScheme) -> list[dict[str, Any]]:
    out = []
    for k in _j(s.kpis_json, []):
        meta = kpis.KPIS.get(k.get("key"))
        if meta is None:
            continue
        out.append({"key": meta.key, "label": meta.label, "weight": float(k.get("weight") or 0), "target": float(k.get("target") or meta.target),
                    "unit": meta.unit, "better": meta.better, "params": k.get("params") or {}, "computed": meta.compute is not None})
    return out


def save_scheme(db: Session, tenant_id: int, data: dict[str, Any], scheme_id: int | None = None) -> PiScheme:
    s = _own(db, PiScheme, tenant_id, scheme_id, "scheme") if scheme_id else PiScheme(tenant_id=tenant_id)
    if data.get("family") is not None:
        if data["family"] not in FAMILIES:
            raise ValueError(f"Family is one of: {', '.join(FAMILIES)}")
        s.family = data["family"]
    if data.get("payee_kind") is not None:
        if data["payee_kind"] not in PAYEE_KINDS:
            raise ValueError(f"Payee kind is one of: {', '.join(PAYEE_KINDS)}")
        s.payee_kind = data["payee_kind"]
    elif not scheme_id:
        s.payee_kind = "partner" if s.family == "partner" else "vendor" if s.family == "vendor" else "staff"
    if data.get("period") is not None:
        if data["period"] not in PERIODS:
            raise ValueError(f"Period is one of: {', '.join(PERIODS)}")
        s.period = data["period"]
    if data.get("name") is not None:
        s.name = str(data["name"]).strip()[:150]
    if not (s.name or "").strip():
        s.name = f"{FAMILIES.get(s.family, 'Performance')} scheme"
    if data.get("kpis") is not None or not scheme_id:
        rows = data.get("kpis") if data.get("kpis") is not None else [{"key": k, "weight": w} for k, w in kpis.DEFAULT_KPIS.get(s.family, [])]
        clean = []
        for r in rows:
            if r.get("key") not in kpis.KPIS:
                raise ValueError(f"Unknown KPI '{r.get('key')}'")
            weight = float(r.get("weight") or 0)
            if weight < 0:
                raise ValueError("A KPI weight can't be negative")
            target = float(r.get("target") if r.get("target") is not None else kpis.KPIS[r["key"]].target)
            if target <= 0:
                raise ValueError(f"{kpis.KPIS[r['key']].label}: the target must be above zero")
            clean.append({"key": r["key"], "weight": weight, "target": target, **({"params": r["params"]} if r.get("params") else {})})
        if not clean or sum(c["weight"] for c in clean) <= 0:
            raise ValueError("A scheme needs at least one KPI with a weight")
        s.kpis_json = json.dumps(clean)
    if data.get("slabs") is not None or not scheme_id:
        slabs = data.get("slabs") if data.get("slabs") is not None else DEFAULT_SLABS
        for sl in slabs:
            if sl.get("mode") not in ("none", "pro_rata", "multiplier"):
                raise ValueError("A slab's mode is none, pro_rata or multiplier")
        s.slabs_json = json.dumps(sorted(slabs, key=lambda x: float(x.get("from") or 0)))
    for key in ("index_floor", "plan_amount", "cap_multiplier", "clawback_mrc_multiple", "clawback_unpaid_pct", "sla_offset_per_breach", "gst_pct", "tds_pct",
                "cost_of_sale_pct"):
        if data.get(key) is not None:
            if float(data[key]) < 0:
                raise ValueError(f"{key.replace('_', ' ')} can't be negative")
            setattr(s, key, float(data[key]))
    for key in ("clawback_lock_in_days", "clawback_unpaid_days", "dispute_days"):
        if data.get(key) is not None:
            setattr(s, key, max(0, int(data[key])))
    if data.get("achievement_kpi") is not None:
        s.achievement_kpi = str(data["achievement_kpi"])[:40]
    if data.get("currency"):
        s.currency = str(data["currency"]).upper()[:3]
    if data.get("kickers") is not None:
        s.kickers_json = json.dumps([k for k in data["kickers"] if (k.get("name") or k.get("keywords"))])
    if data.get("approval_chain") is not None:
        s.approval_chain_json = json.dumps([str(p).strip() for p in data["approval_chain"] if str(p).strip()])
    if data.get("active") is not None:
        s.active = bool(data["active"])
    if not scheme_id:
        db.add(s)
    db.flush()
    return s


def set_members(db: Session, tenant_id: int, scheme: PiScheme, members: list[dict[str, Any]]) -> None:
    """The payees a scheme measures - each with targets / an on-target amount of their own, optionally."""
    keep = set()
    for m in members:
        payee = _own(db, PiPayee, tenant_id, m.get("payee_id"), "payee")
        if payee.kind != scheme.payee_kind:
            raise ValueError(f"{payee.name} is a {PAYEE_KINDS[payee.kind].lower()} - this scheme measures {PAYEE_KINDS[scheme.payee_kind].lower()}s")
        row = db.query(PiMember).filter(PiMember.scheme_id == scheme.id, PiMember.payee_id == payee.id).first()
        if row is None:
            row = PiMember(tenant_id=tenant_id, scheme_id=scheme.id, payee_id=payee.id)
            db.add(row)
        row.targets_json = json.dumps({k: float(v) for k, v in (m.get("targets") or {}).items() if k in kpis.KPIS and float(v) > 0})
        row.plan_amount = float(m["plan_amount"]) if m.get("plan_amount") not in (None, "") else None
        row.active = bool(m.get("active", True))
        keep.add(payee.id)
    for row in db.query(PiMember).filter(PiMember.scheme_id == scheme.id).all():
        if row.payee_id not in keep:
            db.delete(row)
    db.flush()


def schemes(db: Session, tenant_id: int) -> list[dict[str, Any]]:
    return [scheme_out(db, s) for s in db.query(PiScheme).filter(PiScheme.tenant_id == tenant_id).order_by(PiScheme.id)]


# ------------------------------------------------------------------ periods

def bounds(kind: str, day: dt.date) -> tuple[dt.date, dt.date]:
    """(first day, last day) of the period holding the day."""
    if kind == "monthly":
        return day.replace(day=1), day.replace(day=calendar.monthrange(day.year, day.month)[1])
    fy = day.year if day.month >= FY_START_MONTH else day.year - 1
    if kind == "annual":
        return dt.date(fy, FY_START_MONTH, 1), dt.date(fy + 1, FY_START_MONTH, 1) - dt.timedelta(days=1)
    months = (day.month - FY_START_MONTH) % 12
    first_month = (FY_START_MONTH - 1 + (months // 3) * 3) % 12 + 1
    year = fy if first_month >= FY_START_MONTH else fy + 1
    start = dt.date(year, first_month, 1)
    end_month = (first_month + 2 - 1) % 12 + 1
    end_year = year if end_month >= first_month else year + 1
    return start, dt.date(end_year, end_month, calendar.monthrange(end_year, end_month)[1])


def period_for(db: Session, tenant_id: int, scheme: PiScheme, day: dt.date | None = None) -> PiPeriod:
    start, end = bounds(scheme.period, day or utcnow().date())
    p = db.query(PiPeriod).filter(PiPeriod.scheme_id == scheme.id, PiPeriod.start == start).first()
    if p is None:
        p = PiPeriod(tenant_id=tenant_id, scheme_id=scheme.id, start=start, end=end, status="open")
        db.add(p)
        db.flush()
    return p


def period_out(p: PiPeriod) -> dict[str, Any]:
    return {"id": p.id, "scheme_id": p.scheme_id, "start": p.start.isoformat(), "end": p.end.isoformat(), "status": p.status,
            "label": _period_label(p), "computed_at": p.computed_at.isoformat() if p.computed_at else None,
            "dispute_until": p.dispute_until.isoformat() if p.dispute_until else None,
            "closed_at": p.closed_at.isoformat() if p.closed_at else None, "paid_at": p.paid_at.isoformat() if p.paid_at else None}


def _period_label(p: PiPeriod) -> str:
    if p.start.day == 1 and p.end == bounds("monthly", p.start)[1]:
        return p.start.strftime("%b %Y")
    return f"{p.start:%d %b %Y} - {p.end:%d %b %Y}"


def periods(db: Session, tenant_id: int, scheme_id: int) -> list[dict[str, Any]]:
    return [period_out(p) for p in db.query(PiPeriod).filter(PiPeriod.tenant_id == tenant_id, PiPeriod.scheme_id == scheme_id)
            .order_by(PiPeriod.start.desc())]


def resolve_period(db: Session, tenant_id: int, scheme_ref: Any = None, period_ref: Any = None) -> PiPeriod:
    """A period by its id - or the current period of a scheme (by id or name), creating it."""
    if period_ref not in (None, ""):
        return _own(db, PiPeriod, tenant_id, period_ref, "period")
    if scheme_ref in (None, ""):
        active = db.query(PiScheme).filter(PiScheme.tenant_id == tenant_id, PiScheme.active.is_(True)).all()
        if len(active) != 1:
            raise ValueError("Which scheme? " + (", ".join(s.name for s in active) or "there is none yet - set one up under Performance -> Schemes"))
        scheme = active[0]
    elif str(scheme_ref).isdigit():
        scheme = _own(db, PiScheme, tenant_id, scheme_ref, "scheme")
    else:
        scheme = db.query(PiScheme).filter(PiScheme.tenant_id == tenant_id, PiScheme.name.ilike(f"%{scheme_ref}%")).first()
        if scheme is None:
            raise ValueError(f"No scheme called '{scheme_ref}'")
    return period_for(db, tenant_id, scheme)


# ------------------------------------------------------------------ measures

def record_measure(db: Session, tenant_id: int, period: PiPeriod, payee_id: int, kpi: str, value: float, note: str, user_id: int | None) -> PiMeasure:
    if kpi not in kpis.KPIS:
        raise ValueError(f"Unknown KPI '{kpi}'")
    if period.status in ("closed", "paid"):
        raise ValueError("The period is closed - its figures are frozen")
    _own(db, PiPayee, tenant_id, payee_id, "payee")
    row = db.query(PiMeasure).filter(PiMeasure.period_id == period.id, PiMeasure.payee_id == payee_id, PiMeasure.kpi == kpi).first()
    if row is None:
        row = PiMeasure(tenant_id=tenant_id, period_id=period.id, payee_id=payee_id, kpi=kpi)
        db.add(row)
    row.value, row.note, row.recorded_by, row.recorded_at = float(value), (note or "")[:400], user_id, utcnow()
    db.flush()
    return row


# ------------------------------------------------------------------ compute

def _span(period: PiPeriod) -> tuple[dt.datetime, dt.datetime]:
    return dt.datetime.combine(period.start, dt.time.min), dt.datetime.combine(period.end + dt.timedelta(days=1), dt.time.min)


def score_payee(db: Session, tenant_id: int, scheme: PiScheme, period: PiPeriod, member: PiMember) -> dict[str, Any]:
    payee = db.get(PiPayee, member.payee_id)
    start, end = _span(period)
    now = utcnow()
    targets = _j(member.targets_json, {})
    measures = {m.kpi: m for m in db.query(PiMeasure).filter(PiMeasure.period_id == period.id, PiMeasure.payee_id == payee.id)}
    rows, weighted, weights, f_weighted = [], 0.0, 0.0, 0.0
    elapsed = max(0.0, min(1.0, (now - start).total_seconds() / max(1.0, (end - start).total_seconds())))
    for k in _kpis_of(scheme):
        meta = kpis.KPIS[k["key"]]
        target = float(targets.get(k["key"], k["target"]))
        if k["key"] in measures:
            value, evidence = measures[k["key"]].value, [{"entity_type": "measure", "entity_id": measures[k["key"]].id,
                                                           "label": measures[k["key"]].note or "Recorded measure"}]
            source = "recorded"
        elif meta.compute is not None:
            value, evidence = meta.compute(kpis.Ctx(db, tenant_id, payee, start, end, k.get("params") or {}))
            source = "computed"
        else:
            value, evidence, source = None, [], "awaiting a recorded measure"
        score = meta.score(value, target)
        forecast_value = value / elapsed if (value is not None and meta.additive and 0 < elapsed < 1) else value
        f_score = meta.score(forecast_value, target)
        if score is not None:
            weighted += score * k["weight"]
            weights += k["weight"]
            f_weighted += (f_score or 0) * k["weight"]
        rows.append({"key": meta.key, "label": meta.label, "unit": meta.unit, "better": meta.better, "weight": k["weight"], "target": target,
                     "value": value, "score": round(score, 1) if score is not None else None, "source": source,
                     "forecast": round(forecast_value, 2) if forecast_value is not None and forecast_value != value else None,
                     "rag": None if score is None else "green" if score >= 85 else "amber" if score >= 70 else "red",
                     "evidence": evidence[:kpis.EVIDENCE_CAP], "evidence_count": len(evidence)})
    index = round(weighted / weights, 1) if weights else 0.0
    forecast = round(f_weighted / weights, 1) if weights and elapsed < 1 else None
    ach_row = next((r for r in rows if r["key"] == scheme.achievement_kpi and r["value"] is not None), None)
    if ach_row is not None:
        v, t = ach_row["value"], ach_row["target"]
        achievement = (100.0 * v / t) if ach_row["better"] == "high" else (100.0 * t / v if v > 0 else 150.0)
    else:
        achievement = index
    return {"payee": payee, "index": index, "forecast": forecast, "achievement": round(achievement, 1), "kpis": rows}


def compute(db: Session, tenant_id: int, period: PiPeriod, user_id: int | None) -> dict[str, Any]:
    """Every member's index for the period, and their draft statement - again and again while the period is open."""
    if period.status in ("closed", "paid"):
        raise ValueError(f"{_period_label(period)} is closed - its index is frozen")
    scheme = db.get(PiScheme, period.scheme_id)
    members = db.query(PiMember).filter(PiMember.scheme_id == scheme.id, PiMember.active.is_(True)).all()
    if not members:
        raise ValueError(f"“{scheme.name}” measures nobody yet - add its payees")
    results = [score_payee(db, tenant_id, scheme, period, m) | {"member": m} for m in members]
    results.sort(key=lambda r: -r["index"])
    slipping = []
    for rank, r in enumerate(results, start=1):
        score = db.query(PiScore).filter(PiScore.period_id == period.id, PiScore.payee_id == r["payee"].id).first()
        if score is None:
            score = PiScore(tenant_id=tenant_id, period_id=period.id, payee_id=r["payee"].id)
            db.add(score)
        score.index_value, score.achievement_pct, score.forecast_index, score.rank = r["index"], r["achievement"], r["forecast"], rank
        score.kpis_json, score.computed_at = json.dumps(r["kpis"], default=str), utcnow()
        st = _statement(db, tenant_id, scheme, period, r, user_id)
        reds = [k["label"] for k in r["kpis"] if k["rag"] == "red"]
        if reds or r["index"] < scheme.index_floor:
            slipping.append({"payee": r["payee"].name, "payee_id": r["payee"].id, "index": r["index"], "kpis": reds})
        r["statement"] = st
    period.status, period.computed_at = "computed", utcnow()
    period.dispute_until = max(period.end, utcnow().date()) + dt.timedelta(days=scheme.dispute_days)
    db.flush()
    return {"period": period_out(period), "scheme": scheme.name, "payees": len(results), "slipping": slipping,
            "statements": [statement_out(db, r["statement"]) for r in results]}


# ------------------------------------------------------------------ the payout

def _slab(scheme: PiScheme, achievement: float) -> dict[str, Any] | None:
    for sl in _j(scheme.slabs_json, DEFAULT_SLABS):
        lo, hi = float(sl.get("from") or 0), sl.get("to")
        if achievement >= lo and (hi in (None, "") or achievement < float(hi)):
            return sl
    return None


def _owned_orders(db: Session, tenant_id: int, user_id: int | None, start: dt.datetime, end: dt.datetime):
    from app.models.orders import Order

    if user_id is None:
        return []
    rows = db.query(Order).filter(Order.tenant_id == tenant_id, Order.created_at >= start, Order.created_at < end).all()
    return kpis._mine(kpis.Ctx(db, tenant_id, type("P", (), {"user_id": user_id})(), start, end), rows, "order")


def _kickers(db: Session, tenant_id: int, scheme: PiScheme, payee: PiPayee, start: dt.datetime, end: dt.datetime) -> list[dict[str, Any]]:
    from app.models.catalog import ProductOffering
    from app.models.orders import OrderItem, OrderStatus

    rules = _j(scheme.kickers_json, [])
    if not rules or payee.kind != "staff":
        return []
    orders = [o for o in _owned_orders(db, tenant_id, payee.user_id, start, end) if o.status not in (OrderStatus.cancelled, OrderStatus.rejected)]
    out = []
    for o in orders:
        names = [n for (n,) in db.query(ProductOffering.name).join(OrderItem, OrderItem.product_offering_id == ProductOffering.id)
                 .filter(OrderItem.order_id == o.id).all()]
        text = " ".join(names).lower()
        for k in rules:
            words = [w.strip().lower() for w in str(k.get("keywords") or k.get("name") or "").split(",") if w.strip()]
            if words and any(w in text for w in words):
                amount = float(k.get("amount") or 0) + (o.monthly_price or 0) * float(k.get("pct_of_mrc") or 0) / 100
                if amount:
                    out.append({"kind": "kicker", "label": f"Kicker “{k.get('name') or words[0]}” - order #{o.id} ({', '.join(names)})",
                                "amount": round(amount, 2), "evidence": {"entity_type": "order", "entity_id": o.id}})
    return out


def _clawbacks(db: Session, tenant_id: int, scheme: PiScheme, payee: PiPayee, period: PiPeriod) -> list[dict[str, Any]]:
    from app.models.comms import CmInvoice
    from app.models.lifecycle import EntityStateHistory
    from app.models.orders import Order

    if payee.kind != "staff" or payee.user_id is None:
        return []
    start, end = _span(period)
    out = []
    # orders cancelled in this period that were booked within the lock-in before it
    cancelled = db.query(EntityStateHistory.entity_id).filter(EntityStateHistory.tenant_id == tenant_id, EntityStateHistory.entity_type == "order",
                                                              EntityStateHistory.to_state.in_(("cancelled", "terminated")),
                                                              EntityStateHistory.created_at >= start, EntityStateHistory.created_at < end).all()
    ids = {i for (i,) in cancelled}
    if ids:
        orders = db.query(Order).filter(Order.id.in_(ids)).all()
        mine = kpis._mine(kpis.Ctx(db, tenant_id, payee, start, end), orders, "order")
        for o in mine:
            if (end - o.created_at).days <= scheme.clawback_lock_in_days:
                out.append({"kind": "clawback", "label": f"Clawback - order #{o.id} cancelled within the {scheme.clawback_lock_in_days}-day lock-in",
                            "amount": -round((o.monthly_price or 0) * scheme.clawback_mrc_multiple, 2), "evidence": {"entity_type": "order", "entity_id": o.id}})
    # invoices of the payee's customers that went past the unpaid limit in this period
    lo, hi = period.start - dt.timedelta(days=scheme.clawback_unpaid_days), period.end - dt.timedelta(days=scheme.clawback_unpaid_days)
    all_orders = db.query(Order).filter(Order.tenant_id == tenant_id).all()
    parties = {o.party_id for o in kpis._mine(kpis.Ctx(db, tenant_id, payee, start, end), all_orders, "order")}
    if parties and scheme.clawback_unpaid_pct > 0:
        for inv in db.query(CmInvoice).filter(CmInvoice.tenant_id == tenant_id, CmInvoice.party_id.in_(parties), CmInvoice.due_date >= lo,
                                              CmInvoice.due_date <= hi, CmInvoice.status.notin_(("paid", "written_off"))).all():
            outstanding = max(0.0, (inv.total or 0) - (inv.paid or 0) - (inv.credited or 0))
            if outstanding > 0:
                out.append({"kind": "clawback", "label": f"Clawback - invoice {inv.invoice_number or inv.id} unpaid {scheme.clawback_unpaid_days}+ days",
                            "amount": -round(outstanding * scheme.clawback_unpaid_pct / 100, 2), "evidence": {"entity_type": "invoice", "entity_id": inv.id}})
    return out


def _sla_offset(scheme: PiScheme, result: dict[str, Any]) -> list[dict[str, Any]]:
    if scheme.sla_offset_per_breach <= 0:
        return []
    breaches = 0
    for k in result["kpis"]:
        if k["key"] == "sla_met":
            breaches += sum(1 for e in k["evidence"] if "breached" in e.get("label", ""))
        if k["key"] == "sla_penalties" and k["value"]:
            breaches += int(k["value"])
    return [{"kind": "sla_offset", "label": f"SLA offset - {breaches} breach(es)", "amount": -round(breaches * scheme.sla_offset_per_breach, 2)}] if breaches else []


def _cost_of_sale(db: Session, tenant_id: int, scheme: PiScheme, payee: PiPayee, start: dt.datetime, end: dt.datetime) -> list[dict[str, Any]]:
    """A share of what the payee spent working leads in the period (time, travel, expenses), taken off the payout."""
    from app.crm_core import lead_tracking_service as lts

    pct = scheme.cost_of_sale_pct or 0.0
    if pct <= 0 or payee.kind != "staff" or payee.user_id is None:
        return []
    cost = lts.cost_of(lts.payee_stats(db, tenant_id, payee.user_id, start, end)["logs"])
    if cost <= 0:
        return []
    return [{"kind": "cost_of_sale", "label": f"Cost of sale - {pct:g}% of {scheme.currency} {cost:,.0f} spent on leads",
             "amount": -round(cost * pct / 100, 2)}]


def _statement(db: Session, tenant_id: int, scheme: PiScheme, period: PiPeriod, r: dict[str, Any], user_id: int | None) -> PiStatement:
    payee, member = r["payee"], r["member"]
    st = db.query(PiStatement).filter(PiStatement.period_id == period.id, PiStatement.payee_id == payee.id).first()
    if st is None:
        st = PiStatement(tenant_id=tenant_id, period_id=period.id, payee_id=payee.id, number="")
        db.add(st)
        db.flush()
        st.number = f"INC-{st.id:06d}"
    if st.status not in ("draft", "disputed"):
        return st  # in approval or later - not recomputed
    plan = member.plan_amount if member.plan_amount is not None else scheme.plan_amount
    start, end = _span(period)
    why = [f"Index {r['index']:g} · achievement {r['achievement']:g}%"]
    if r["index"] < scheme.index_floor:
        earned = 0.0
        why.append(f"below the index floor of {scheme.index_floor:g} - no payout")
    else:
        slab = _slab(scheme, r["achievement"])
        mode = (slab or {}).get("mode", "none")
        if mode == "pro_rata":
            earned = plan * r["achievement"] / 100
            why.append(f"slab {slab.get('from')}-{slab.get('to') or '∞'}%: pro-rata on {scheme.currency} {plan:,.0f}")
        elif mode == "multiplier":
            mult = min(float(slab.get("multiplier") or 1), scheme.cap_multiplier)
            earned = plan * mult
            why.append(f"slab {slab.get('from')}-{slab.get('to') or '∞'}%: {mult:g}× {scheme.currency} {plan:,.0f}"
                       + (" (capped)" if float(slab.get("multiplier") or 1) > scheme.cap_multiplier else ""))
        else:
            earned = 0.0
            why.append("achievement in a no-payout slab")
    adjustments = _kickers(db, tenant_id, scheme, payee, start, end) if earned > 0 else []
    adjustments += _sla_offset(scheme, r) + _clawbacks(db, tenant_id, scheme, payee, period)
    adjustments += _cost_of_sale(db, tenant_id, scheme, payee, start, end) if earned > 0 else []
    st.index_value, st.achievement_pct = r["index"], r["achievement"]
    st.earned = round(earned, 2)
    st.adjustments_json = json.dumps(adjustments, default=str)
    st.payable = round(st.earned + sum(a["amount"] for a in adjustments), 2)
    if adjustments:
        why.append(f"adjustments {sum(a['amount'] for a in adjustments):+,.0f}")
    st.explain = "; ".join(why)
    st.maker_id = user_id
    db.flush()
    return st


def statement_out(db: Session, st: PiStatement) -> dict[str, Any]:
    payee = db.get(PiPayee, st.payee_id)
    period = db.get(PiPeriod, st.period_id)
    scheme = db.get(PiScheme, period.scheme_id) if period else None
    chain = _j(scheme.approval_chain_json, []) if scheme else []
    return {"id": st.id, "number": st.number, "period_id": st.period_id, "period": _period_label(period) if period else "",
            "scheme": scheme.name if scheme else "", "currency": scheme.currency if scheme else "INR",
            "payee": payee_out(payee) if payee else None, "index": st.index_value, "achievement_pct": st.achievement_pct,
            "earned": st.earned, "adjustments": _j(st.adjustments_json, []), "payable": st.payable, "explain": st.explain,
            "status": st.status, "approvals": _j(st.approvals_json, []), "approval_chain": chain or ["an administrator"],
            "dispute_note": st.dispute_note, "payout_ref": st.payout_ref, "paid_at": st.paid_at.isoformat() if st.paid_at else None,
            "document": "debit note" if payee and payee.kind == "vendor" and st.payable < 0 else
            "GST invoice" if payee and payee.kind == "partner" else "bonus note" if payee and payee.kind == "vendor" else "payroll"}


def find_statement(db: Session, tenant_id: int, ref: Any) -> PiStatement:
    text = str(ref or "").strip().upper()
    if text.startswith("INC-"):
        st = db.query(PiStatement).filter(PiStatement.tenant_id == tenant_id, PiStatement.number == text).first()
        if st is None:
            raise ValueError(f"No incentive statement {text}")
        return st
    return _own(db, PiStatement, tenant_id, ref, "incentive statement")


# ------------------------------------------------------------------ dispute, close, approve, pay

def dispute(db: Session, tenant_id: int, st: PiStatement, user: User, reason: str) -> PiStatement:
    period = db.get(PiPeriod, st.period_id)
    payee = db.get(PiPayee, st.payee_id)
    if user.role != UserRole.admin and payee.user_id != user.id:
        raise ValueError("Only the payee (or an administrator) can dispute a statement")
    if period.status != "computed":
        raise ValueError("Disputes are raised while the period is open for them - it is " + period.status)
    if period.dispute_until and utcnow().date() > period.dispute_until:
        raise ValueError(f"The dispute window closed on {period.dispute_until:%d %b %Y}")
    if not (reason or "").strip():
        raise ValueError("Say what is wrong")
    st.status, st.dispute_note = "disputed", reason.strip()[:2000]
    db.flush()
    return st


def resolve_dispute(db: Session, tenant_id: int, st: PiStatement, note: str) -> PiStatement:
    if st.status != "disputed":
        raise ValueError(f"{st.number} isn't disputed")
    st.status = "draft"
    st.dispute_note = f"{st.dispute_note}\nResolved: {note}".strip()[:2000]
    db.flush()
    return st


def close_period(db: Session, tenant_id: int, period: PiPeriod, user_id: int | None) -> dict[str, Any]:
    """Freeze the period: its index and statements no longer change; every statement goes to approval."""
    if period.status != "computed":
        raise ValueError("Compute the period first" if period.status == "open" else f"The period is already {period.status}")
    open_disputes = db.query(PiStatement).filter(PiStatement.period_id == period.id, PiStatement.status == "disputed").all()
    if open_disputes:
        raise ValueError(f"Settle the disputes first: {', '.join(s.number for s in open_disputes)}")
    statements = db.query(PiStatement).filter(PiStatement.period_id == period.id).all()
    for st in statements:
        st.status, st.maker_id, st.approvals_json = "in_approval", user_id, "[]"
    period.status, period.closed_at = "closed", utcnow()
    db.flush()
    return {"period": period_out(period), "statements": len(statements)}


def _holds_position(db: Session, user: User, name: str) -> bool:
    from app.models.lifecycle import Position, PositionMember

    return db.query(PositionMember.id).join(Position, Position.id == PositionMember.position_id).filter(
        PositionMember.user_id == user.id, Position.tenant_id == user.tenant_id, Position.name.ilike(name)).first() is not None


def decide(db: Session, tenant_id: int, st: PiStatement, user: User, decision: str, note: str = "") -> PiStatement:
    """Maker-checker: the next step of the scheme's approval chain decides - never the person who closed the period."""
    if st.status != "in_approval":
        raise ValueError(f"{st.number} isn't waiting for approval (it is {st.status.replace('_', ' ')})")
    if decision not in ("approve", "reject"):
        raise ValueError("Approve or reject")
    if st.maker_id and st.maker_id == user.id:
        raise ValueError("Maker-checker: you closed this period, so someone else approves its statements")
    period = db.get(PiPeriod, st.period_id)
    scheme = db.get(PiScheme, period.scheme_id)
    chain = _j(scheme.approval_chain_json, [])
    done = _j(st.approvals_json, [])
    if chain:
        step = chain[len(done)]
        if not _holds_position(db, user, step):
            raise ValueError(f"{st.number} waits for the {step} - you don't hold that position")
    else:
        step = "Administrator"
        if user.role != UserRole.admin:
            raise ValueError(f"{st.number} waits for an administrator")
    if any(a.get("by") == user.id for a in done):
        raise ValueError("You approved an earlier step already - another person decides this one")
    done.append({"step": len(done) + 1, "position": step, "decision": decision, "by": user.id, "by_name": user.name,
                 "at": utcnow().isoformat(), "note": (note or "")[:500]})
    st.approvals_json = json.dumps(done)
    if decision == "reject":
        st.status = "rejected"
    elif not chain or len(done) >= len(chain):
        st.status = "approved"
    db.flush()
    return st


def pay(db: Session, tenant_id: int, period: PiPeriod) -> dict[str, Any]:
    """Pays out the approved statements: each gets a payout reference; the period is paid when nothing waits."""
    if period.status != "closed":
        raise ValueError("Close the period first" if period.status in ("open", "computed") else "This period is paid already")
    statements = db.query(PiStatement).filter(PiStatement.period_id == period.id).all()
    waiting = [s.number for s in statements if s.status == "in_approval"]
    if waiting:
        raise ValueError(f"Still waiting for approval: {', '.join(waiting)}")
    now = utcnow()
    paid = []
    for st in statements:
        if st.status == "approved":
            st.status, st.paid_at, st.payout_ref = "paid", now, f"PAY-{period.id:04d}-{st.id:06d}"
            paid.append(st)
    period.status, period.paid_at = "paid", now
    db.flush()
    return {"period": period_out(period), "paid": len(paid), "total": round(sum(s.payable for s in paid), 2)}


# ------------------------------------------------------------------ a starting set-up, when asked for

def starter(db: Session, tenant_id: int, user_id: int | None) -> dict[str, Any]:
    """Payees from this organisation's users (field engineers - users who are a technician - apart), the deck's three
    staff schemes (sales, service desk, field) with their example KPIs and weights, a sample channel partner (LCO) and
    installation vendor with their schemes and this month's report figures. Placeholder amounts - edit any of it."""
    from app.models.assurance import Technician

    if db.query(PiScheme.id).filter(PiScheme.tenant_id == tenant_id).first():
        raise ValueError("Schemes exist already - the quick start is for an empty set-up")
    engineers = {u for (u,) in db.query(Technician.user_id).filter(Technician.tenant_id == tenant_id, Technician.user_id.isnot(None),
                                                                    Technician.status != "retired").all()}
    users = db.query(User).filter(User.tenant_id == tenant_id, User.is_active.is_(True), User.role.in_((UserRole.admin, UserRole.agent))).all()
    existing = {p.user_id: p for p in db.query(PiPayee).filter(PiPayee.tenant_id == tenant_id, PiPayee.kind == "staff")}
    staff, field = [], []
    for u in users:
        p = existing.get(u.id) or save_payee(db, tenant_id, {"kind": "staff", "user_id": u.id,
                                                             "role_label": "Field engineer" if u.id in engineers else "Key-account manager",
                                                             "circle": "Karnataka"})
        (field if u.id in engineers else staff).append(p)
    partner = save_payee(db, tenant_id, {"kind": "partner", "name": "Sai Netlink (sample LCO)", "role_label": "Channel partner (LCO)", "tier": "Tier 2",
                                         "circle": "Karnataka", "gstin": "29AABCS1429B1ZB", "pan": "AABCS1429B"})
    vendor = save_payee(db, tenant_id, {"kind": "vendor", "name": "FibreWorks Pvt Ltd (sample)", "role_label": "Installation vendor", "circle": "Karnataka"})
    made = []
    plans = [
        ({"name": "Sales - Karnataka", "family": "sales", "plan_amount": 50000, "achievement_kpi": "booking", "index_floor": 70,
          "kickers": [{"name": "SD-WAN / managed security", "keywords": "sd-wan, sdwan, managed security", "amount": 2000}]}, staff),
        ({"name": "Service desk & NOC", "family": "service", "plan_amount": 15000, "index_floor": 70, "sla_offset_per_breach": 500}, staff),
        ({"name": "Field engineers", "family": "field", "plan_amount": 8000, "index_floor": 70}, field),
        ({"name": "Channel partners (LCO)", "family": "partner", "plan_amount": 200000, "index_floor": 60}, [partner]),
        ({"name": "Installation vendors", "family": "vendor", "plan_amount": 50000, "index_floor": 60, "sla_offset_per_breach": 10000}, [vendor]),
    ]
    for body, members in plans:
        s = save_scheme(db, tenant_id, body)
        if members:
            set_members(db, tenant_id, s, [{"payee_id": p.id} for p in members])
        made.append(s.name)
    # the partner's and the vendor's own reports for this month - what a feed would bring in
    pp = period_for(db, tenant_id, db.query(PiScheme).filter(PiScheme.tenant_id == tenant_id, PiScheme.family == "partner").first())
    for kpi, value, note in (("order_to_install_days", 6, "sample - LCO monthly report"), ("first_time_right", 92, "sample - LCO monthly report"),
                             ("sla_penalties", 1, "sample - 1 installation past the SLA")):
        record_measure(db, tenant_id, pp, partner.id, kpi, value, note, user_id)
    vp = period_for(db, tenant_id, db.query(PiScheme).filter(PiScheme.tenant_id == tenant_id, PiScheme.family == "vendor").first())
    for kpi, value, note in (("doa_rate", 0.8, "sample - vendor RMA report"), ("repair_turnaround_days", 9, "sample - vendor RMA report"),
                             ("sla_penalties", 2, "sample - 2 installations past the SLA")):
        record_measure(db, tenant_id, vp, vendor.id, kpi, value, note, user_id)
    db.flush()
    return {"schemes": made, "staff": len(staff), "field_engineers": len(field), "partners": 1, "vendors": 1}


# ------------------------------------------------------------------ scorecards and files

def scorecards(db: Session, tenant_id: int, period: PiPeriod, visible_user_ids: set[int] | None, user_id: int) -> dict[str, Any]:
    """The period's scorecards a user may see: everyone (None), or the users their data scope covers - always their own.
    Partners and vendors (no user of this organisation) are seen by administrators only."""
    scheme = db.get(PiScheme, period.scheme_id)
    rows = db.query(PiScore).filter(PiScore.period_id == period.id).order_by(PiScore.rank).all()
    out = []
    for s in rows:
        payee = db.get(PiPayee, s.payee_id)
        if visible_user_ids is not None and payee.user_id != user_id and (payee.user_id is None or payee.user_id not in visible_user_ids):
            continue
        trend = [{"period": _period_label(p), "index": sc.index_value} for sc, p in
                 db.query(PiScore, PiPeriod).join(PiPeriod, PiPeriod.id == PiScore.period_id)
                 .filter(PiScore.payee_id == payee.id, PiPeriod.scheme_id == scheme.id, PiPeriod.start <= period.start)
                 .order_by(PiPeriod.start.desc()).limit(6).all()][::-1]
        st = db.query(PiStatement).filter(PiStatement.period_id == period.id, PiStatement.payee_id == payee.id).first()
        out.append({"payee": payee_out(payee), "index": s.index_value, "achievement_pct": s.achievement_pct, "forecast": s.forecast_index,
                    "rank": s.rank, "rag": "green" if s.index_value >= 85 else "amber" if s.index_value >= scheme.index_floor else "red",
                    "kpis": _j(s.kpis_json, []), "trend": trend, "statement": statement_out(db, st) if st else None,
                    "computed_at": s.computed_at.isoformat() if s.computed_at else None})
    return {"scheme": scheme_out(db, scheme), "period": period_out(period), "scorecards": out}


def report(db: Session, tenant_id: int, period: PiPeriod) -> list[dict[str, Any]]:
    return [statement_out(db, s) for s in db.query(PiStatement).filter(PiStatement.period_id == period.id).order_by(PiStatement.payable.desc())]


def payout_xlsx(db: Session, tenant_id: int, period: PiPeriod) -> bytes:
    """The payout files: payroll (staff), partners' GST invoices with TDS, vendors' bonus and debit notes."""
    from app import documents

    scheme = db.get(PiScheme, period.scheme_id)
    rows = report(db, tenant_id, period)
    payable = [r for r in rows if r["status"] in ("approved", "paid")]
    payroll = [["Employee code", "Name", "Role", "Circle", "Period", "Index", "Payable", "Currency", "Statement", "Payout ref"]] + [
        [r["payee"]["employee_code"], r["payee"]["name"], r["payee"]["role_label"], r["payee"]["circle"], r["period"], r["index"], r["payable"],
         r["currency"], r["number"], r["payout_ref"]] for r in payable if r["payee"]["kind"] == "staff"]
    partners = [["Partner", "GSTIN", "PAN", "Tier", "Statement", "Taxable value", f"GST {scheme.gst_pct:g}%", "Invoice total",
                 f"TDS {scheme.tds_pct:g}%", "Net payable", "Payout ref"]]
    for r in payable:
        if r["payee"]["kind"] == "partner":
            taxable = r["payable"]
            gst = round(taxable * scheme.gst_pct / 100, 2) if r["payee"]["gstin"] else 0.0
            tds = round(taxable * scheme.tds_pct / 100, 2)
            partners.append([r["payee"]["name"], r["payee"]["gstin"], r["payee"]["pan"], r["payee"]["tier"], r["number"], taxable, gst,
                             round(taxable + gst, 2), tds, round(taxable + gst - tds, 2), r["payout_ref"]])
    vendors = [["Vendor", "GSTIN", "Statement", "Document", "Amount", "Why", "Payout ref"]] + [
        [r["payee"]["name"], r["payee"]["gstin"], r["number"], "Debit note" if r["payable"] < 0 else "Bonus note", r["payable"],
         r["explain"] + "".join(f"; {a['label']} {a['amount']:+,.0f}" for a in r["adjustments"]), r["payout_ref"]]
        for r in payable if r["payee"]["kind"] == "vendor"]
    summary = [["Payee", "Role / type", "Index", "Achievement %", "Earned", "Adjustments", "Payable", "Status"]] + [
        [r["payee"]["name"], r["payee"]["role_label"] or r["payee"]["kind_label"], r["index"], r["achievement_pct"], r["earned"],
         round(sum(a["amount"] for a in r["adjustments"]), 2), r["payable"], r["status"].replace("_", " ")] for r in rows]
    return documents.xlsx([("Incentive report", summary), ("Payroll", payroll), ("Partners - GST invoices", partners),
                           ("Vendors - notes", vendors)])


def report_pdf(db: Session, tenant_id: int, period: PiPeriod) -> bytes:
    from app import documents, report_design

    scheme = db.get(PiScheme, period.scheme_id)
    rows = report(db, tenant_id, period)
    doc = documents.Pdf(f"Incentivisation report - {scheme.name}", f"{_period_label(period)} · {period.status}", report_design.brand(db, tenant_id))
    doc.tiles([("Payees", len(rows), None), ("Payable", f"{scheme.currency} {sum(r['payable'] for r in rows):,.0f}", None),
               ("Approved", sum(1 for r in rows if r["status"] in ("approved", "paid")), None),
               ("Disputed", sum(1 for r in rows if r["status"] == "disputed"), None)])
    doc.table(["Payee", "Role / type", "Index", "Achievement", "Earned", "Adjustments", "Payable", "Status"],
              [[r["payee"]["name"], r["payee"]["role_label"] or r["payee"]["kind_label"], f"{r['index']:g}", f"{r['achievement_pct']:g}%",
                f"{r['earned']:,.0f}", "; ".join(f"{a['amount']:+,.0f} {a['kind'].replace('_', ' ')}" for a in r["adjustments"]) or "-",
                f"{r['payable']:,.0f}", r["status"].replace("_", " ")] for r in rows],
              widths=[1.3, 1.2, 0.5, 0.7, 0.8, 1.3, 0.8, 0.7], size=7.5)
    doc.subheading("How each payout was worked out")
    doc.bullets([f"{r['number']} {r['payee']['name']}: {r['explain']}" + "".join(f"; {a['label']} {a['amount']:+,.0f}" for a in r["adjustments"])
                 for r in rows])
    return doc.bytes("BRT 360 · Performance & Incentives")
