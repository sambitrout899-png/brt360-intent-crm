"""Ask in plain English: "MRR by segment and month for B2B customers",
"top 10 customers by outstanding amount", "average resolution time by
severity last 90 days as a pie" - turned into a report spec.

The tenant's AI model reads it when one is set up (shown the entities and
fields it could mean); its answer is checked against the reporting model.
Without a model - or when its answer doesn't hold - the rules below read it:
the entity from its words, the measure (count / total / average ... of a
number field), "by ..." as the dimensions, dates as month/week/... grains,
"top N", relative dates, segments and picklist values as filters, and the
chart that fits.
"""
from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy.orm import Session

from app.analytics import engine, semantic

_ENTITY_WORDS: list[tuple[str, str]] = [
    ("fraud_alert", r"fraud"),
    ("credit_alert", r"collections?\s+cases?|credit\s+alerts?|dunning"),
    ("survey", r"surveys?|csat|nps|satisfaction"),
    ("usage", r"usage|cdrs?|traffic|data\s+volume|voice\s+minutes|sms"),
    ("payment", r"payments?|collected|collections"),
    ("invoice", r"invoices?|billed|billing|bills?|receivables?|ageing|aging|overdue|outstanding|dso"),
    ("work_order", r"work\s+orders?|dispatch\w*|technicians?|field\s+(?:jobs?|visits?)"),
    ("ticket", r"tickets?|faults?|incidents?|complaints?|mttr|resolution"),
    ("order_item", r"(?:by|per)\s+(?:product|offering|plan)s?\b|order\s+lines?|products?\s+sold"),
    ("proposal", r"proposals?"),
    ("quote", r"quotes?|quotations?|discounts?"),
    ("opportunity", r"opportunit\w+|deals?|pipeline|win\s+rate|sales\s+cycle"),
    ("lead", r"leads?|enquir\w+|inquir\w+"),
    ("asset", r"assets?|circuits?|cpe|devices?|installed\s+(?:base|services?)"),
    ("order", r"orders?|mrr|arpu|tcv|contract\s+value|recurring\s+revenue|services?|churn\w*|revenue|activations?|connections?"),
    ("party", r"customers?|prospects?|accounts?|clients?|subscribers?|companies|businesses"),
]

# What a status word means for each entity: "prospects", "open tickets", "won deals", "overdue invoices" ...
# (pattern, filter, the noun to use in an answer). Checked in order; the first hit per group applies.
STATUS_RULES: dict[str, list[tuple[str, dict[str, Any], str]]] = {
    "party": [
        (r"\bprospects?\b", {"field": "profile.account_status", "op": "eq", "value": "prospect"}, "prospects"),
        (r"\b(?:paying|active|existing|live|current)\s+(?:customers?|accounts?|subscribers?)\b|\baccounts\b",
         {"field": "profile.account_status", "op": "eq", "value": "account"}, "customers (accounts)"),
    ],
    "ticket": [
        (r"\b(?:open|unresolved|pending|active|outstanding|live)\s+(?:tickets?|faults?|complaints?|incidents?|cases?)\b",
         {"field": "status", "op": "not_in", "value": ["resolved", "closed", "cancelled"]}, "open tickets"),
        (r"\b(?:resolved|closed|fixed)\b", {"field": "status", "op": "in", "value": ["resolved", "closed"]}, "resolved tickets"),
        (r"\b(critical|high|medium|low)(?:[\s-]+(?:severity|priority))?\s+(?:tickets?|faults?|incidents?|complaints?)\b", {"field": "severity", "op": "eq", "value": "\\1"},
         "\\1 tickets"),
    ],
    "order": [
        (r"\b(?:live|active|running)\s+(?:orders?|services?)\b", {"field": "is_live", "op": "is_true"}, "live orders"),
        (r"\b(?:open|pending|in[\s-]?progress|in[\s-]?flight|unfulfilled|backlog)\b(?:\s+orders?)?",
         {"field": "status", "op": "in", "value": ["created", "pending_approval", "activating"]}, "orders in progress"),
        (r"\b(cancelled|canceled|terminated|rejected|suspended)\b", {"field": "status", "op": "eq", "value": "\\1"}, "\\1 orders"),
    ],
    "opportunity": [
        (r"\bwon\b|\bwins?\b|closed[\s-]won", {"field": "is_won", "op": "is_true"}, "won deals"),
        (r"\blost\b|closed[\s-]lost", {"field": "stage", "op": "in", "value": ["lost", "feasibility_failed"]}, "lost deals"),
        (r"\b(?:open|active|live|in\s+play)\b", {"field": "is_closed", "op": "is_false"}, "open deals"),
    ],
    "lead": [
        (r"\bqualified\b", {"field": "status", "op": "eq", "value": "qualified"}, "qualified leads"),
        (r"\brejected\b|\bdisqualified\b", {"field": "status", "op": "eq", "value": "rejected"}, "rejected leads"),
        (r"\b(?:pending|new|unqualified|open)\b", {"field": "status", "op": "eq", "value": "pending_qualification"}, "leads awaiting qualification"),
    ],
    "invoice": [
        (r"\boverdue\b|\blate\b|past\s+due", {"field": "status", "op": "eq", "value": "overdue"}, "overdue invoices"),
        (r"\bunpaid\b|\boutstanding\b|\bopen\b|\bdue\b", {"field": "outstanding", "op": "gt", "value": 0}, "unpaid invoices"),
        (r"\bpaid\b|\bsettled\b", {"field": "status", "op": "eq", "value": "paid"}, "paid invoices"),
    ],
    "work_order": [
        (r"\b(?:complete|completed|done|finished)\b", {"field": "is_complete", "op": "is_true"}, "completed work orders"),
        (r"\b(?:open|pending|scheduled|outstanding)\b", {"field": "is_complete", "op": "is_false"}, "open work orders"),
    ],
}

# relative dates, most specific first
_RELATIVE_DATES = (("yesterday", "yesterday"), ("today", "today"), ("this week", "this_week"), ("last week", "last_week"),
                   ("past week", "last_week"), ("this month", "this_month"), ("last month", "last_month"), ("past month", "last_month"),
                   ("this quarter", "this_quarter"), ("last quarter", "last_quarter"), ("this year", "this_year"), ("last year", "last_year"),
                   ("year to date", "this_year"), ("ytd", "this_year"), ("mtd", "this_month"), ("so far this month", "this_month"))


def status_filters(entity: str, low: str) -> list[tuple[dict[str, Any], str]]:
    """The filters the status words of a question imply, with the noun each one makes."""
    out = []
    for pattern, flt, noun in STATUS_RULES.get(entity, []):
        hit = re.search(pattern, low)
        if hit is None:
            continue
        flt = dict(flt)
        if isinstance(flt.get("value"), str) and "\\1" in flt["value"]:
            word = hit.group(1).lower().replace("canceled", "cancelled")
            flt["value"] = word
            noun = noun.replace("\\1", word)
        out.append((flt, noun))
        if entity in ("party", "opportunity", "invoice", "lead", "work_order"):
            break  # these are one status at a time
    return out
# "monthly price", "annual contract value" name a field, not a time grain
_FIELD_NOUN = r"(?!\s+(?:price|charge|fee|rental|recurring|revenue|bill|plan|spend|cost|contract|value|amount|usage|limit|quota))"
_GRAIN_WORDS = [("hour", rf"hourly{_FIELD_NOUN}|by\s+hour|per\s+hour"), ("weekday", r"by\s+(?:week)?day\s+of\s+(?:the\s+)?week|by\s+weekday"),
                ("day", rf"daily{_FIELD_NOUN}|per\s+day|by\s+day|each\s+day"), ("week", rf"weekly{_FIELD_NOUN}|per\s+week|by\s+week|each\s+week"),
                ("quarter", rf"quarterly{_FIELD_NOUN}|per\s+quarter|by\s+quarter"),
                ("year", rf"yearly{_FIELD_NOUN}|annual(?:ly)?{_FIELD_NOUN}|per\s+year|by\s+year|year\s+on\s+year"),
                ("month", rf"monthly{_FIELD_NOUN}|per\s+month|by\s+month|each\s+month|over\s+time|trend|month\s+on\s+month")]
_AGG_WORDS = [("avg", r"\b(?:average|avg|mean|typical)\b"), ("median", r"\bmedian\b"), ("max", r"\b(?:max(?:imum)?|highest|largest|biggest)\b"),
              ("min", r"\b(?:min(?:imum)?|lowest|smallest)\b"), ("count_distinct", r"\b(?:distinct|unique)\b"),
              ("count", r"\b(?:how\s+many|number\s+of|count(?:s)?\s+of|count)\b"),
              ("sum", r"\b(?:total|sum|revenue|value|amount|spend|how\s+much|billed|collected|owed|worth)\b")]
_STOP = {"the", "by", "per", "of", "and", "for", "with", "in", "a", "an", "show", "me", "what", "is", "are", "each", "all", "my", "our", "as",
         "chart", "graph", "report", "over", "time", "split", "broken", "down", "across", "top", "number", "how", "many", "total", "average"}


def _stems(text: str) -> set[str]:
    return {w[:5] for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOP and len(w) > 1}


def _entity(text: str) -> str:
    low = text.lower()
    scores = [(len(re.findall(rf"\b(?:{pat})", low)), -i, key) for i, (key, pat) in enumerate(_ENTITY_WORDS)]
    best = max(scores)
    return best[2] if best[0] else "order"


def _best_field(m: semantic.Model, phrase: str, kinds: tuple[str, ...]) -> semantic.Field | None:
    want = _stems(phrase)
    if not want:
        return None
    best, score = None, 0.0
    for f in m.fields.values():
        if f.kind not in kinds:
            continue
        label = f.label.split("›")[-1]
        have = _stems(label) | _stems(f.key.split(".")[-1])
        hit = len(want & have)
        if not hit:
            continue
        s = hit / len(have) + hit + (0.3 if "." not in f.key else 0) + (0.2 if f.key.startswith("customer_profile") else 0)
        if s > score:
            best, score = f, s
    return best


# "excluding North", "other than referral", "not cancelled": what is left out
_NEGATE = re.compile(r"\b(?:excluding|exclude|except(?:\s+for)?|other\s+than|apart\s+from|without|but\s+not|leaving\s+out|not\s+(?:in|from|by|for|of|with)?\s*)\s*"
                     r"([a-z0-9 .&'_-]+?)(?=$|[,;?.!]|\s+(?:and|by|per|in|for|from|with|this|last|since|during|top|vs|versus|compared|where|over|under|above|below)\b)")
# "value over 50k", "discount at least 10%", "between 1 lakh and 5 lakh"
_NUM = r"(\d[\d,]*(?:\.\d+)?)\s*(k|thousand|l|lakhs?|lacs?|cr|crores?|m|mn|million|%)?"
_CMP = (("gte", r"at\s+least|no\s+less\s+than|minimum(?:\s+of)?|>=|≥"), ("lte", r"at\s+most|no\s+more\s+than|up\s+to|maximum(?:\s+of)?|<=|≤"),
        ("gt", r"over|above|more\s+than|greater\s+than|higher\s+than|exceeding|bigger\s+than|larger\s+than|>"),
        ("lt", r"under|below|less\s+than|lower\s+than|smaller\s+than|<"))
_SCALE = {"k": 1e3, "thousand": 1e3, "l": 1e5, "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "cr": 1e7, "crore": 1e7, "crores": 1e7,
          "m": 1e6, "mn": 1e6, "million": 1e6}
# "this month vs last month", "this year compared to last year"
_COMPARE = re.compile(r"\b(this|last|previous)\s+(week|month|quarter|year)\s+(?:vs\.?|versus|compared\s+(?:to|with)|against|and)\s+(?:the\s+)?"
                      r"(last|previous|this)\s+(week|month|quarter|year)\b")
# rates: the share of records that ... - a computed 0/100 field averaged
_RATES = (("win_pct", r"win\s*(?:rate|ratio|%|percent(?:age)?)|success\s+rate|hit\s+rate|close\s+rate"),
          ("conversion_pct", r"conversion\s*(?:rate|%|percent(?:age)?)?|qualification\s+rate"))
_ORDER_LOW = re.compile(r"\b(?:lowest|least|fewest|smallest|bottom|worst|slowest|cheapest|minimum)\b")
_ORDER_HIGH = re.compile(r"\b(?:highest|most|largest|biggest|top|best|maximum|leading)\b")


def _number(n: str, unit: str | None) -> float:
    v = float(n.replace(",", ""))
    return v * _SCALE.get((unit or "").lower(), 1.0)


def _numeric_conditions(m: semantic.Model, low: str) -> tuple[list[dict[str, Any]], list[str], str]:
    """Filters on number fields said in words; returns (filters, notes, the text with them taken out)."""
    out, notes = [], []
    ops = "|".join(f"(?P<{k}>{p})" for k, p in _CMP)
    money = r"(?:rs\.?\s*|₹\s*|inr\s*|\$\s*)?"
    pats = [re.compile(rf"(?<![\w%])(?P<field>(?:[a-z]+\s+){{1,3}}?)(?:is\s+|are\s+|of\s+|was\s+|were\s+)?between\s+{money}{_NUM}\s+(?:and|to|-)\s+{money}{_NUM}"),
            re.compile(rf"(?<![\w%])(?P<field>(?:[a-z]+\s+){{1,3}}?)(?:is\s+|are\s+|of\s+|was\s+|were\s+)?(?:{ops})\s+{money}{_NUM}")]
    rest = low
    for pat in pats:
        for hit in list(pat.finditer(rest)):
            words = re.sub(r"\b(?:with|where|whose|having|and|the|a|an|that|which|have|has|had|for|of|in|all|show|list|me|count|number)\b", " ",
                           hit.group("field"))
            own = next((p for k, p in _ENTITY_WORDS if k == m.entity.key), None)
            if own:  # "quotes", "deals": the record itself, not a field (unless that is all there is: "discount" names one)
                words = re.sub(rf"\b(?:quotes?|quotations?|deals?|opportunit\w+|orders?|leads?|tickets?|invoices?|customers?|accounts?)\b", " ", words) \
                    if re.sub(rf"\b(?:{own})\b", " ", words).strip() else words
            words = " ".join(words.split())
            # a plain "value over 50k" is the record's own money field; a named one ("discount", "net value") is that field
            plain_value = re.fullmatch(r"(?:\w+\s+)*?(?:total\s+)?(?:value|worth|amount|size|price)", words or "") and m.entity.money in m.fields
            f = m.fields[m.entity.money] if plain_value else (_best_field(m, words, ("number",)) if words else None)
            if f is None and re.search(r"value|worth|price|amount|revenue|size|spend|charge", words or "") and m.entity.money:
                f = m.fields.get(m.entity.money)
            if f is None and "%" in hit.group(0):
                f = next((x for x in m.fields.values() if x.kind == "number" and x.fmt == "pct" and _stems(x.label) & _stems(words or "")), None)
            if f is None or f.fn is not None and f.key.endswith("_pct"):
                continue
            if "between" in hit.group(0):
                nums = re.findall(_NUM, hit.group(0)[hit.group(0).index("between"):])
                lo, hi = _number(*nums[0]), _number(*nums[1])
                out.append({"field": f.key, "op": "between", "value": [lo, hi]})
                notes.append(f"{f.label} between {lo:,.0f} and {hi:,.0f}")
            else:
                op = next(k for k, _ in _CMP if hit.groupdict().get(k))
                n, unit = re.findall(_NUM, hit.group(0))[-1]
                v = _number(n, unit)
                out.append({"field": f.key, "op": op, "value": v})
                notes.append(f"{f.label} {dict(gt='over', gte='at least', lt='under', lte='at most')[op]} {v:,.0f}")
            # the condition is taken out whole, keeping only the record words before it ("quotes with value over 50k" -> "quotes")
            # ... unless they are also the measure: "count and TOTAL value of quotes over 20k"
            before = rest[:rest.find(hit.group(0))]
            keep = hit.group("field") if re.search(r"\b(?:total|average|avg|sum|mean|median|max(?:imum)?|min(?:imum)?)\s*$", before) else \
                re.sub(r"\b(?:value|worth|amount|size|price|total|discount|with|where|whose|having|of|and)\b", " ", hit.group("field"))
            rest = rest.replace(hit.group(0), " " + keep + " ")
    return out, notes, rest


def _period_bounds(word: str, unit: str, today: Any) -> tuple[Any, Any]:
    import datetime as dt

    if unit == "week":
        start = today - dt.timedelta(days=today.weekday())
        return (start, None) if word == "this" else (start - dt.timedelta(days=7), start)
    if unit == "month":
        start = today.replace(day=1)
        return (start, None) if word == "this" else ((start - dt.timedelta(days=1)).replace(day=1), start)
    if unit == "quarter":
        start = today.replace(month=(today.month - 1) // 3 * 3 + 1, day=1)
        prev = (start - dt.timedelta(days=1)).replace(day=1)
        return (start, None) if word == "this" else (prev.replace(month=(prev.month - 1) // 3 * 3 + 1), start)
    start = today.replace(month=1, day=1)
    return (start, None) if word == "this" else (start.replace(year=start.year - 1), start)


def rules(db: Session, tenant_id: int, text: str) -> dict[str, Any]:
    import datetime as dt

    from app.timeutils import named_period, utcnow

    low = " ".join(text.lower().split())
    # "region wise", "city-wise": a breakdown - moved to the end, where "by ..." is read
    wise = re.findall(r"\b([a-z]+)\s*-?\s*wise\b", low)
    if wise:
        low = " ".join(re.sub(r"\b[a-z]+\s*-?\s*wise\b(?:\s+and\b)?", " ", low).split()) + " by " + " and ".join(wise)
    entity = _entity(low)
    m = semantic.model(db, tenant_id, entity)
    notes = [f"About {m.entity.label.lower()}"]
    spec: dict[str, Any] = {"entity": entity, "dimensions": [], "measures": [], "filters": []}
    today = utcnow().date()

    # number conditions come out first ("over 50k" is not a measure or a breakdown)
    num_filters, num_notes, low_nc = _numeric_conditions(m, low)
    # what is left out ("excluding North") - matched as values below, as not-in
    negated = [g.group(1).strip() for g in _NEGATE.finditer(low_nc)]
    positive = _NEGATE.sub(" ", low_nc)

    # the measure
    agg = next((a for a, pat in _AGG_WORDS if re.search(pat, low_nc)), "count")
    head = re.split(r"\b(?:by|per|across|for\s+each|split\s+by|broken\s+down\s+by)\b", low_nc)[0]
    head_raw = head
    # dates and question words say nothing about the field ("bill last month" is not "monthly spend")
    head = re.sub(r"\b(?:" + "|".join(p for p, _ in _RELATIVE_DATES) + r"|(?:in\s+the\s+)?(?:last|past)\s+\d+\s+\w+|how\s+much|how\s+many|did|do|does|we|us|our|"
                  r"were|was|have|has|had)\b", " ", head)
    numeric = _best_field(m, re.sub(r"\b(?:top\s+\d+|show|me|what|is|the|total|average|sum|of)\b", " ", head), ("number",))
    if re.search(r"\bmrr\b|recurring\s+revenue", low) and "mrr" in m.fields:
        numeric, agg = m.fields["mrr"], "sum" if agg == "count" else agg
    if agg in ("sum", "avg", "median", "max", "min") and numeric is None:
        money = m.entity.money
        numeric = m.fields.get(money) if money else None
        if numeric is None:
            agg = "count"
    if agg == "count_distinct":
        target = _best_field(m, head, ("dimension",)) or m.fields["id"]
        spec["measures"].append({"field": target.key, "agg": "count_distinct"})
        notes.append(f"Measure: distinct {target.label.lower()}")
    elif agg != "count" and numeric is not None:
        spec["measures"].append({"field": numeric.key, "agg": agg})
        notes.append(f"Measure: {engine._AGG_LABEL[agg].lower()} {numeric.label.lower()}")
    else:
        spec["measures"].append({"agg": "count"})
        notes.append(f"Measure: number of {m.entity.label.lower()}")
    # a rate: "win rate by owner", "conversion rate by source" - the share, as a percentage
    for key, pat in _RATES:
        if re.search(pat, low_nc) and key in m.fields:
            spec["measures"] = [{"field": key, "agg": "avg", "label": m.fields[key].label}]
            notes[-1] = f"Measure: {m.fields[key].label.lower()}"
            break
    else:
        # several measures: "count and total value of quotes", "average discount, total value and number of quotes"
        parts = [p for p in re.split(r"\s*(?:,|\band\b|&|\bplus\b|\bwith\b)\s*", head_raw) if p.strip()]
        many: list[dict[str, Any]] = []
        if len(parts) > 1:
            for p in parts:
                a = next((x for x, pat in _AGG_WORDS if re.search(pat, p)), None)
                if a is None:
                    continue
                if a == "count":
                    ms: dict[str, Any] = {"agg": "count"}
                else:
                    f = _best_field(m, re.sub(r"\b(?:total|average|avg|sum|mean|median|max|min|of|the|show|me|what|is)\b", " ", p), ("number",))
                    f = f or (m.fields.get(m.entity.money) if m.entity.money and re.search(r"value|revenue|amount|worth", p) else None)
                    if f is None:
                        continue
                    ms = {"field": f.key, "agg": "avg" if a == "count_distinct" else a}
                if ms not in many:
                    many.append(ms)
        if len(many) > 1:
            spec["measures"] = many
            notes[-1] = "Measures: " + ", ".join(engine._measure_label(m, x).lower() for x in many)

    # dimensions: the time grain, then "by X and Y"
    grain = next((g for g, pat in _GRAIN_WORDS if re.search(pat, low_nc)), None)
    tail = re.split(r"\b(?:by|per|across|for\s+each|split\s+by|broken\s+down\s+by)\b", positive, maxsplit=1)
    if len(tail) > 1:
        part = re.split(r"\b(?:for|where|with|in\s+the\s+last|last|this|since|as\s+a|as|top|only|excluding|during|between|from|in)\b", tail[1])[0]
        for chunk in re.split(r"\s*(?:,|\band\b|\bthen\b|&|\bvs\.?|\bversus\b)\s*", part):
            chunk = re.sub(r"^(?:by|per)\s+", "", chunk.strip())
            if not chunk or re.fullmatch(r"(?:month|week|day|quarter|year|hour|weekday|date|time)s?", chunk):
                continue
            f = _best_field(m, chunk, ("dimension", "bool", "date"))
            if f is not None and f.key not in [d["field"] for d in spec["dimensions"]]:
                d: dict[str, Any] = {"field": f.key}
                if f.kind == "date":
                    d["grain"] = grain or "month"
                    grain = None
                spec["dimensions"].append(d)
    # "which owner and source has the lowest win rate", "what region wins most", "who converts best"
    which = re.match(r"^\s*(?:which|what)\s+(?!is\b|are\b|was\b|were\b|does\b|do\b)(.+?)\s+(?:has|have|had|is|are|was|were|gets?|got|shows?|wins?|"
                     r"loses?|converts?|closes?|sells?|brings?|makes?|holds?|owns?|did|does|do)\b", positive)
    if not spec["dimensions"] and which:
        for chunk in re.split(r"\s*(?:,|\band\b|&|\bor\b)\s*", which.group(1)):
            f = _best_field(m, chunk, ("dimension",))
            if f is not None and f.key not in [d["field"] for d in spec["dimensions"]] and f.key != "id":
                spec["dimensions"].append({"field": f.key})
    elif not spec["dimensions"] and re.match(r"^\s*who\b", positive):
        owner = next((k for k in ("owner_name", "lead.owner_name", "technician.name") if k in m.fields), None)
        if owner:
            spec["dimensions"].append({"field": owner})
    if grain:
        spec["dimensions"].insert(0, {"field": m.entity.date, "grain": grain})
    if spec["dimensions"]:
        notes.append("By " + ", ".join(engine._dim_label(m, d).lower() for d in spec["dimensions"]))

    # filters
    if re.search(r"\bb2b\b|\bbusiness\b|\benterprise\b", low) or re.search(r"\bb2c\b|\bconsumer\b|\bretail\b", low):
        seg = "B2B" if re.search(r"\bb2b\b|\bbusiness\b|\benterprise\b", low) else "B2C"
        key = next((k for k in ("customer_profile.segment", "profile.segment") if k in m.fields), None)
        if key:
            spec["filters"].append({"field": key, "op": "contains", "value": seg})
            notes.append(f"Only {seg}")
    rel = re.search(r"\b(?:in\s+the\s+)?(?:last|past)\s+(\d+)\s+(day|week|month|year)s?\b", low)
    date_key = next((d["field"] for d in spec["dimensions"] if d.get("grain")), m.entity.date)
    cmp_ = _COMPARE.search(low)
    named = named_period(low, today)
    if cmp_ and cmp_.group(2) == cmp_.group(4):
        # "this month vs last month": both periods, side by side
        unit = cmp_.group(2)
        words = [("this" if w == "this" else "last") for w in (cmp_.group(1), cmp_.group(3))]
        starts = [_period_bounds(w, unit, today) for w in words]
        lo = min(s for s, _ in starts)
        ends = [e for _, e in starts]
        hi = None if any(e is None for e in ends) else max(ends) - dt.timedelta(days=1)
        spec["filters"].append({"field": date_key, "op": "between", "value": [lo.isoformat(), hi.isoformat() if hi else ""]})
        if not any(d.get("grain") for d in spec["dimensions"]):
            spec["dimensions"].insert(0, {"field": date_key, "grain": unit})
        notes.append(f"{cmp_.group(0).capitalize()} - side by side by {unit}")
    elif named[0] or named[1]:
        spec["filters"].append({"field": date_key, "op": "between", "value": [named[0] or "", named[1] or ""]})
        notes.append(named[2].capitalize() if named[2] else "Period")
    elif rel:
        days = int(rel.group(1)) * {"day": 1, "week": 7, "month": 30, "year": 365}[rel.group(2)]
        spec["filters"].append({"field": date_key, "op": "last_n_days", "value": days})
        notes.append(f"Last {rel.group(1)} {rel.group(2)}s")
    else:
        for phrase, op in _RELATIVE_DATES:
            if re.search(rf"\b{phrase}\b", low):
                spec["filters"].append({"field": date_key, "op": op})
                notes.append(phrase.capitalize())
                break
    # status words: "prospects", "open tickets", "won deals", "overdue invoices"
    nouns = []
    status_text = positive
    for _, pat in _RATES:  # "win rate" is the measure, not "won deals only"
        status_text = re.sub(pat, " ", status_text)
    for flt, noun in status_filters(entity, status_text):
        if flt["field"] in m.fields and flt["field"] not in [d["field"] for d in spec["dimensions"]]:
            spec["filters"].append(flt)
            nouns.append(noun)
            notes.append(f"Only {noun}")
    spec["noun"] = nouns[0] if nouns else None
    filtered = {x["field"] for x in spec["filters"]}
    dim_fields = [d["field"] for d in spec["dimensions"]]

    def picklist(text_: str) -> dict[str, list[str]]:
        out_: dict[str, list[str]] = {}
        for f in m.fields.values():  # "active orders", "critical tickets": a picklist value said outright
            if f.values and "." not in f.key and f.key not in dim_fields and f.key not in filtered:
                said_ = [v for v in f.values if re.search(rf"\b{re.escape(v.lower().replace('_', ' '))}(?:s|es)?\b", text_)]
                if said_ and len(said_) < len(f.values):
                    out_[f.key] = said_
        return out_

    for key, said in picklist(positive).items():
        spec["filters"].append({"field": key, "op": "in", "value": said})
        notes.append(f"{m.fields[key].label}: {', '.join(said)}")
    # left out: "excluding cancelled", "other than North"
    for span in negated:
        for key, said in {**picklist(span), **data_values(db, tenant_id, m, span)}.items():
            spec["filters"].append({"field": key, "op": "not_in", "value": said})
            notes.append(f"Leaving out {m.fields[key].label.lower()} {', '.join(said)}")
            spec.setdefault("said", []).append(f"{m.fields[key].label.split('›')[-1].strip().lower()} not {' or '.join(said)}")
            filtered.add(key)

    # "leads in the north region", "referral leads", "deals of Asha Mehta": a value the tenant's data holds in a
    # short text field (region, source, owner, city ...) said outright
    filtered = {x["field"] for x in spec["filters"]} | set(dim_fields)
    for key, said in data_values(db, tenant_id, m, positive).items():
        if key not in filtered:
            spec["filters"].append({"field": key, "op": "in" if len(said) > 1 else "eq", "value": said if len(said) > 1 else said[0]})
            notes.append(f"{m.fields[key].label}: {', '.join(said)}")
            spec.setdefault("said", []).append(f"{m.fields[key].label.split('›')[-1].strip().lower()} {' or '.join(said)}")
    # number conditions: "value over 50k", "discount at least 10%"
    spec["filters"] += num_filters
    notes += num_notes
    if num_notes:
        spec.setdefault("said", []).extend(n.lower() for n in num_notes)

    top = re.search(r"\b(?:top|best|bottom|worst)\s+(\d+)\b", low)
    if top and spec["dimensions"]:
        spec["top"] = {"n": int(top.group(1)), "dir": "asc" if re.search(r"\b(?:bottom|worst)\b", low) else "desc", "other": False}
        notes.append(f"Top {top.group(1)}")
    elif top:
        f = _best_field(m, "name", ("dimension",)) or m.fields["id"]
        spec["dimensions"].append({"field": "customer.name" if "customer.name" in m.fields and re.search(r"customer|client", low) else f.key})
        spec["top"] = {"n": int(top.group(1)), "dir": "desc", "other": False}
    elif spec["dimensions"] and not spec["dimensions"][0].get("grain") and (_ORDER_LOW.search(low) or _ORDER_HIGH.search(low)):
        # "which region has the lowest win rate": ranked by the measure
        spec["sort"] = [{"key": engine.measure_key(spec["measures"][0]), "dir": "asc" if _ORDER_LOW.search(low) else "desc"}]
        notes.append("Lowest first" if _ORDER_LOW.search(low) else "Highest first")
    spec["chart"] = _chart(low, spec)
    spec["title"] = text.strip().rstrip("?.!")[:120]
    return {"spec": spec, "understood": notes, "by": "rules"}


_VALUE_FIELDS_SKIP = re.compile(r"(?:^|_)(?:name|email|phone|mobile|address|title|description|notes?|number|ref|reference|brt_id|code|msisdn|iccid|imsi|"
                                r"serial|token|url|path)$")
# ... but a person's or a catalogue item's name is a category worth filtering by ("leads of Asha Mehta", "Fibre 100 orders")
_VALUE_NAMES_OK = re.compile(r"(?:owner|assigned|assignee|agent|rep|manager|technician|engineer|offering|product|plan|campaign|team|city|state|"
                             r"district|zone|territory|region|tier|template)_?name$")
_VALUE_COMMON = {"the", "all", "any", "new", "open", "other", "none", "yes", "no", "today", "yesterday", "week", "month", "year", "active",
                 "unknown", "default", "na", "n/a", "null", "true", "false", "lead", "leads", "order", "orders", "quote", "quotes", "show", "list"}
_VALUE_CACHE: dict[tuple, tuple[float, dict[str, list[str]]]] = {}
_MAX_DISTINCT = 60  # a field with more different values than this is a free-text field, not a category


def _distinct_values(db: Session, tenant_id: int, m: semantic.Model) -> dict[str, list[str]]:
    """Per short text field of the entity: its distinct values in this tenant's data (cached a few minutes)."""
    import time

    ck = (tenant_id, m.entity.key)
    hit = _VALUE_CACHE.get(ck)
    if hit and time.monotonic() - hit[0] < 60:
        return hit[1]
    out: dict[str, list[str]] = {}
    for key, f in m.fields.items():
        prefix, _, name = key.rpartition(".")
        # the entity's own fields, and those of a joined record that is not a customer ("geo.state", "lead.region")
        if prefix in ("customer",) or prefix not in m.aliases or f.kind != "dimension" or f.values or f.column is None or f.custom \
                or name == "id" or name.endswith("_by") or (_VALUE_FIELDS_SKIP.search(name) and not _VALUE_NAMES_OK.search(name)):
            continue
        tenant_col = getattr(m.aliases[prefix], "tenant_id", None)
        if prefix and tenant_col is None:
            continue
        try:
            q = db.query(f.column).distinct()
            if tenant_col is not None:
                q = q.filter(tenant_col == tenant_id)
            vals = [v for (v,) in q.limit(_MAX_DISTINCT + 1).all() if isinstance(v, str) and v.strip()]
        except Exception:  # noqa: BLE001 - a column that can't be read is simply not offered
            continue
        if 0 < len(vals) <= _MAX_DISTINCT:
            out[key] = vals
    _VALUE_CACHE[ck] = (time.monotonic(), out)
    return out


def data_values(db: Session | None, tenant_id: int | None, m: semantic.Model, low: str) -> dict[str, list[str]]:
    """The field values said in the question: {"region": ["North"], "owner_name": ["Asha Mehta"]}."""
    if db is None or tenant_id is None:
        return {}
    found: dict[str, list[str]] = {}
    for key, vals in _distinct_values(db, tenant_id, m).items():
        said = [v for v in vals if len(v.strip()) >= 3 and v.strip().lower() not in _VALUE_COMMON
                and re.search(rf"(?<![\w-]){re.escape(v.strip().lower())}(?![\w-])", low)]
        # the longest wins when one value sits inside another ("North" within "North East")
        said = [v for v in said if not any(o != v and v.lower() in o.lower() for o in said)]
        if said:
            found[key] = said
    # one value, one field: "Bengaluru" is the city - not also the district of the same name (the entity's own field first)
    seen: dict[str, str] = {}
    for key in sorted(found, key=lambda k: ("." in k, k)):
        vals = [v for v in found[key] if v.lower() not in seen]
        for v in vals:
            seen[v.lower()] = key
        if vals:
            found[key] = vals
        else:
            del found[key]
    return found


def _chart(low: str, spec: dict[str, Any]) -> str:
    dims = spec["dimensions"]
    if re.search(r"\b(?:pie|donut|doughnut|share|split|mix)\b", low) and len(dims) == 1:
        return "donut"
    if re.search(r"\btable\b|\blist\b", low):
        return "table"
    if re.search(r"\bheat\s*map\b", low) and len(dims) == 2:
        return "heatmap"
    if re.search(r"\bfunnel\b", low):
        return "funnel"
    if not dims:
        return "kpi"
    if dims[0].get("grain") and dims[0]["grain"] not in ("weekday", "hour"):
        return "area" if re.search(r"\barea\b", low) else "line"
    if len(dims) == 2:
        return "stacked"
    return "hbar" if spec.get("top") else "bar"


_PROMPT = (
    "You turn a business question about a telecom CRM into a report spec. Answer with JSON only: "
    '{"entity": "<key>", "dimensions": [{"field": "<key>", "grain": "year|quarter|month|week|day|weekday|hour (dates only)"}], '
    '"measures": [{"field": "<numeric key, omit for a count>", "agg": "count|count_distinct|sum|avg|min|max|median"}], '
    '"filters": [{"field": "<key>", "op": "eq|neq|in|not_in|gt|gte|lt|lte|between|contains|not_contains|is_true|is_false|last_n_days|today|'
    'yesterday|this_week|last_week|this_month|last_month|this_quarter|last_quarter|this_year|last_year", "value": ...}], '
    '"top": {"n": <int>, "dir": "desc|asc"} or null, "sort": [{"key": "<measure key e.g. count or avg(win_pct)>", "dir": "asc|desc"}] or null, '
    '"chart": "bar|hbar|stacked|line|area|donut|table|pivot|kpi|heatmap|scatter|funnel", "title": "<short title>"}. '
    "Use only the entities and field keys listed. Dates in dimensions need a grain."
)


def ask(db: Session, tenant_id: int, text: str, use_ai: bool = True) -> dict[str, Any]:
    from app.crm_core import llm

    ruled = rules(db, tenant_id, text)
    target = llm.resolve(db, tenant_id) if use_ai else None
    if target is None:
        return ruled
    import datetime as dt

    low = text.lower()
    ranked = sorted(_ENTITY_WORDS, key=lambda kv: -len(re.findall(rf"\b(?:{kv[1]})", low)))
    candidates = list(dict.fromkeys([ruled["spec"]["entity"], *(k for k, _ in ranked[:3])]))[:3]
    lines = []
    for key in candidates:
        m = semantic.model(db, tenant_id, key)
        known = _distinct_values(db, tenant_id, m)  # the values this tenant's data holds (no customer names)
        fields = "; ".join(f"{f.key} ({f.kind}{'=' + '|'.join(f.values[:8]) if f.values else ''}"
                           f"{' e.g. ' + '|'.join(sorted(known[f.key])[:15]) if f.key in known else ''}{', ' + f.fmt if f.fmt else ''})"
                           for f in m.fields.values())
        lines.append(f"Entity {key} - {m.entity.label}. Fields: {fields}")
    others = ", ".join(f"{k} ({e.label})" for k, e in semantic.ENTITIES.items() if k not in candidates)
    prompt = "\n".join(lines) + f"\nOther entities: {others}\nToday: {dt.date.today().isoformat()}\n" \
        f"The built-in rules read it as: {json.dumps({k: ruled['spec'].get(k) for k in ('entity', 'dimensions', 'measures', 'filters')}, default=str)[:900]}" \
        f" - improve on that where it misses something.\n\nQuestion: {text}"
    try:
        with llm.budget(60):
            answer = llm.chat_json(target, _PROMPT + _EXAMPLES, prompt, max_tokens=700)
            try:
                spec = _checked(db, tenant_id, answer, low, ruled)
            except (ValueError, KeyError, TypeError, AttributeError) as exc:  # one more go, told what was wrong
                answer = llm.chat_json(target, _PROMPT + _EXAMPLES, prompt + f"\n\nYour last answer was rejected: {str(exc)[:200]}. Use only the listed keys.",
                                       max_tokens=700)
                spec = _checked(db, tenant_id, answer, low, ruled)
        return {"spec": spec, "understood": [f"Read by {target.label}"] + [n for n in ruled["understood"] if n.startswith("About")], "by": target.label}
    except (llm.LlmUnavailable, ValueError, KeyError, TypeError, AttributeError) as exc:
        ruled["understood"].append(f"AI model not used ({str(exc)[:120]}) - read with the built-in rules")
        return ruled


_EXAMPLES = (
    " Examples - \"win rate by owner and source this year excluding North\": entity opportunity, dimensions owner + source, measures "
    "[{field: win_pct, agg: avg}], filters [created_at this_year, lead.region not_in [North]]. \"quotes over 50k by month\": entity quote, "
    "dimensions [{field: created_at, grain: month}], filters [{field: total_price, op: gt, value: 50000}]. Use between with [from, to] ISO dates for "
    "named months. Several measures are allowed."
)


def _checked(db: Session, tenant_id: int, answer: dict[str, Any], low: str, ruled: dict[str, Any]) -> dict[str, Any]:
    """The AI's report spec, checked against the reporting model (ValueError when it doesn't hold)."""
    if not isinstance(answer, dict):
        raise ValueError("not a JSON object")
    spec = {k: answer.get(k) for k in ("entity", "dimensions", "measures", "filters", "top", "chart", "title", "sort")}
    spec["dimensions"] = [d for d in spec.get("dimensions") or [] if isinstance(d, dict) and d.get("field")]
    spec["measures"] = [x for x in spec.get("measures") or [] if isinstance(x, dict)] or [{"agg": "count"}]
    spec["filters"] = [f for f in spec.get("filters") or [] if isinstance(f, dict) and f.get("field") and f.get("op", "eq") in engine.OPERATORS]
    spec["top"] = spec.get("top") if isinstance(spec.get("top"), dict) and spec["top"].get("n") else None
    spec["sort"] = [s for s in spec.get("sort") or [] if isinstance(s, dict) and s.get("key")] if isinstance(spec.get("sort"), list) else None
    for d in spec["dimensions"]:
        if not d.get("grain"):
            d.pop("grain", None)
    m = semantic.model(db, tenant_id, str(spec.get("entity")))
    engine.validate(m, spec)
    spec["chart"] = spec.get("chart") if spec.get("chart") in CHARTS else _chart(low, spec)
    spec["title"] = str(spec.get("title") or ruled["spec"]["title"])[:120]
    for k in ("top", "sort"):
        if not spec[k]:
            spec.pop(k)
    return spec


CHARTS = ("bar", "hbar", "stacked", "stacked100", "line", "area", "donut", "pie", "table", "pivot", "kpi", "heatmap", "scatter", "funnel", "treemap", "combo")
