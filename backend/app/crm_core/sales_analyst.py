"""The sales analyst on the Sales Pipeline and Lead insights pages: every lead as one row of facts (where it is, who owned
it, where it came from, what it is for, how it ended, what it is worth, what it cost) - and on those facts:

  - insights(): what stands out across every combination of the fields - segments that win or convert far above or
    below the rest (tested for significance, not just ranked), people and channels that cost much more per win, slow
    cycles, pipeline concentrated in one place, the month-on-month trend, leads going stale;
  - ask(): a question in plain words turned into a pivot - rows x columns x measure, with filters, exclusions, periods
    and top N - answered with the numbers and what they say (the tenant's AI model reads it when one is set up; the
    rules read it otherwise);
  - pivot(): the cross-tab itself, the same numbers the page's explorer shows.

The leads read are only those the user may see.
"""
from __future__ import annotations

import datetime as dt
import math
import re
from collections import defaultdict
from typing import Any

from sqlalchemy.orm import Session

from app.crm_core import lead_tracking_service as lts
from app.models.crm import Lead, Opportunity, PartyProfile
from app.models.lead_tracking import LeadGeo
from app.timeutils import utcnow

NOT_SET = lts.NOT_SET
MAX_LEADS = 20000

# the fields a lead can be sliced by - (label, words that name it)
DIMENSIONS: dict[str, tuple[str, str]] = {
    "country": ("Country", r"countr(?:y|ies)|nations?"),
    "state": ("State", r"states?|provinces?"),
    "district": ("District", r"districts?"),
    "city": ("City", r"cit(?:y|ies)|towns?"),
    "locality": ("Locality", r"localit(?:y|ies)|areas?|neighbou?rhoods?|suburbs?"),
    "territory": ("Territory / region", r"territor(?:y|ies)|regions?|zones?"),
    "source": ("Source", r"sources?|channels?|lead\s+sources?"),
    "owner": ("Salesperson", r"owners?|sales\s*-?\s*(?:persons?|people|reps?|executives?|m[ae]n|team)|salespe(?:rsons?|ople)|reps?|agents?|"
                             r"account\s+managers?|users?|people|employees?"),
    "status": ("Outcome", r"outcomes?|status(?:es)?|results?"),
    "stage": ("Stage", r"stages?|steps?"),
    "product": ("Product", r"products?|offerings?|plans?|services?"),
    "segment": ("Segment", r"segments?|b2b\s+(?:vs|or|and)\s+b2c|customer\s+types?"),
    "month": ("Month created", r"months?|monthly"),
    "quarter": ("Quarter created", r"quarters?|quarterly"),
    "age_band": ("Age", r"age\s+bands?|ageing|aging|how\s+old"),
    "value_band": ("Deal size", r"deal\s+sizes?|value\s+bands?|size\s+bands?"),
    "customer": ("Customer", r"customers?|accounts?|clients?|companies"),
}
# the numbers - (label, format, words that name it); checked in order (the most specific first)
MEASURES: dict[str, tuple[str, str, str]] = {
    "cost_per_win": ("Cost per win", "money", r"cost\s+per\s+(?:win|won|deal|sale)|cost\s+of\s+(?:a|each)\s+win|acquisition\s+cost|cac\b"),
    "cost_per_lead": ("Cost per lead", "money", r"cost\s+per\s+lead"),
    "cost_of_sale_pct": ("Cost of sale %", "pct", r"cost\s+of\s+sales?|cost\s+to\s+revenue|cost\s+vs\s+(?:revenue|booking)"),
    "win_pct": ("Win rate %", "pct", r"win\s*(?:rate|ratio|%|percent(?:age)?)|success\s+rate|hit\s+rate|close\s+rate|winning|win\s+more|wins?\s+best"),
    "conversion_pct": ("Conversion %", "pct", r"conver(?:sion|t)\w*|qualification\s+rate|lead\s+to\s+(?:deal|opportunity)"),
    "avg_cycle_days": ("Avg cycle (days)", "days", r"cycle|time\s+to\s+(?:close|win)|days\s+to\s+(?:close|win)|how\s+(?:long|fast|quick)|fastest|slowest|speed"),
    "avg_age_days": ("Avg age (days)", "days", r"\bage\b|how\s+old|stale|ageing|aging"),
    "won_mrc": ("Won monthly value", "money", r"revenue|mrc|mrr|booking|booked|won\s+(?:monthly\s+|recurring\s+)?value|sales\s+value|worth\s+won|income"),
    "pipeline": ("Open pipeline", "money", r"pipeline|open\s+value|quoted|in\s+play|potential"),
    "cost": ("Total cost", "money", r"cost|spend|spent|expense|money\s+spent"),
    "hours": ("Hours worked", "num", r"hours|effort|time\s+spent|time\s+worked"),
    "km": ("Km travelled", "num", r"\bkm\b|kilomet\w+|travel\w*|distance"),
    "won": ("Won", "num", r"\bwins?\b|\bwon\b"),
    "lost": ("Lost", "num", r"\blost\b|\blosses\b"),
    "rejected": ("Rejected", "num", r"\brejected\b|\brejections?\b|disqualified"),
    "open": ("Open", "num", r"\bopen\b|\bactive\b"),
    "leads": ("Leads", "num", r"leads?|count|number|how\s+many|volume"),
}
DEFAULT_MEASURE = "leads"
_INSIGHT_DIMS = ("source", "territory", "owner", "state", "district", "city", "product", "segment")
_PAIR_DIMS = ("source", "territory", "owner", "state", "city", "product", "segment")


# ------------------------------------------------------------------ the facts


def _band(v: float | None, cuts: tuple[float, ...], labels: tuple[str, ...]) -> str:
    if v is None:
        return NOT_SET
    for cut, label in zip(cuts, labels):
        if v < cut:
            return label
    return labels[-1]


def facts(db: Session, tenant_id: int, lead_ids: set[int] | None, as_of: Any = None) -> dict[str, Any]:
    """Every lead the user may see, as it stood at `as_of` - one flat row each."""
    as_of_dt = lts._as_dt(as_of, end_of_day=True) or utcnow()
    q = db.query(Lead).filter(Lead.tenant_id == tenant_id, Lead.created_at <= as_of_dt)
    if lead_ids is not None:
        q = q.filter(Lead.id.in_(lead_ids or {-1}))
    leads = q.order_by(Lead.id.desc()).limit(MAX_LEADS).all()
    placed = {i for (i,) in db.query(LeadGeo.lead_id).filter(LeadGeo.tenant_id == tenant_id)}
    for lead in [l for l in leads if l.id not in placed][:200]:  # placed once; a big back-log fills on later runs
        # a lead that can't be placed now (the GIS down, the same lead placed by another request at the same moment) is
        # tried again on a later read - never a reason for the read to fail
        try:
            with db.begin_nested():
                lts.refresh_geo(db, tenant_id, lead)
        except Exception:  # noqa: BLE001
            continue
    book = lts._Book(db, tenant_id, leads)
    ids = {w.user_id for ws in book.work.values() for w in ws} | {book.current_owner(l) or 0 for l in leads} \
        | {h.to_user_id for hs in book.handovers.values() for h in hs if h.to_user_id}
    names = lts._names(db, {i for i in ids if i})
    lead_ids_all = [l.id for l in leads]
    products: dict[int, str] = {}
    for chunk in range(0, len(lead_ids_all), 900):
        for lid, name in (db.query(Opportunity.lead_id, Opportunity.offering_name)
                          .filter(Opportunity.lead_id.in_(lead_ids_all[chunk:chunk + 900])).order_by(Opportunity.id)):
            if name:
                products[lid] = name
    party_ids = list({l.party_id for l in leads})
    segments: dict[int, str] = {}
    for chunk in range(0, len(party_ids), 900):
        segments.update({pid: seg for pid, seg in db.query(PartyProfile.party_id, PartyProfile.segment)
                         .filter(PartyProfile.party_id.in_(party_ids[chunk:chunk + 900])) if seg})
    rows = []
    for lead in leads:
        r = lts._lead_row(book, lead, as_of_dt, names)
        created = lead.created_at
        value = r["won_mrc"] or r["pipeline"]
        rows.append({
            "lead_id": r["lead_id"], "customer": r["customer"] or NOT_SET, "created_at": r["created_at"], "closed_at": r["closed_at"],
            "country": r["country"] or NOT_SET, "state": r["state"] or NOT_SET, "district": r["district"] or NOT_SET,
            "city": r["city"] or NOT_SET, "locality": r["locality"] or NOT_SET, "territory": r["territory"] or NOT_SET,
            "source": r["source"] or NOT_SET, "owner": r["owner"] or NOT_SET, "status": r["status"], "stage": r["stage"] or NOT_SET,
            "product": products.get(lead.id) or lead.interested_offering_name or NOT_SET, "segment": segments.get(lead.party_id) or NOT_SET,
            "month": created.strftime("%Y-%m"), "quarter": f"{created.year}-Q{(created.month - 1) // 3 + 1}",
            "age_band": _band(r["age_days"], (7, 30, 90, 1e9), ("Under a week", "1-4 weeks", "1-3 months", "Over 3 months")),
            "value_band": _band(value or None, (10000, 50000, 200000, 1e18), ("Under 10k", "10k-50k", "50k-2L", "Over 2L")) if value else "No value yet",
            "opportunity_id": r["opportunity_id"], "cycle_days": r["cycle_days"], "age_days": r["age_days"],
            "pipeline": r["pipeline"], "won_mrc": r["won_mrc"], "hours": r["hours"], "km": r["km"], "cost": r["cost"],
            "labour_cost": r["labour_cost"], "travel_cost": r["travel_cost"], "other_cost": r["other_cost"],
        })
    return {"as_of": as_of_dt.isoformat(), "currency": lts.rate_for(db, tenant_id, None)["currency"], "rows": rows,
            "truncated": len(leads) >= MAX_LEADS,
            "dimensions": {k: v[0] for k, v in DIMENSIONS.items()}, "measures": {k: {"label": v[0], "fmt": v[1]} for k, v in MEASURES.items()}}


# ------------------------------------------------------------------ the numbers


def stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Every measure for a set of leads (the same as lead_tracking_service._stats, plus the average age)."""
    out = lts._stats(rows)
    ages = [r["age_days"] for r in rows if r["status"] in ("open", "converted") and r.get("age_days") is not None]
    out["avg_age_days"] = round(sum(ages) / len(ages), 1) if ages else None
    out["closed"] = out["won"] + out["lost"] + out["rejected"]
    return out


def _matches(r: dict[str, Any], flt: dict[str, Any]) -> bool:
    field, op = flt["field"], flt.get("op", "in")
    if field == "created":
        d = r["created_at"][:10]
        return (not flt.get("from") or d >= flt["from"]) and (not flt.get("to") or d <= flt["to"])
    vals = {str(v).lower() for v in (flt.get("values") or [])}
    hit = str(r.get(field) or NOT_SET).lower() in vals
    return hit if op == "in" else not hit


def apply_filters(rows: list[dict[str, Any]], filters: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for f in filters or []:
        rows = [r for r in rows if _matches(r, f)]
    return rows


def pivot(rows: list[dict[str, Any]], spec: dict[str, Any]) -> dict[str, Any]:
    """rows x cols of every measure; spec = {rows, cols, measure, filters, top, order}."""
    rows = apply_filters(rows, spec.get("filters") or [])
    rd, cd, measure = spec.get("rows"), spec.get("cols"), spec.get("measure") or DEFAULT_MEASURE
    by_row: dict[str, list] = defaultdict(list)
    cells: dict[tuple[str, str], list] = defaultdict(list)
    by_col: dict[str, list] = defaultdict(list)
    for r in rows:
        rk = str(r.get(rd) or NOT_SET) if rd else "All"
        ck = str(r.get(cd) or NOT_SET) if cd else "All"
        by_row[rk].append(r)
        by_col[ck].append(r)
        cells[(rk, ck)].append(r)
    row_stats = {k: stats(v) for k, v in by_row.items()}
    order = spec.get("order") or "desc"
    keyed = lambda k: (row_stats[k].get(measure) is None, -(row_stats[k].get(measure) or 0) if order == "desc" else (row_stats[k].get(measure) or 0), k)  # noqa: E731
    row_keys = sorted(by_row, key=(lambda k: k) if rd in ("month", "quarter") else keyed)
    if spec.get("top"):
        row_keys = row_keys[: int(spec["top"])]
    col_keys = sorted(by_col, key=lambda k: (k == NOT_SET, -len(by_col[k]), k))[:24] if cd else ["All"]
    return {
        "rows_dim": rd, "cols_dim": cd, "measure": measure, "row_keys": row_keys, "col_keys": col_keys,
        "cells": {f"{rk}␟{ck}": stats(cells[(rk, ck)]) for rk in row_keys for ck in col_keys if (rk, ck) in cells},
        "row_totals": {k: row_stats[k] for k in row_keys}, "col_totals": {k: stats(by_col[k]) for k in col_keys},
        "total": stats(rows), "leads": len(rows),
    }


def _fmt(v: Any, fmt: str, currency: str = "INR") -> str:
    if v is None:
        return "-"
    if fmt == "pct":
        return f"{v:.0f}%"
    if fmt == "days":
        return f"{v:.0f} days"
    if fmt == "money":
        sym = "₹" if currency == "INR" else f"{currency} "
        a = abs(v)
        return f"{sym}{v / 1e7:.2f} Cr" if a >= 1e7 else f"{sym}{v / 1e5:.2f} L" if a >= 1e5 else f"{sym}{v:,.0f}"
    return f"{v:,.0f}" if float(v).is_integer() else f"{v:,.1f}"


# ------------------------------------------------------------------ what stands out


def _z(p: float, base: float, n: int) -> float:
    if n <= 0 or base <= 0 or base >= 1:
        return 0.0
    return (p - base) / math.sqrt(base * (1 - base) / n)


def _label(dims: tuple[str, ...], keys: tuple[str, ...]) -> str:
    return " · ".join(f"{DIMENSIONS[d][0]} {k}" if d in ("month", "quarter") else k for d, k in zip(dims, keys))


def insights(data: dict[str, Any], limit: int = 14) -> list[dict[str, Any]]:
    rows, cur = data["rows"], data["currency"]
    found: list[dict[str, Any]] = []
    if not rows:
        return []
    total = stats(rows)
    closed_n = total["closed"]
    base_win = total["won"] / closed_n if closed_n else None
    base_conv = (total["converted"] + total["won"] + total["lost"]) / total["leads"] if total["leads"] else None

    def add(kind: str, tone: str, title: str, text: str, score: float, spec: dict[str, Any], members: list | None = None) -> None:
        found.append({"kind": kind, "tone": tone, "title": title, "text": text, "score": round(score, 2), "pivot": spec,
                      "_same": (kind, frozenset(r["lead_id"] for r in members)) if members is not None else (kind, title)})

    # every segment and every pair of segments: who wins and converts far above or below the rest
    groups: list[tuple[tuple[str, ...], tuple[str, ...], list]] = []
    for d in _INSIGHT_DIMS:
        for k, members in lts._bucket(rows, d).items():
            if k != NOT_SET:
                groups.append(((d,), (k,), members))
    single_rate: dict[tuple[str, str], tuple[float | None, float | None]] = {}
    for dims, keys, members in groups:
        s = stats(members)
        single_rate[(dims[0], keys[0])] = (s["won"] / s["closed"] if s["closed"] else None,
                                           (s["converted"] + s["won"] + s["lost"]) / s["leads"] if s["leads"] else None)
    for i, a in enumerate(_PAIR_DIMS):
        for b in _PAIR_DIMS[i + 1:]:
            pairs: dict[tuple[str, str], list] = defaultdict(list)
            for r in rows:
                ka, kb = str(r.get(a) or NOT_SET), str(r.get(b) or NOT_SET)
                if ka != NOT_SET and kb != NOT_SET:
                    pairs[(ka, kb)].append(r)
            for (ka, kb), members in pairs.items():
                groups.append(((a, b), (ka, kb), members))
    min_closed = max(5, math.ceil(0.02 * closed_n))
    min_leads = max(8, math.ceil(0.02 * total["leads"]))
    for dims, keys, members in groups:
        s = stats(members)
        weight = 1.0 if len(dims) == 1 else 0.85
        spec = {"rows": dims[0], "cols": dims[1] if len(dims) > 1 else None, "filters": [], "measure": "win_pct"}
        if base_win is not None and s["closed"] >= min_closed:
            p = s["won"] / s["closed"]
            z = _z(p, base_win, s["closed"])
            # a pair is news only when it differs from both of its parts
            parts_ok = len(dims) == 1 or all(abs(p - (single_rate.get((d, k)) or (None, None))[0]) >= 0.12
                                             for d, k in zip(dims, keys) if (single_rate.get((d, k)) or (None, None))[0] is not None)
            if abs(z) >= 2 and abs(p - base_win) >= 0.1 and parts_ok:
                good = p > base_win
                add("win", "good" if good else "bad", f"{_label(dims, keys)} {'wins' if good else 'loses'} far more often",
                    f"{_label(dims, keys)}: {round(100 * p)}% of closed leads won ({s['won']} of {s['closed']}) against {round(100 * base_win)}% overall."
                    + (" Do more of what works here." if good else " Look at why these are lost."),
                    abs(z) * weight, spec, members)
        if base_conv is not None and s["leads"] >= min_leads:
            p = (s["converted"] + s["won"] + s["lost"]) / s["leads"]
            z = _z(p, base_conv, s["leads"])
            parts_ok = len(dims) == 1 or all(abs(p - (single_rate.get((d, k)) or (None, None))[1]) >= 0.12
                                             for d, k in zip(dims, keys) if (single_rate.get((d, k)) or (None, None))[1] is not None)
            if abs(z) >= 2.5 and abs(p - base_conv) >= 0.12 and parts_ok:
                good = p > base_conv
                add("conversion", "good" if good else "bad", f"{_label(dims, keys)} {'converts' if good else 'rarely converts'} to deals",
                    f"{_label(dims, keys)}: {round(100 * p)}% of {s['leads']} leads became an opportunity, against {round(100 * base_conv)}% overall.",
                    abs(z) * weight * 0.9, {**spec, "measure": "conversion_pct"}, members)

    # cost per win and cycle time - by salesperson, source and product
    for d in ("owner", "source", "product", "territory"):
        for k, members in lts._bucket(rows, d).items():
            if k == NOT_SET:
                continue
            s = stats(members)
            if s["won"] >= 3 and total["cost_per_win"] and s["cost_per_win"]:
                ratio = s["cost_per_win"] / total["cost_per_win"]
                if ratio >= 1.5 or ratio <= 0.6:
                    add("cost", "bad" if ratio > 1 else "good", f"{k}: {'costly' if ratio > 1 else 'efficient'} wins",
                        f"Each win with {DIMENSIONS[d][0].lower()} {k} costs {_fmt(s['cost_per_win'], 'money', cur)} - "
                        f"{ratio:.1f}× the average of {_fmt(total['cost_per_win'], 'money', cur)} ({s['won']} wins).",
                        1.5 + abs(math.log(ratio)) * 2, {"rows": d, "cols": None, "filters": [], "measure": "cost_per_win"}, members)
            if s["won"] >= 3 and total["avg_cycle_days"] and s["avg_cycle_days"]:
                ratio = s["avg_cycle_days"] / total["avg_cycle_days"]
                if ratio >= 1.4 or ratio <= 0.65:
                    add("cycle", "bad" if ratio > 1 else "good", f"{k}: {'slow' if ratio > 1 else 'fast'} to close",
                        f"Leads with {DIMENSIONS[d][0].lower()} {k} take {s['avg_cycle_days']:.0f} days to win, against {total['avg_cycle_days']:.0f} on average.",
                        1.2 + abs(math.log(ratio)) * 2, {"rows": d, "cols": None, "filters": [], "measure": "avg_cycle_days"}, members)

    # where the open pipeline sits
    if total["pipeline"]:
        for d in ("owner", "source", "state", "city", "product", "segment"):
            b = lts._bucket([r for r in rows if r["status"] in ("open", "converted")], d)
            if len(b) < 3:
                continue
            top_k, top_rows = max(b.items(), key=lambda kv: sum(r["pipeline"] for r in kv[1]))
            share = sum(r["pipeline"] for r in top_rows) / total["pipeline"]
            if share >= 0.4 and top_k != NOT_SET:
                add("concentration", "warn", f"{round(100 * share)}% of the pipeline is with {top_k}",
                    f"{_fmt(sum(r['pipeline'] for r in top_rows), 'money', cur)} of the {_fmt(total['pipeline'], 'money', cur)} open pipeline sits with "
                    f"{DIMENSIONS[d][0].lower()} {top_k} - a single point of risk.", 2 + 3 * share,
                    {"rows": d, "cols": None, "filters": [{"field": "status", "op": "in", "values": ["open", "converted"]}], "measure": "pipeline"})
                break

    # the trend - leads and wins month on month
    months = sorted({r["month"] for r in rows})
    if len(months) >= 2:
        now_m, prev_m = months[-1], months[-2]
        n_now = sum(1 for r in rows if r["month"] == now_m)
        n_prev = sum(1 for r in rows if r["month"] == prev_m)
        today = dt.date.fromisoformat(data["as_of"][:10])
        part = today.day / 30 if now_m == today.strftime("%Y-%m") else 1.0
        if n_prev >= 5:
            pace = n_now / max(part, 0.1)
            change = (pace - n_prev) / n_prev
            if abs(change) >= 0.2:
                add("trend", "good" if change > 0 else "bad", f"New leads {'up' if change > 0 else 'down'} {abs(round(100 * change))}%",
                    f"{n_now} leads so far in {now_m}" + (f" (on pace for about {round(pace)})" if part < 1 else "") + f", against {n_prev} in {prev_m}.",
                    1.5 + abs(change) * 2, {"rows": "month", "cols": None, "filters": [], "measure": "leads"})

    # going stale
    stale = [r for r in rows if r["status"] in ("open", "converted") and (r.get("age_days") or 0) > 30]
    if stale:
        b = lts._bucket(stale, "owner")
        worst = max(b.items(), key=lambda kv: len(kv[1]))
        add("stale", "warn", f"{len(stale)} open leads older than 30 days",
            f"{len(stale)} leads have been open for over a month ({_fmt(sum(r['pipeline'] for r in stale), 'money', cur)} quoted); "
            f"the most are with {worst[0]} ({len(worst[1])}).", 1.5 + min(3.0, len(stale) / max(1, total["leads"]) * 10),
            {"rows": "owner", "cols": "age_band", "filters": [{"field": "status", "op": "in", "values": ["open", "converted"]}], "measure": "leads"})
    unplaced = sum(1 for r in rows if r["state"] == NOT_SET and r["city"] == NOT_SET)
    if unplaced and unplaced / len(rows) >= 0.2:
        add("data", "info", f"{unplaced} leads have no location", f"{unplaced} of {len(rows)} leads have no state or city - add the customers' "
            "service addresses so the geography numbers are complete.", 1.0, {"rows": "state", "cols": None, "filters": [], "measure": "leads"})

    # the strongest first; one finding per set of leads (Chennai the city and Chennai the district are the same
    # leads); no more than three of a kind and tone, so the losing segments show beside the winning ones
    found.sort(key=lambda f: -f["score"])
    out, per_kind, seen = [], defaultdict(int), set()
    for f in found:
        same = f.pop("_same")
        if same in seen or per_kind[(f["kind"], f["tone"])] >= 3:
            continue
        seen.add(same)
        out.append(f)
        per_kind[(f["kind"], f["tone"])] += 1
        if len(out) >= limit:
            break
    return out


# ------------------------------------------------------------------ a question


_NEGATE = re.compile(r"\b(?:excluding|exclude|except(?:\s+for)?|other\s+than|apart\s+from|without|not\s+(?:in|from|by|for|of|with)|but\s+not|leaving\s+out|minus)\s+"
                     r"([a-z0-9 .&'-]+?)(?=$|[,;?.!]|\s+(?:and|by|per|in|for|from|with|this|last|since|during|top|vs|versus|compared)\b)", re.I)


def _month_range(text: str, today: dt.date) -> tuple[str | None, str | None, str | None]:
    """(from, to, said) of the creation period a question names."""
    from app.timeutils import named_period

    low = text.lower()
    a, b, said = named_period(low, today)
    if a or b:
        return a, b, said
    # a calendar quarter: "Q3", "q2 2026", "third quarter", "2nd quarter of 2025"
    m = re.search(r"\bq([1-4])(?:\s*(?:of\s+)?'?(20\d\d|\d\d))?\b|\b(first|second|third|fourth|1st|2nd|3rd|4th)\s+quarter(?:\s+(?:of\s+)?(20\d\d))?\b", low)
    if m:
        q = int(m.group(1)) if m.group(1) else {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4}[m.group(3)]
        y_said = m.group(2) or m.group(4)
        y = (2000 + int(y_said) if len(y_said) == 2 else int(y_said)) if y_said else (today.year if dt.date(today.year, 3 * q - 2, 1) <= today else today.year - 1)
        end = dt.date(y + (q == 4), (3 * q) % 12 + 1, 1) - dt.timedelta(days=1)
        return dt.date(y, 3 * q - 2, 1).isoformat(), end.isoformat(), m.group(0)
    m = re.search(r"\b(?:last|past)\s+(\d+)\s+(day|week|month)s?\b", low)
    if m:
        days = int(m.group(1)) * {"day": 1, "week": 7, "month": 30}[m.group(2)]
        return (today - dt.timedelta(days=days - 1)).isoformat(), today.isoformat(), m.group(0)
    q_start = dt.date(today.year, (today.month - 1) // 3 * 3 + 1, 1)
    for words, a, b in (
        ("today", today, today), ("yesterday", today - dt.timedelta(days=1), today - dt.timedelta(days=1)),
        ("this week", today - dt.timedelta(days=today.weekday()), today),
        ("last week", today - dt.timedelta(days=today.weekday() + 7), today - dt.timedelta(days=today.weekday() + 1)),
        ("this month", today.replace(day=1), today),
        ("last month", (today.replace(day=1) - dt.timedelta(days=1)).replace(day=1), today.replace(day=1) - dt.timedelta(days=1)),
        ("this quarter", q_start, today),
        ("last quarter", (q_start - dt.timedelta(days=1)).replace(day=1, month=((q_start - dt.timedelta(days=1)).month - 1) // 3 * 3 + 1),
         q_start - dt.timedelta(days=1)),
        ("this year", dt.date(today.year, 1, 1), today), ("year to date", dt.date(today.year, 1, 1), today),
        ("last year", dt.date(today.year - 1, 1, 1), dt.date(today.year - 1, 12, 31)),
    ):
        if re.search(rf"\b{words}\b", low):
            return a.isoformat(), b.isoformat(), words
    return None, None, None


def _values_said(rows: list[dict[str, Any]], low: str) -> dict[str, list[str]]:
    """The field values a text names - "karnataka", "referral", "asha mehta" - longest first, whole words only."""
    found: dict[str, list[str]] = {}
    taken: list[tuple[int, int]] = []
    candidates: list[tuple[int, str, str]] = []
    for d in DIMENSIONS:
        if d in ("month", "quarter", "age_band", "value_band"):
            continue
        for v in {str(r.get(d)) for r in rows}:
            if v and v != NOT_SET and len(v) >= 3 and v.lower() not in ("all", "other", "none", "open", "won", "lost", "lead", "new"):
                candidates.append((len(v), d, v))
    for _, d, v in sorted(candidates, key=lambda c: -c[0]):
        for m in re.finditer(rf"(?<![\w-]){re.escape(v.lower())}(?![\w-])", low):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue
            taken.append((m.start(), m.end()))
            found.setdefault(d, [])
            if v not in found[d]:
                found[d].append(v)
    # a salesperson by one of their names - "Sahil", "Mehta" - when it names exactly one of them
    names: dict[str, set[str]] = defaultdict(set)
    for v in {str(r.get("owner")) for r in rows}:
        if v and v != NOT_SET:
            for part in re.findall(r"[a-z][a-z.'-]{2,}", v.lower()):
                names[part].add(v)
    for part, owners in names.items():
        if len(owners) != 1 or part in _STOP or part in _NOT_NAMES:
            continue
        for m in re.finditer(rf"(?<![\w-]){re.escape(part)}(?![\w-])", low):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue
            taken.append((m.start(), m.end()))
            v = next(iter(owners))
            found.setdefault("owner", [])
            if v not in found["owner"]:
                found["owner"].append(v)
    return found


# words that are never read as part of a salesperson's name
_NOT_NAMES = set("""sales team north south east west central admin user manager executive head lead leads rate cost city state
won lost open new top best worst high low""".split())


def _dims_said(low: str, filtered: set[str]) -> list[str]:
    """The fields to break the numbers down by: "by state and source", "city-wise", "per salesperson", "which product ..."."""
    out: list[tuple[int, str]] = []
    for d, (_, words) in DIMENSIONS.items():
        pats = [rf"\b(?:by|per|across|each|every|for\s+each|split\s+by|broken\s+down\s+by|grouped\s+by|vs|versus|and|which|what|who|top\s+\d+|best|worst)\s+"
                rf"(?:the\s+|their\s+|our\s+|sales\s+)?(?:{words})\b", rf"\b(?:{words})\s*-?\s*wise\b", rf"\b(?:{words})\s+(?:by|vs|versus|x|×)\s+"]
        for p in pats:
            m = re.search(p, low)
            if m:
                out.append((m.start(), d))
                break
    # "who" means a person
    if re.search(r"^\s*who\b", low) and "owner" not in [d for _, d in out]:
        out.append((0, "owner"))
    seen: list[str] = []
    for _, d in sorted(out):
        if d not in seen and not (d in filtered and len(out) > 1):
            seen.append(d)
    if "customer" in seen and len(seen) > 1 and not re.search(r"\b(?:by|per)\s+(?:customers?|accounts?|clients?)\b", low):
        seen.remove("customer")  # "customers in Karnataka by city" is about leads
    return seen[:2]


def _measure_said(low: str) -> str | None:
    for k, (_, _, words) in MEASURES.items():
        if re.search(rf"(?:{words})", low):
            return k
    return None


def _rules(rows: list[dict[str, Any]], text: str, today: dt.date) -> dict[str, Any]:
    low = " ".join(re.sub(r"(\w)['’]s\b", r"\1", text.lower()).split())  # "sahil's win rate" -> "sahil win rate"
    notes: list[str] = []
    filters: list[dict[str, Any]] = []
    # "this month vs last month", "this quarter compared with the previous one": both periods, side by side
    side_by_side = None
    m = re.search(r"\bthis\s+(week|month|quarter|year)\s+(?:vs\.?|versus|compared\s+(?:to|with)|against|and)\s+(?:the\s+)?(?:last|previous|prior)"
                  r"(?:\s+(?:week|month|quarter|year|one))?\b", low)
    if m:
        unit = m.group(1)
        start = {"week": today - dt.timedelta(days=today.weekday() + 7), "month": (today.replace(day=1) - dt.timedelta(days=1)).replace(day=1),
                 "quarter": _month_range("last quarter", today)[0], "year": dt.date(today.year - 1, 1, 1)}[unit]
        start = start if isinstance(start, str) else start.isoformat()
        filters.append({"field": "created", "from": start, "to": today.isoformat()})
        notes.append(f"Created this {unit} and last {unit}")
        side_by_side = {"week": "month", "month": "month", "quarter": "quarter", "year": "quarter"}[unit]
        low = low.replace(m.group(0), " ")
    # exclusions first: "excluding North", "not from referral"
    rest = low
    for m in _NEGATE.finditer(low):
        said = _values_said(rows, m.group(1))
        for d, vals in said.items():
            filters.append({"field": d, "op": "not_in", "values": vals})
            notes.append(f"Leaving out {DIMENSIONS[d][0].lower()} {', '.join(vals)}")
        if said:
            rest = rest.replace(m.group(0), " ")
    for d, vals in _values_said(rows, rest).items():
        filters.append({"field": d, "op": "in", "values": vals})
        notes.append(f"Only {DIMENSIONS[d][0].lower()} {' or '.join(vals)}")
    a, b, said = _month_range(rest, today) if side_by_side is None else (None, None, None)
    if a or b:
        filters.append({"field": "created", "from": a, "to": b})
        notes.append(f"Created {said}")
    measure = _measure_said(rest) or DEFAULT_MEASURE
    # an outcome said as a filter ("won leads by city" - count them; "win rate of open leads" makes no sense)
    if not any(f["field"] == "status" for f in filters):
        for word, st in ((r"\bwon\b", ["won"]), (r"\blost\b", ["lost"]), (r"\brejected\b", ["rejected"]),
                         (r"\b(?:open|active|live|in\s+progress)\b", ["open", "converted"])):
            if re.search(word, rest) and measure not in ("win_pct", "conversion_pct", "won", "lost", "rejected", "open") \
                    and not re.search(r"\bopen\s+pipeline\b", rest):
                filters.append({"field": "status", "op": "in", "values": st})
                notes.append(f"Only {'open' if 'open' in st else st[0]} leads")
                break
    # a field pinned to one value ("in Karnataka") is not worth breaking down by; one with a value left out still is
    dims = _dims_said(rest, {f["field"] for f in filters if f.get("op") == "in" and len(f.get("values") or []) == 1})
    top = re.search(r"\b(?:top|best|bottom|worst|lowest|highest)\s+(\d+)\b", rest)
    order = "asc" if re.search(r"\b(?:bottom|worst|lowest|least|fewest|slowest|cheapest|smallest)\b", rest) else "desc"
    if measure in ("cost_per_win", "cost_per_lead", "cost_of_sale_pct", "avg_cycle_days") and re.search(r"\b(?:best|most\s+efficient|fastest|cheapest)\b", rest):
        order = "asc"
    if not dims and re.search(r"\b(?:which|who|what|top|best|worst|compare|comparison|rank)\b", rest):
        dims = ["owner"] if re.search(r"\bwho\b", rest) else []
    if not dims:  # "Pune vs Bangalore", "Sahil and Asha": two values named - side by side
        named = next((f["field"] for f in filters if f.get("op") == "in" and f["field"] != "created" and len(f.get("values") or []) >= 2), None)
        if named:
            dims = [named]
    if re.search(r"\b(?:trend|over\s+time|month\s+on\s+month|monthly|each\s+month)\b", rest) and "month" not in dims:
        dims = ["month", *dims][:2]
    if side_by_side and side_by_side not in dims:
        dims = [side_by_side, *dims][:2]
    notes.insert(0, f"Measure: {MEASURES[measure][0]}")
    if dims:
        notes.insert(1, "By " + " and ".join(DIMENSIONS[d][0].lower() for d in dims))
    return {"rows": dims[0] if dims else None, "cols": dims[1] if len(dims) > 1 else None, "measure": measure, "filters": filters,
            "top": int(top.group(1)) if top else None, "order": order, "understood": notes, "by": "rules"}


_PROMPT = (
    "You turn a sales manager's question about their leads into a pivot over a table with one row per lead. Answer with JSON only: "
    '{"rows": "<dimension or null>", "cols": "<second dimension or null>", "measure": "<measure>", '
    '"filters": [{"field": "<dimension>", "op": "in|not_in", "values": ["<exact value>", ...]}], '
    '"created_from": "YYYY-MM-DD or null", "created_to": "YYYY-MM-DD or null", "top": <int or null>, "order": "desc|asc"}. '
    "Use only the dimensions, measures and values listed; status values are open, converted, won, lost, rejected."
)


def _ai(db: Session, tenant_id: int, rows: list[dict[str, Any]], text: str, today: dt.date) -> dict[str, Any] | None:
    from app.crm_core import llm

    target = llm.resolve(db, tenant_id)
    if target is None:
        return None
    values = []
    for d in DIMENSIONS:
        if d in ("customer", "locality"):
            continue  # names of customers stay out of the prompt
        vals = sorted({str(r.get(d)) for r in rows if r.get(d) and r.get(d) != NOT_SET})
        values.append(f"{d} ({DIMENSIONS[d][0]}): {', '.join(vals[:40])}{' ...' if len(vals) > 40 else ''}")
    ms = "; ".join(f"{k} ({v[0]})" for k, v in MEASURES.items())
    try:
        with llm.budget(30):
            got = llm.chat_json(target, _PROMPT, f"Today: {today.isoformat()}\nDimensions and their values:\n" + "\n".join(values)
                                + f"\nMeasures: {ms}\n\nQuestion: {text}", max_tokens=500)
    except Exception:  # noqa: BLE001 - the rules read it instead
        return None
    if not isinstance(got, dict):
        return None
    rd, cd, measure = got.get("rows"), got.get("cols"), got.get("measure")
    if (rd and rd not in DIMENSIONS) or (cd and cd not in DIMENSIONS) or measure not in MEASURES:
        return None
    filters = []
    for f in got.get("filters") or []:
        if isinstance(f, dict) and (f.get("field") in DIMENSIONS or f.get("field") == "status") and f.get("values"):
            filters.append({"field": f["field"], "op": "not_in" if f.get("op") == "not_in" else "in", "values": [str(v) for v in f["values"]][:30]})
    if got.get("created_from") or got.get("created_to"):
        filters.append({"field": "created", "from": got.get("created_from"), "to": got.get("created_to")})
    return {"rows": rd or None, "cols": cd or None, "measure": measure, "filters": filters,
            "top": int(got["top"]) if str(got.get("top") or "").isdigit() else None,
            "order": "asc" if got.get("order") == "asc" else "desc", "understood": [f"Read by {target.label}"], "by": target.label}


def _narrate(p: dict[str, Any], cur: str) -> list[str]:
    measure = p["measure"]
    label, fmt = MEASURES[measure][0], MEASURES[measure][1]
    t = p["total"]
    out = [f"{p['leads']:,} leads; {label.lower()} {_fmt(t.get(measure), fmt, cur)} overall"
           + (f" ({t['won']} won, {t['lost']} lost, {t['rejected']} rejected, {t['open'] + t['converted']} still open)." if p["leads"] else ".")]
    rd = p["rows_dim"]
    if not rd or not p["row_keys"]:
        return out
    ranked = [k for k in p["row_keys"] if p["row_totals"][k].get(measure) is not None and k != NOT_SET]
    big = [k for k in ranked if p["row_totals"][k]["leads"] >= 3] or ranked
    if big:
        hi = max(big, key=lambda k: p["row_totals"][k][measure])
        lo = min(big, key=lambda k: p["row_totals"][k][measure])
        dl = DIMENSIONS[rd][0].lower()
        out.append(f"Highest {dl}: {hi} at {_fmt(p['row_totals'][hi][measure], fmt, cur)} ({p['row_totals'][hi]['leads']} leads).")
        if lo != hi:
            out.append(f"Lowest: {lo} at {_fmt(p['row_totals'][lo][measure], fmt, cur)} ({p['row_totals'][lo]['leads']} leads).")
        if fmt in ("num", "money") and measure not in ("cost_per_win", "cost_per_lead") and t.get(measure):
            share = (p["row_totals"][hi][measure] or 0) / t[measure]
            if share >= 0.3 and len(ranked) > 2:
                out.append(f"{hi} alone holds {round(100 * share)}% of the {label.lower()}.")
    if p["cols_dim"] and p["cells"]:
        best = max(((k, v) for k, v in p["cells"].items() if v.get(measure) is not None and v["leads"] >= 3),
                   key=lambda kv: kv[1][measure], default=None)
        if best:
            rk, ck = best[0].split("␟")
            out.append(f"Best combination: {rk} × {ck} at {_fmt(best[1][measure], fmt, cur)} ({best[1]['leads']} leads).")
    return out


_EXPLAIN = (
    "You are a sales operations analyst at a telecom operator. From the facts of a pipeline report, write what a sales manager should "
    "know and do. Answer with JSON only: {\"headline\": \"<one sentence>\", \"insights\": [\"<what the numbers say>\", ...], "
    "\"actions\": [\"<a concrete next step>\", ...], \"risks\": [\"<what could go wrong>\", ...]}. Use only the facts given; name the "
    "segments, people and numbers."
)


def explain(db: Session, tenant_id: int, title: str, facts: list[str], use_ai: bool = True) -> dict[str, Any]:
    """The facts of a pivot or of the insights, read out as what they mean and what to do - by the tenant's AI model when one
    is set up, by rules otherwise."""
    from app.crm_core import llm

    facts = [str(f)[:400] for f in facts if f][:30]
    target = llm.resolve(db, tenant_id) if use_ai else None
    note = "No AI model is set up (Admin → AI) - these are the computed facts and standard next steps"
    if target is not None:
        try:
            with llm.budget(45):
                got = llm.chat_json(target, _EXPLAIN, f"Report: {title}\nFacts:\n- " + "\n- ".join(facts), temperature=0.2, max_tokens=700)
            return {"headline": str(got.get("headline") or ""), "insights": [str(x) for x in got.get("insights") or []][:6],
                    "actions": [str(x) for x in got.get("actions") or []][:5], "risks": [str(x) for x in got.get("risks") or []][:4], "by": target.label}
        except (llm.LlmUnavailable, AttributeError, TypeError) as exc:
            note = f"AI model not used ({str(exc)[:120]})"
    text = " ".join(facts).lower()
    actions = []
    if re.search(r"lose|loses|lowest|rarely|bad|0% of", text):
        actions.append("Review the lost deals in the weakest segment with the owners - price, feasibility or the wrong product - and fix the pattern.")
    if re.search(r"wins far|highest|best|converts to", text):
        actions.append("Move effort and campaign budget towards the segments that win most; give their playbook to the rest of the team.")
    if "cost" in text:
        actions.append("Compare time and travel on the costly wins with the efficient ones - plan visits by route and qualify before travelling.")
    if "stale" in text or "older than" in text or "open for over" in text:
        actions.append("Have each owner close or re-plan every lead open over 30 days this week.")
    if "pipeline" in text and ("risk" in text or "%" in text):
        actions.append("Spread the open pipeline: pair a second salesperson on the biggest deals of the most concentrated owner or area.")
    if "slow" in text or "cycle" in text:
        actions.append("Find where slow deals wait (feasibility, approval, the customer) and set a follow-up date on each.")
    return {"headline": facts[0] if facts else title, "insights": facts[1:6], "actions": actions[:5] or
            ["Drill into the biggest groups and compare their win rate, cycle and cost against the average."], "risks": [], "by": "rules", "note": note}


SUGGESTED = [
    "Win rate by state and source",
    "Which salesperson has the lowest cost per win?",
    "Conversion by product and segment this quarter",
    "Open pipeline by city excluding Not set",
    "Average cycle time by source",
    "Leads by month and outcome",
    "Top 5 cities by won monthly value",
    "Cost of sale by salesperson this year",
]


# ------------------------------------------------------------------ finding leads


_STATUS_WORDS = (  # checked in order; the words are removed once read
    (r"\b(?:in\s+progress|converted|opportunit(?:y|ies)|qualified)\b", ["converted"], "in progress"),
    (r"\b(?:new|not\s+(?:yet\s+)?converted|unqualified)\b", ["open"], "new (not converted yet)"),
    (r"\bclosed\b", ["won", "lost", "rejected"], "closed"),
    (r"\b(?:won|wins?|successful)\b", ["won"], "won"),
    (r"\b(?:lost|losses)\b", ["lost"], "lost"),
    (r"\b(?:rejected|disqualified|junk)\b", ["rejected"], "rejected"),
    (r"\b(?:open|active|live|ongoing|not\s+closed|still\s+open)\b", ["open", "converted"], "open or in progress"),
)
_UNITS = {"k": 1e3, "thousand": 1e3, "l": 1e5, "lac": 1e5, "lakh": 1e5, "lakhs": 1e5, "lacs": 1e5, "cr": 1e7, "crore": 1e7, "crores": 1e7,
          "m": 1e6, "mn": 1e6, "million": 1e6}
_NUM_FIELDS = (  # (words, field, label, unit)
    (r"cost|spend|spent|expense\w*", "cost", "cost", "money"),
    (r"hours?|effort", "hours", "hours worked", "num"),
    (r"km|kilomet\w+|travel\w*|distance", "km", "km travelled", "num"),
    (r"cycle|days\s+to\s+(?:win|close)", "cycle_days", "days to close", "days"),
    (r"age|old|aged|days\s+old", "age_days", "age in days", "days"),
    (r"pipeline|quoted|quote", "pipeline", "quoted monthly value", "money"),
    (r"won\s+value|mrc|mrr|revenue|value|worth|deal|deals|size|amount|monthly", "value", "monthly value", "money"),
)
_CMP = (r"(?P<op>over|above|more\s+than|greater\s+than|higher\s+than|bigger\s+than|exceeding|at\s+least|min(?:imum)?|>=|>|"
        r"under|below|less\s+than|lower\s+than|smaller\s+than|at\s+most|max(?:imum)?|up\s+to|<=|<|between)")
_NUM = r"(?P<n>\d[\d,]*(?:\.\d+)?)\s*(?P<u>k|thousand|l|lacs?|lakhs?|cr|crores?|m|mn|million)?\b"
_SORTS = (
    (r"\b(?:biggest|largest|highest\s+value|most\s+valuable|top)\b", "value", "desc", "biggest first"),
    (r"\b(?:smallest|lowest\s+value)\b", "value", "asc", "smallest first"),
    (r"\b(?:costliest|most\s+expensive|highest\s+cost)\b", "cost", "desc", "costliest first"),
    (r"\b(?:cheapest|lowest\s+cost)\b", "cost", "asc", "cheapest first"),
    (r"\b(?:oldest|longest\s+open|ageing|aging)\b", "age_days", "desc", "oldest first"),
    (r"\b(?:slowest)\b", "cycle_days", "desc", "slowest to close first"),
    (r"\b(?:fastest|quickest)\b", "cycle_days", "asc", "fastest to close first"),
    (r"\b(?:newest|latest|recent|most\s+recent)\b", "created_at", "desc", "newest first"),
)
_FLAGS = (  # conditions said in words
    (r"\b(?:no|without|missing)\s+(?:location|address|city|state|geo)\b|\bnot\s+(?:located|on\s+the\s+map|placed)\b|\bunlocated\b",
     lambda r: r["state"] == NOT_SET and r["city"] == NOT_SET, "with no location"),
    (r"\b(?:unassigned|no\s+owner|without\s+(?:an?\s+)?owner|nobody\s+owns)\b", lambda r: r["owner"] == NOT_SET, "with no owner"),
    (r"\b(?:no|without)\s+(?:activity|work|effort|calls?|visits?)\b|\bnever\s+(?:worked|contacted|touched|visited)\b|\buntouched\b",
     lambda r: not r["hours"] and not r["cost"], "with no work logged"),
    (r"\b(?:no|without)\s+(?:quote|value|price)\b|\bunquoted\b", lambda r: not (r["won_mrc"] or r["pipeline"]), "with no value yet"),
    (r"\bstale\b|\bstuck\b|\bgoing\s+cold\b|\bneglected\b",
     lambda r: r["status"] in ("open", "converted") and (r["age_days"] or 0) > 30, "open over 30 days"),
    (r"\b(?:visited|site\s+visits?|travel(?:led)?)\b(?!\s*(?:over|above|under|below|more|less|>|<))", lambda r: (r["km"] or 0) > 0, "with travel"),
)
_STOP = set("""a an the and or of in on at to for from by with all any show me find get list give lead leads which that who whose is are was
were be have has had having there their its it my our your this these those please some every each where what whom how many much
customer customers account accounts company companies deal deals record records named called name
do does did we us you i me can could would will tell about currently now right total number count have got there here
display fetch pull up see view want need know""".split())
_FIELD_WORDS = re.compile(r"\b(?:" + "|".join(w for _, (_, w) in DIMENSIONS.items()) + r")\b")


def _value(r: dict[str, Any]) -> float:
    return float(r.get("won_mrc") or r.get("pipeline") or 0)


def _num_conditions(low: str) -> tuple[str, list[tuple[str, str, float, float | None, str]]]:
    """'over 50k', 'cost above 2000', 'older than 30 days', 'value between 1L and 5L' -> (text without them, conditions)."""
    conds = []
    pat = re.compile(rf"(?:(?P<w1>[a-z ]{{0,30}}?)\s+)?{_CMP}\s+(?:than\s+)?(?:rs\.?\s*|₹\s*|inr\s*)?{_NUM}"
                     rf"(?:\s+(?:and|to|-)\s+(?:rs\.?\s*|₹\s*)?(?P<n2>\d[\d,]*(?:\.\d+)?)\s*(?P<u2>k|l|lacs?|lakhs?|cr|crores?|m|mn)?)?"
                     rf"(?:\s+(?P<w2>days?|hours?|hrs?|km|kms|kilomet\w+))?")
    for m in list(pat.finditer(low)):
        words = f"{(m.group('w1') or '').strip()} {m.group('w2') or ''}".strip()
        unit = _UNITS.get(m.group("u") or "", 1)
        n = float(m.group("n").replace(",", "")) * unit
        n2 = float(m.group("n2").replace(",", "")) * _UNITS.get(m.group("u2") or m.group("u") or "", 1) if m.group("n2") else None
        field = next(((f, lab, kind) for w, f, lab, kind in _NUM_FIELDS if re.search(rf"\b(?:{w})\b", words)), None)
        if field is None:
            field = ("age_days", "age in days", "days") if re.search(r"\bdays?\b", words) else ("value", "monthly value", "money")
        op = m.group("op")
        kind = "between" if op == "between" or n2 is not None else (
            "gte" if re.match(r"over|above|more|greater|higher|bigger|exceed|at\s+least|min|>", op) else "lte")
        conds.append((field[0], kind, n, n2, field[1]))
        # keep the words before the comparison that aren't the field's own name ("karnataka leads over 50k")
        keep = re.sub(r"\b(?:" + "|".join(w for w, *_ in _NUM_FIELDS) + r"|older|newer|than|with|a|of)\b", " ", m.group("w1") or "")
        low = low.replace(m.group(0), f" {keep} ", 1)
    # "older than 30 days" / "more than 2 weeks old"
    for m in list(re.finditer(r"\b(older|newer|younger)\s+than\s+(\d+)\s*(day|week|month)s?\b", low)):
        days = int(m.group(2)) * {"day": 1, "week": 7, "month": 30}[m.group(3)]
        conds.append(("age_days", "gte" if m.group(1) == "older" else "lte", float(days), None, "age in days"))
        low = low.replace(m.group(0), " ", 1)
    return low, conds


def _cond_ok(r: dict[str, Any], field: str, kind: str, a: float, b: float | None) -> bool:
    v = _value(r) if field == "value" else r.get(field)
    if v is None:
        return False
    v = float(v)
    if kind == "between":
        lo, hi = sorted((a, b if b is not None else a))
        return lo <= v <= hi
    return v >= a if kind == "gte" else v <= a


def _cond_said(field: str, kind: str, a: float, b: float | None, label: str, cur: str) -> str:
    fmt = (lambda x: _fmt(x, "money", cur)) if field in ("value", "pipeline", "cost") else (lambda x: f"{x:g}")
    if kind == "between":
        return f"{label} between {fmt(a)} and {fmt(b or a)}"
    return f"{label} {'at least' if kind == 'gte' else 'at most'} {fmt(a)}"


def search(data: dict[str, Any], text: str, limit: int = 300) -> dict[str, Any]:
    """Leads found from words: "won leads in Karnataka over 50k last quarter", "Sahil's open leads with no activity",
    "#1042", "yash tech", "stale leads in Pune excluding referral", "oldest open leads in Bangalore". Every part read is
    shown back as a chip; whatever words are left are matched against the customer, product, owner and place (a near
    spelling is tried when nothing matches)."""
    import difflib

    rows = data["rows"]
    cur = data.get("currency", "INR")
    today = dt.date.fromisoformat(data["as_of"][:10])
    low = " " + " ".join((text or "").lower().replace("’", "'").split()) + " "
    understood: list[dict[str, str]] = []
    tests: list[Any] = []

    # a lead number
    ids = [int(x) for x in re.findall(r"(?:#|\blead\s*(?:no\.?|number|id)?\s*#?)\s*(\d{1,9})\b", low)]
    if not ids and re.fullmatch(r"\s*\d{1,9}\s*", low):
        ids = [int(low)]
    if ids:
        hit = [r for r in rows if r["lead_id"] in ids]
        return {"query": text, "understood": [{"kind": "id", "text": "Lead " + ", ".join(f"#{i}" for i in ids)}], "count": len(hit),
                "stats": stats(hit), "leads": hit[:limit], "sorted_by": None, "did_you_mean": None, "unmatched": []}

    # possessive owners: "sahil's leads" -> "sahil leads"
    low = re.sub(r"(\w)'s\b", r"\1", low)
    # numbers first (so "50k" isn't read as anything else), then periods, statuses, exclusions, values, flags
    low, conds = _num_conditions(low)
    for field, kind, a, b, label in conds:
        tests.append(lambda r, f=field, k=kind, x=a, y=b: _cond_ok(r, f, k, x, y))
        understood.append({"kind": "number", "text": _cond_said(field, kind, a, b, label, cur)})
    a, b, said = _month_range(low, today)
    if a or b:
        tests.append(lambda r, x=a, y=b: (not x or r["created_at"][:10] >= x) and (not y or r["created_at"][:10] <= y))
        understood.append({"kind": "period", "text": f"Created {said}"})
        low = low.replace(said, " ", 1) if said and said in low else re.sub(r"\b(?:this|last|past)\s+\w+\b", " ", low, count=1)
    sort = None
    for pat, field, order, label in _SORTS:
        m = re.search(pat, low)
        if m:
            sort = (field, order, label)
            low = low.replace(m.group(0), " ", 1)
            break
    top = re.search(r"\b(?:top|first|last)\s+(\d{1,4})\b", low)
    if top:
        limit = min(limit, int(top.group(1)))
        low = low.replace(top.group(0), " ", 1)
        sort = sort or ("value", "desc", "biggest first")
    for pat, fn, label in _FLAGS:
        m = re.search(pat, low)
        if m:
            tests.append(fn)
            understood.append({"kind": "flag", "text": label})
            low = low.replace(m.group(0), " ", 1)
    for m in list(_NEGATE.finditer(low)):
        said_vals = _values_said(rows, m.group(1))
        for d, vals in said_vals.items():
            tests.append(lambda r, d=d, v={x.lower() for x in vals}: str(r.get(d) or NOT_SET).lower() not in v)
            understood.append({"kind": "exclude", "text": f"not {DIMENSIONS[d][0].lower()} {', '.join(vals)}"})
        if said_vals:
            low = low.replace(m.group(0), " ", 1)
    for pat, statuses, label in _STATUS_WORDS:
        m = re.search(pat, low)
        if m:
            tests.append(lambda r, s=set(statuses): r["status"] in s)
            understood.append({"kind": "status", "text": label})
            low = low.replace(m.group(0), " ", 1)
            break
    for d, vals in _values_said(rows, low).items():
        tests.append(lambda r, d=d, v={x.lower() for x in vals}: str(r.get(d) or NOT_SET).lower() in v)
        understood.append({"kind": "value", "text": f"{DIMENSIONS[d][0]}: {' or '.join(vals)}"})
        for v in vals:
            low = re.sub(rf"(?<![\w-]){re.escape(v.lower())}(?![\w-])", " ", low)

    # what's left: words matched anywhere in the lead (customer, product, owner, place, source)
    left = _FIELD_WORDS.sub(" ", low)
    words = [w for w in re.findall(r"[a-z0-9&.+-]{2,}", left) if w not in _STOP and not re.fullmatch(r"[\d.,-]+", w)]
    hay = lambda r: " ".join(str(r.get(k) or "") for k in ("customer", "product", "owner", "city", "locality", "district", "state",  # noqa: E731
                                                          "territory", "source", "segment", "stage")).lower()
    found = [r for r in rows if all(t(r) for t in tests)]
    did_you_mean, unmatched = None, []
    if words:
        narrowed = [r for r in found if all(w in hay(r) for w in words)]
        if narrowed or not found:
            found = narrowed
            if narrowed:
                understood.append({"kind": "text", "text": f"matching “{' '.join(words)}”"})
        if not narrowed and found:
            # a near spelling of a customer / owner / place
            vocab = {w for r in found for w in re.findall(r"[a-z0-9&.+-]{3,}", hay(r))}
            fixes = {w: (difflib.get_close_matches(w, vocab, n=1, cutoff=0.75) or [None])[0] for w in words}
            if all(fixes.values()):
                did_you_mean = " ".join(fixes[w] for w in words)  # type: ignore[misc]
                found = [r for r in found if all(fixes[w] in hay(r) for w in words)]
                understood.append({"kind": "text", "text": f"matching “{did_you_mean}” (near “{' '.join(words)}”)"})
            else:
                unmatched = [w for w, f in fixes.items() if not f]
                found = []
    field, order, label = sort or ("created_at", "desc", "newest first")
    key = (lambda r: _value(r)) if field == "value" else (lambda r: (r.get(field) is None, r.get(field) or 0) if field != "created_at" else r["created_at"])
    found.sort(key=key, reverse=order == "desc")
    if field != "created_at" and order == "desc":
        found.sort(key=lambda r: r.get(field) is None if field != "value" else False)  # nothing known goes last
    if not understood and not words:
        understood.append({"kind": "all", "text": "every lead"})
    return {"query": text, "understood": understood, "count": len(found), "stats": stats(found), "leads": found[:limit],
            "sorted_by": label if sort else None, "did_you_mean": did_you_mean, "unmatched": unmatched}


SEARCH_EXAMPLES = [
    "won leads in Karnataka over 50k this year",
    "open leads with no activity older than 30 days",
    "stale leads excluding referral",
    "biggest open deals in Bangalore",
    "leads with no location",
    "lost leads last quarter cost over 2000",
]


def ask(db: Session, tenant_id: int, data: dict[str, Any], text: str, use_ai: bool = True) -> dict[str, Any]:
    today = dt.date.fromisoformat(data["as_of"][:10])
    rows = data["rows"]
    spec = None
    if use_ai:
        try:
            spec = _ai(db, tenant_id, rows, text, today)
            if spec is not None:
                p = pivot(rows, spec)
                said = _narrate(p, data["currency"])
        except Exception:  # noqa: BLE001 - a reading of the model's that doesn't hold: the rules read it instead
            spec = None
    if spec is None:
        spec = _rules(rows, text, today)
        p = pivot(rows, spec)
        said = _narrate(p, data["currency"])
    return {"question": text, "spec": {k: spec[k] for k in ("rows", "cols", "measure", "filters", "top", "order")},
            "understood": spec["understood"], "by": spec["by"], "answer": said, "result": p}
