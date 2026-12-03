"""Lead insights in the command bar: any question the Lead insights page answers, asked in plain words.

    "win rate by state and source this quarter"          a pivot: measure x up to two fields, filters, period, top N
    "which salesperson has the lowest cost per win?"      ... ranked
    "Sahil's conversion in Pune vs Bangalore"             ... a person by one of their names, two places side by side
    "cost of sale by district excluding referral"         ... with values left out
    "leads by city as of 1 Oct"                           ... as the leads stood on a date
    "stale leads in Karnataka over 50k"                   a list of the leads themselves, each one openable
    "what stands out in our leads?"                       the findings (significance-tested), with what to do

The numbers are crm_core/sales_analyst.py's - the same facts, pivot and findings the Sales Pipeline page's Lead insights
show - over the leads the asker may see. analytics/answers.py asks is_lead_question() first and answer() then.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any

from app.crm_core import sales_analyst as sa
from app.timeutils import MONTH_WORD, utcnow

# what only the lead analyst knows - effort, travel, cost of a win, stale leads, where a lead is
_ONLY_HERE = re.compile(
    r"\bcost\s+per\s+(?:win|won|deal|sale|lead)\b|\bcost\s+of\s+(?:sales?|a\s+win|each\s+win)\b|\bcost\s+to\s+revenue\b|\bacquisition\s+cost\b|"
    r"\bkms?\b|\bkilomet\w+|\btravel\w*|\bdistance\b|\bhours?\s+(?:worked|spent|logged|put\s+in)\b|\beffort\b|\btime\s+spent\b|\bwork\s+logged\b|"
    r"\bstale\b|\bgoing\s+cold\b|\buntouched\b|\bneglected\b|\b(?:no|without|missing)\s+(?:location|activity|owner|work|address)\b|\bunassigned\b|"
    r"\bunlocated\b|\btotal\s+(?:cost|spend)\b|\bmoney\s+spent\b|\bcosts?\s+incurred\b|\blead\s+insights?\b|\blead\s+(?:analysis|analytics|geography|report|effort)\b|\b(?:by|per)\s+deal\s+sizes?\b|\bvalue\s+bands?\b|\bage\s+bands?\b")
_LEAD_WORD = re.compile(r"\bleads?\b|\bsales\s*-?\s*(?:persons?|people|reps?|executives?|team|m[ae]n)\b|\bsalesp(?:ersons?|eople)\b|\baccount\s+managers?\b")
_RATE = re.compile(r"\bwin\s*(?:rate|ratio|%|percent\w*)|\bsuccess\s+rate|\bhit\s+rate|\bclose\s+rate|\bconver(?:sion|t)\w*|\b(?:sales\s+)?cycle\b|"
                   r"\btime\s+to\s+(?:close|win)|\bdays\s+to\s+(?:close|win)|\bhow\s+(?:long|fast|quick)")
_MONEY = re.compile(r"\bpipeline\b|\bwon\s+(?:monthly\s+)?value|\bcosts?\b|\bspend\b|\bspent\b|\bexpenses?\b|\bcostly\b|\bexpensive\b|\bcheapest\b")
_PLACE = re.compile(r"\b(?:countr(?:y|ies)|states?|districts?|cit(?:y|ies)|towns?|localit(?:y|ies)|territor(?:y|ies)|zones?|products?|segments?|"
                    r"(?:by|per|each)\s+quarter|quarterly|outcomes?|q[1-4])\b")
_BREAK = re.compile(r"\b(?:by|per|across|each|every|which|who|whose|top|bottom|best|worst|highest|lowest|most|least|compare\w*|rank\w*|vs\.?|"
                    r"versus|trend|over\s+time|monthly|quarterly|split|breakdown|break\s+down)\b|\w-?wise\b")
_INSIGHTS = re.compile(r"\binsights?\b|\bstands?\s+out\b|\b(?:anything|what(?:'s|\s+is))\s+(?:unusual|interesting|odd|wrong|happening)\b|\bpatterns?\b|"
                       r"\bwhat\s+should\s+i\s+know\b|\bhighlights?\b|\bsummar(?:y|i[sz]e)\b|\boverview\b|\bhealth\b|\bhow\s+are\s+(?:the\s+)?leads\s+doing\b")
_OTHER = re.compile(r"\b(?:orders?|tickets?|invoices?|bills?|billing|payments?|quotes?|quotations?|usage|subscri\w+|work\s+orders?|faults?|"
                    r"complaints?|incidents?|products?\s+catalog|stock|inventory|materials?|vendors?|purchase\s+orders?)\b")
_PERIOD = re.compile(r"\b(?:this|last|past|previous)\s+(?:\d+\s+)?(?:days?|weeks?|months?|quarters?|years?)\b|\btoday\b|\byesterday\b|\bsince\b|"
                     r"\byear\s+to\s+date\b|\bytd\b|\bmonth\s+on\s+month\b|\btrend\b|\bover\s+time\b|\bq[1-4]\b|\bin\s+20\d\d\b|"
                     rf"\b(?:in|during|for)\s+{MONTH_WORD}\b")
_ADVISE = re.compile(r"\b(?:advi[sc]e|recommend\w*|suggest\w*|what\s+(?:should|can)\s+(?:i|we)\s+do|improve|fix|why)\b")
_NUMBERS = re.compile(r"\b(?:over|above|under|below|more\s+than|less\s+than|at\s+least|at\s+most|between|older\s+than|newer\s+than)\s+(?:rs\.?\s*|₹\s*)?\d")
_EXCLUDE = re.compile(r"\b(?:excluding|exclude|except|other\s+than|apart\s+from|but\s+not|leaving\s+out)\b")
_VALUE_HINT = re.compile(r"\b(?:in|from|for|of|at|with|by)\s+[a-z]")
_LIST_START = re.compile(r"^\s*(?:please\s+)?(?:list|show|give|display|find|get|fetch|pull\s+up|which|what\s+are|open|bring\s+up)\b")
_ORD = r"(?:st|nd|rd|th)?"
_AS_OF = re.compile(rf"\b(?:as\s+(?:of|on|at)|on\s+the\s+date|at\s+the\s+end\s+of|at\s+end\s+of)\s+(?:the\s+)?"
                    rf"(?P<d>\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}[/.-]\d{{1,2}}[/.-]\d{{2,4}}|\d{{1,2}}{_ORD}\s+(?:of\s+)?{MONTH_WORD}(?:,?\s+\d{{4}})?|"
                    rf"{MONTH_WORD}\s+\d{{1,2}}{_ORD}(?:,?\s+\d{{4}})?|(?:end\s+of\s+)?{MONTH_WORD}(?:\s+\d{{4}})?|(?:end\s+of\s+)?last\s+month|"
                    rf"(?:end\s+of\s+)?last\s+(?:quarter|year)|yesterday|today|last\s+week)\b")
_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_FMT = {"money": "money", "pct": "pct", "days": "days", "num": None}
LIST_ROWS = 200


def _month_end(y: int, m: int) -> dt.date:
    return dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1)


def as_of(low: str, today: dt.date) -> tuple[dt.date | None, str]:
    """The date a question asks the leads as they stood on - "as of 1 Oct", "as on 30/09/2026", "at the end of September",
    "as of last month" - and the text without it."""
    m = _AS_OF.search(low)
    if m is None:
        return None, low
    s = m.group("d")
    rest = (low[:m.start()] + " " + low[m.end():]).strip()
    y_now = today.year
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            d = dt.date.fromisoformat(s)
        elif re.fullmatch(r"\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}", s):
            a, b, c = (int(x) for x in re.split(r"[/.-]", s))
            d = dt.date(c + 2000 if c < 100 else c, b, a)  # day first, as written in India
        elif s in ("today", "yesterday"):
            d = today - dt.timedelta(days=s == "yesterday")
        elif s == "last week":
            d = today - dt.timedelta(days=today.weekday() + 1)
        elif "last month" in s:
            d = today.replace(day=1) - dt.timedelta(days=1)
        elif "last quarter" in s:
            d = dt.date(today.year, (today.month - 1) // 3 * 3 + 1, 1) - dt.timedelta(days=1)
        elif "last year" in s:
            d = dt.date(y_now - 1, 12, 31)
        else:
            mw = re.search(MONTH_WORD, s)
            mn = _MONTHS[mw.group(1)[:3]]  # type: ignore[union-attr]
            year = re.search(r"\b(\d{4})\b", s)
            day = re.search(rf"\b(\d{{1,2}}){_ORD}\b", s.replace(year.group(1), "") if year else s)
            y = int(year.group(1)) if year else y_now
            d = dt.date(y, mn, int(day.group(1))) if day else _month_end(y, mn)
            if not year and d > today:
                d = d.replace(year=y - 1) if day else _month_end(y - 1, mn)
    except (ValueError, AttributeError):
        return None, low
    return min(d, today), rest


def is_lead_question(low: str, rows_of: Any) -> bool:
    """Whether a question is the lead analyst's: what only it knows (cost per win, travel, effort, stale leads, where a lead
    is), or leads asked by a rate, a place, a period, a number, an exclusion or a date; or a win rate / conversion / cycle
    broken down or narrowed to something the leads hold ("win rate in Karnataka")."""
    lead = bool(_LEAD_WORD.search(low))
    if _OTHER.search(low) and not lead:  # "cost of orders by month", "tickets by city" - another record's numbers
        return False
    if _ONLY_HERE.search(low):
        return True
    if lead and re.search(r"\b(?:won|lost|winning|losing|wins|losses)\b", low):  # a lead's outcome is its opportunity's - only here
        return True
    rate = bool(_RATE.search(low))
    money = bool(_MONEY.search(low))
    vs = bool(re.search(r"\bvs\.?\b|\bversus\b|\bcompared\s+(?:to|with)\b", low))
    if lead and (money or _PLACE.search(low) or _NUMBERS.search(low) or _EXCLUDE.search(low) or _AS_OF.search(low)
                 or _INSIGHTS.search(low) or vs):
        return True
    if (rate or money) and (_BREAK.search(low) or _PLACE.search(low) or _EXCLUDE.search(low) or _NUMBERS.search(low) or _AS_OF.search(low)
                            or _PERIOD.search(low) or vs):
        return True
    if lead and rate and _BREAK.search(low):
        return True
    if rate:  # "conversion", "average cycle time" - unless it is a KPI asked plainly ("What is our win rate?")
        from app.analytics.answers import _match_kpi

        if not _match_kpi(low):
            return True
    if (rate or money or lead) and _VALUE_HINT.search(low):
        said = sa._values_said(rows_of(), low)
        if rate or money:
            said.pop("status", None)
            return bool(said)
        # leads "in Karnataka", "for Fibre 100", "from B2C": where a lead is, what it is for - the record lists keep the
        # region, source and owner they always read
        return bool(set(said) & {"country", "state", "district", "city", "locality", "product", "segment"})
    return False


# ---------------------------------------------------------------- the answers


def _cur(data: dict[str, Any]) -> str:
    return data.get("currency") or "INR"


def _lead_record(r: dict[str, Any]) -> dict[str, Any]:
    who = r.get("customer")
    return {"type": "lead", "id": r["lead_id"], "title": f"Lead #{r['lead_id']}" + (f" · {who}" if who and who != sa.NOT_SET else ""),
            "subtitle": str(r.get("status") or "").replace("_", " ")}


def _asof_note(data: dict[str, Any], when: dt.date | None) -> str:
    n = len(data["rows"])
    return f"{n:,} leads you may see" + (f", as they stood on {when.isoformat()}" if when else "") + (" (the newest 20,000)" if data.get("truncated") else "")


def _follow_ups(spec: dict[str, Any]) -> list[str]:
    rd, measure = spec.get("rows"), spec.get("measure") or sa.DEFAULT_MEASURE
    ml = sa.MEASURES[measure][0].lower().replace(" %", "").replace("avg ", "average ")
    out = []
    for d in ("owner", "source", "city", "state", "product", "month"):
        if d != rd and len(out) < 2:
            out.append(f"{sa.MEASURES[measure][0].replace(' %', '')} by {sa.DIMENSIONS[d][0].lower().split(' /')[0]}")
    for m in ("win_pct", "cost_per_win", "conversion_pct", "avg_cycle_days"):
        if m != measure and rd and len(out) < 4:
            out.append(f"{sa.MEASURES[m][0].replace(' %', '')} by {sa.DIMENSIONS[rd][0].lower().split(' /')[0]}")
    out.append("What stands out in our leads?")
    if "stale" not in ml:
        out.append("Stale leads by salesperson")
    return out[:6]


def _pivot_answer(ctx: Any, data: dict[str, Any], spec: dict[str, Any], notes: list[str], when: dt.date | None, advise: bool) -> dict[str, Any]:
    from app.analytics.answers import _insight

    cur = _cur(data)
    p = sa.pivot(data["rows"], spec)
    measure = p["measure"]
    label, fmt = sa.MEASURES[measure][0], sa.MEASURES[measure][1]
    rd, cd = p["rows_dim"], p["cols_dim"]
    lines = sa._narrate(p, cur)
    if measure in ("leads", "won", "lost", "rejected", "open"):  # a count: "23 leads (Only state Karnataka, Created this year): 17 won, ..."
        t = p["total"]
        read = [n for n in notes if not n.startswith(("Measure:", "By "))]
        lines[0] = (f"{p['leads']:,} lead{'s' if p['leads'] != 1 else ''}" + (f" ({'; '.join(read)})" if read else "")
                    + (f": {t['won']} won, {t['lost']} lost, {t['rejected']} rejected, {t['open'] + t['converted']} still open." if p["leads"] else "."))
        if measure != "leads":
            lines[0] += f" {label}: {sa._fmt(t.get(measure), fmt, cur)}."
    title =label + (f" by {sa.DIMENSIONS[rd][0].lower()}" if rd else "") + (f" and {sa.DIMENSIONS[cd][0].lower()}" if cd else "")
    total = p["total"].get(measure)
    value = {"label": ("Overall " + label.lower()) if rd else label + (" (all leads)" if not spec.get("filters") else ""), "display": sa._fmt(total, fmt, cur)}
    table = chart = None
    keys = [k for k in p["row_keys"]]
    if rd and keys:
        if cd:
            cols = p["col_keys"][:10]
            table = {"columns": [{"key": "k", "label": sa.DIMENSIONS[rd][0]}] + [{"key": f"c{i}", "label": c, "fmt": _FMT[fmt]} for i, c in enumerate(cols)]
                     + [{"key": "t", "label": "All", "fmt": _FMT[fmt]}],
                     "rows": [{"k": k, **{f"c{i}": (p["cells"].get(f"{k}␟{c}") or {}).get(measure) for i, c in enumerate(cols)},
                               "t": p["row_totals"][k].get(measure)} for k in keys[:100]]}
            series = [{"name": c, "values": [(p["cells"].get(f"{k}␟{c}") or {}).get(measure) for k in keys[:30]]} for c in cols[:6]] \
                if len(cols) <= 6 else [{"name": label, "values": [p["row_totals"][k].get(measure) for k in keys[:30]]}]
        else:
            extra = [c for c in ("leads", "won", "win_pct", "cost") if c != measure]
            table = {"columns": [{"key": "k", "label": sa.DIMENSIONS[rd][0]}, {"key": "m", "label": label, "fmt": _FMT[fmt]}]
                     + [{"key": c, "label": sa.MEASURES[c][0], "fmt": _FMT[sa.MEASURES[c][1]]} for c in extra],
                     "rows": [{"k": k, "m": p["row_totals"][k].get(measure), **{c: p["row_totals"][k].get(c) for c in extra}} for k in keys[:100]]}
            series = [{"name": label, "values": [p["row_totals"][k].get(measure) for k in keys[:30]]}]
        chart = {"kind": "line" if rd in ("month", "quarter") else "bar", "labels": [str(k) for k in keys[:30]], "series": series, "fmt": _FMT[fmt]}
    behind = sa.apply_filters(data["rows"], spec.get("filters") or [])
    records = [_lead_record(r) for r in behind[:60]] if 0 < len(behind) <= 60 else None
    advice = None
    if advise:
        advice = sa.explain(ctx.db, ctx.tenant_id, title, lines).get("actions") or None
    facts = notes + [_asof_note(data, when), f"{len(behind):,} leads in the answer"]
    return _insight("leads", title, " ".join(lines), value=value, table=table, chart=chart, records=records, advice=advice, facts=facts,
                    follow_ups=_follow_ups(spec), spec={"lead_pivot": {k: spec.get(k) for k in ("rows", "cols", "measure", "filters", "top", "order")}},
                    source="Lead insights analyst", about="lead")


def _list_answer(ctx: Any, data: dict[str, Any], text: str, extra: list, notes: list[str], when: dt.date | None) -> dict[str, Any] | None:
    from app.analytics.answers import _insight

    cur = _cur(data)
    rows = sa.apply_filters(data["rows"], extra)
    got = sa.search({**data, "rows": rows}, text, limit=LIST_ROWS)
    if got["unmatched"] and not got["count"]:
        return None  # words it can't place - the pivot (or the next reader) tries
    n, s = got["count"], got["stats"]
    said = [u["text"] for u in got["understood"] if u["kind"] != "all"]
    sentence = f"{n:,} lead{'s' if n != 1 else ''}" + (f" - {', '.join(s[:1].lower() + s[1:] for s in said)}" if said else "") + "."
    if n:
        bits = [f"{s['won']} won", f"{s['lost']} lost", f"{s['open'] + s['converted']} still open"]
        if s.get("pipeline"):
            bits.append(f"{sa._fmt(s['pipeline'], 'money', cur)} open pipeline")
        if s.get("cost"):
            bits.append(f"{sa._fmt(s['cost'], 'money', cur)} spent on them")
        sentence += " " + ", ".join(bits) + "."
        if n > len(got["leads"]):
            sentence += f" Showing {len(got['leads'])}" + (f", {got['sorted_by']}" if got["sorted_by"] else ", newest first") + "."
    if got["did_you_mean"]:
        sentence += f" (Read as “{got['did_you_mean']}”.)"
    leads = got["leads"]
    table = {"columns": [{"key": "id", "label": "Lead"}, {"key": "customer", "label": "Customer"}, {"key": "owner", "label": "Salesperson"},
                         {"key": "city", "label": "City"}, {"key": "status", "label": "Outcome"}, {"key": "value", "label": "Monthly value", "fmt": "money"},
                         {"key": "age_days", "label": "Age (days)"}, {"key": "cost", "label": "Cost", "fmt": "money"}],
             "rows": [{"id": r["lead_id"], "customer": r["customer"], "owner": r["owner"], "city": r["city"], "status": r["status"],
                       "value": sa._value(r) or None, "age_days": r.get("age_days"), "cost": r.get("cost") or None} for r in leads],
             "record_type": "lead", "ids": [r["lead_id"] for r in leads]} if leads else None
    return _insight("leads", "Leads", sentence, value={"label": "Leads", "display": f"{n:,}"}, table=table,
                    records=[_lead_record(r) for r in leads], facts=notes + [_asof_note(data, when)] + [f"Read: {x}" for x in said],
                    follow_ups=["What stands out in our leads?", "Win rate by salesperson", "Stale leads by salesperson", "Cost per win by source"],
                    source="Lead insights analyst", about="lead")


def _insights_answer(ctx: Any, data: dict[str, Any], notes: list[str], when: dt.date | None) -> dict[str, Any]:
    from app.analytics.answers import _insight

    found = sa.insights(data)
    if not found:
        return _insight("leads", "Lead insights", "Nothing stands out yet - there are too few closed leads to compare segments. "
                        "Ask for a breakdown instead, like “win rate by source”.", facts=notes + [_asof_note(data, when)],
                        follow_ups=sa.SUGGESTED[:5], source="Lead insights analyst", about="lead")
    good = [f for f in found if f["tone"] == "good"]
    bad = [f for f in found if f["tone"] in ("bad", "warn")]
    head = f"{len(found)} things stand out across {len(data['rows']):,} leads."
    if bad:
        head += f" Watch: {bad[0]['title']}."
    if good:
        head += f" Working: {good[0]['title']}."
    ex = sa.explain(ctx.db, ctx.tenant_id, "Lead insights", [f["text"] for f in found])
    tone = {"good": "✅ Working", "bad": "⚠️ Watch", "warn": "⚠️ Watch", "info": "ℹ️ Note"}
    return _insight("leads", "What stands out in your leads", head,
                    value={"label": "Findings", "display": str(len(found))},
                    table={"columns": [{"key": "tone", "label": ""}, {"key": "title", "label": "Finding"}, {"key": "text", "label": "The numbers"}],
                           "rows": [{"tone": tone.get(f["tone"], ""), "title": f["title"], "text": f["text"]} for f in found]},
                    advice=ex.get("actions") or None, facts=notes + [_asof_note(data, when)] + ([ex["note"]] if ex.get("note") else []),
                    follow_ups=[f"{sa.MEASURES[f['pivot']['measure']][0].replace(' %', '')} by {sa.DIMENSIONS[f['pivot']['rows']][0].lower().split(' /')[0]}"
                                for f in found if f.get("pivot", {}).get("rows")][:4] + ["Stale leads by salesperson"],
                    source="Lead insights analyst", about="lead")


def answer(ctx: Any, data_of: Any) -> dict[str, Any] | None:
    """The question answered from the leads (`data_of(as_of)` gives sales_analyst.facts for the asker), or None."""
    today = utcnow().date()
    low = " ".join(re.sub(r"(\w)['’]s\b", r"\1", ctx.low).split())
    when, low = as_of(low, today)
    data = data_of(when)
    if not data["rows"]:
        from app.analytics.answers import _insight

        return _insight("leads", "Leads", "There are no leads you may see" + (f" as of {when.isoformat()}" if when else "") + " - nothing to analyse yet.",
                        source="Lead insights analyst", about="lead")
    notes: list[str] = []
    extra: list[dict[str, Any]] = []
    if ctx.mine and ctx.user.name:  # "my leads", "my win rate": the asker's own leads
        extra.append({"field": "owner", "op": "in", "values": [ctx.user.name]})
        notes.append(f"Only the leads {ctx.user.name} owns")
    advise = bool(_ADVISE.search(low))
    spec = sa._rules(data["rows"], low, dt.date.fromisoformat(data["as_of"][:10]))
    has_measure = spec["measure"] not in ("leads", "won", "lost", "rejected", "open")  # "rejected leads in Chennai" is a list, not a measure
    if _INSIGHTS.search(low) and not (has_measure and spec["rows"]):
        return _insights_answer(ctx, {**data, "rows": sa.apply_filters(data["rows"], extra + [f for f in spec["filters"]])}, notes + spec["understood"][1:], when)
    # a list of the leads themselves: no breakdown and nothing to measure but how many
    if not spec["rows"] and not has_measure and (_LIST_START.search(low) or not re.search(r"\bhow\s+many\b|\bcount\b|\bnumber\s+of\b", low)
                                                 or _ONLY_HERE.search(low) or _NUMBERS.search(low)):
        got = _list_answer(ctx, data, low, extra, notes, when)
        if got is not None:
            return got
    if not spec["rows"] and not has_measure and not spec["filters"]:
        ai = sa._ai(ctx.db, ctx.tenant_id, data["rows"], low, dt.date.fromisoformat(data["as_of"][:10]))
        if ai is not None:
            spec = ai
    spec["filters"] = extra + spec["filters"]
    return _pivot_answer(ctx, data, spec, notes + spec["understood"], when, advise)
