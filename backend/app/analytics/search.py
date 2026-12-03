"""One search across the records people look for: customers, contacts, leads, opportunities, quotes, orders,
tickets, outages, bills, mobile lines, services (assets), premises and products.

The query language (the search box shows the same help):
  fibre north            every word must match (in any of the record's searchable fields)
  "fibre cut"            an exact phrase
  -cancelled             leave out records with this word
  type:order             only these kinds (aliases: in:, is:; several with commas: type:order,ticket)
  status:open|diagnosing one of these values (any field below takes | for "or")
  region:north           a field of the record (each kind lists its fields: name, email, phone, city ...)
  #42  id:42             a record number; a BRT ID (BRT-...) is matched exactly
  created:7d             created in the last 7 days (also 24h, 3m, >2026-11-01, <2026-11-20, 2026-11-01..2026-11-20)
  amount:>1000           a number field compared (>, >=, <, <=, =, a..b)

Only kinds whose page the user may open are searched, and only records within their data visibility."""

from __future__ import annotations

import datetime as dt
import re
import shlex
from dataclasses import dataclass, field
from typing import Any, Callable

from sqlalchemy import Date, DateTime, String, and_, cast, func, not_, or_
from sqlalchemy.orm import Session, aliased

from app.crm_core import access_service
from app.crm_core.access_service import Access
from app.models.assurance import TroubleTicket, WorkOrder
from app.models.catalog import ProductOffering
from app.models.comms import CmContact, CmContactAccount, CmInvoice, CmPremise, CmTicketDetail
from app.models.crm import Lead, Opportunity, Party, Quote
from app.models.fulfillment import Asset
from app.models.mobile import MbLine
from app.models.orders import Order
from app.models.svcops import SoOutage
from app.timeutils import utcnow


def _v(value: Any) -> str:
    """An enum's value, or the text."""
    return str(getattr(value, "value", value) if value is not None else "")


@dataclass
class Kind:
    key: str
    label: str
    plural: str
    icon: str
    page: str
    model: Any
    # (query) -> query: the joins the searchable fields need
    join: Callable[[Any], Any]
    text: Callable[[], list]  # columns free words are matched against
    fields: Callable[[], dict[str, Any]]  # name -> column, for name:value
    title: Callable[[Any], str]
    hint: Callable[[Any], str]
    status: Any = None  # the status column (facets)
    created: Any = None
    amount: Any = None
    entity_type: str | None = None  # opens in the record panel
    party: Callable[[Any], int | None] = lambda r: getattr(r, "party_id", None)
    visibility: str = "party"  # "self" (its own lifecycle type), "party" (through its customer), "none"
    examples: list[str] = field(default_factory=list)


_P = aliased(Party, name="sp")  # the customer a record belongs to, for its name


def _party_join(model):
    return lambda q: q.outerjoin(_P, _P.id == model.party_id)


def _quote_join(q):
    return q.outerjoin(Opportunity, Opportunity.id == Quote.opportunity_id).outerjoin(Lead, Lead.id == Opportunity.lead_id).outerjoin(_P, _P.id == Lead.party_id)


def _opp_join(q):
    return q.outerjoin(Lead, Lead.id == Opportunity.lead_id).outerjoin(_P, _P.id == Lead.party_id)


def _ticket_join(q):
    return q.outerjoin(_P, _P.id == TroubleTicket.party_id).outerjoin(CmTicketDetail, CmTicketDetail.ticket_id == TroubleTicket.id)


def _asset_title(a) -> str:
    return f"{(a.asset_type or 'Service').replace('_', ' ').title()} · {a.identifier or '#' + str(a.id)}"


KINDS: dict[str, Kind] = {k.key: k for k in (
    Kind("party", "Customer", "Customers", "🏢", "customer", Party, lambda q: q,
         lambda: [Party.name, Party.email, Party.phone, Party.brt_id],
         lambda: {"name": Party.name, "email": Party.email, "phone": Party.phone, "type": Party.party_type},
         lambda r: r.name, lambda r: " · ".join(x for x in (_v(r.party_type), r.email, r.phone) if x),
         status=Party.party_type, created=Party.created_at, entity_type="party", party=lambda r: r.id, visibility="self",
         examples=["acme", "email:@gmail.com", "type:customer created:30d"]),
    Kind("contact", "Contact", "Contacts", "👤", "customer", CmContact, lambda q: q,
         lambda: [CmContact.first_name, CmContact.last_name, CmContact.email, CmContact.phone, CmContact.title],
         lambda: {"name": CmContact.last_name, "first": CmContact.first_name, "email": CmContact.email, "phone": CmContact.phone, "title": CmContact.title},
         lambda r: f"{r.first_name} {r.last_name}".strip(), lambda r: " · ".join(x for x in (r.title, r.email, r.phone) if x),
         created=CmContact.created_at, party=lambda r: None, visibility="contact"),
    Kind("lead", "Lead", "Leads", "🎯", "pipeline", Lead, _party_join(Lead),
         lambda: [_P.name, Lead.source, Lead.region, Lead.owner_name, Lead.interested_offering_name, Lead.brt_id],
         lambda: {"customer": _P.name, "source": Lead.source, "region": Lead.region, "owner": Lead.owner_name, "product": Lead.interested_offering_name},
         lambda r: f"Lead #{r.id}" + (f" · {r.party.name}" if getattr(r, "party", None) else ""),
         lambda r: " · ".join(x for x in (_v(r.status).replace("_", " "), r.region, r.interested_offering_name) if x),
         status=Lead.status, created=Lead.created_at, entity_type="lead", visibility="self"),
    Kind("opportunity", "Opportunity", "Opportunities", "💼", "pipeline", Opportunity, _opp_join,
         lambda: [Opportunity.name, Opportunity.offering_name, _P.name, Opportunity.brt_id],
         lambda: {"name": Opportunity.name, "product": Opportunity.offering_name, "customer": _P.name, "stage": Opportunity.stage},
         lambda r: r.name or f"Opportunity #{r.id}", lambda r: " · ".join(x for x in (_v(r.stage).replace("_", " "), r.offering_name) if x),
         status=Opportunity.stage, created=Opportunity.created_at, entity_type="opportunity", party=lambda r: None, visibility="self"),
    Kind("quote", "Quote", "Quotes", "🧾", "pipeline", Quote, _quote_join,
         lambda: [Opportunity.name, _P.name, Quote.brt_id],
         lambda: {"opportunity": Opportunity.name, "customer": _P.name},
         lambda r: f"Quote #{r.id}" + (f" v{r.revision_number}" if (r.revision_number or 1) > 1 else ""),
         lambda r: " · ".join(x for x in (_v(r.status).replace("_", " "), f"{(r.total_price or 0):,.2f}") if x),
         status=Quote.status, created=Quote.created_at, amount=Quote.total_price, entity_type="quote", party=lambda r: None, visibility="self"),
    Kind("order", "Order", "Orders", "📦", "orders", Order, _party_join(Order),
         lambda: [_P.name, Order.order_type, Order.brt_id],
         lambda: {"customer": _P.name, "type": Order.order_type},
         lambda r: f"Order #{r.id}", lambda r: " · ".join(x for x in (_v(r.status).replace("_", " "), _v(r.order_type), f"{(r.monthly_price or 0):,.2f}/mo") if x),
         status=Order.status, created=Order.created_at, amount=Order.monthly_price, entity_type="order", visibility="self"),
    Kind("ticket", "Ticket", "Tickets", "🎫", "tickets", TroubleTicket, _ticket_join,
         lambda: [TroubleTicket.description, TroubleTicket.category, _P.name, CmTicketDetail.ticket_number, CmTicketDetail.ref_number, TroubleTicket.brt_id],
         lambda: {"customer": _P.name, "category": TroubleTicket.category, "severity": TroubleTicket.severity, "priority": TroubleTicket.priority,
                  "number": CmTicketDetail.ticket_number, "owner": CmTicketDetail.owner_name, "group": CmTicketDetail.group_name},
         lambda r: f"Ticket #{r.id} · {r.category}", lambda r: " · ".join(x for x in (r.status, r.severity, (r.description or "")[:60]) if x),
         status=TroubleTicket.status, created=TroubleTicket.created_at),
    Kind("outage", "Outage", "Outages & maintenance", "📡", "tickets", SoOutage, lambda q: q,
         lambda: [SoOutage.number, SoOutage.title, SoOutage.description, SoOutage.region, SoOutage.cause, SoOutage.service_types],
         lambda: {"number": SoOutage.number, "title": SoOutage.title, "region": SoOutage.region, "kind": SoOutage.kind, "severity": SoOutage.severity, "cause": SoOutage.cause},
         lambda r: f"{r.number or '#' + str(r.id)} · {r.title}", lambda r: " · ".join(x for x in (r.kind, r.status, r.region) if x),
         status=SoOutage.status, created=SoOutage.created_at, party=lambda r: None, visibility="none"),
    Kind("work_order", "Work order", "Work orders", "🛠", "field", WorkOrder, lambda q: q,
         lambda: [WorkOrder.kind, WorkOrder.technical_parameters, WorkOrder.scheduled_window, WorkOrder.brt_id],
         lambda: {"kind": WorkOrder.kind},
         lambda r: f"Work order #{r.id} · {(r.kind or '').replace('_', ' ')}", lambda r: " · ".join(x for x in (r.status, r.scheduled_window) if x),
         status=WorkOrder.status, created=WorkOrder.created_at, party=lambda r: None, visibility="order"),
    Kind("invoice", "Bill", "Bills", "💳", "orders", CmInvoice, _party_join(CmInvoice),
         lambda: [CmInvoice.invoice_number, _P.name, CmInvoice.brt_id],
         lambda: {"number": CmInvoice.invoice_number, "customer": _P.name},
         lambda r: f"Bill {r.invoice_number or '#' + str(r.id)}", lambda r: " · ".join(x for x in (_v(r.status).replace("_", " "), f"{(r.total or 0):,.2f}", f"due {r.due_date}" if r.due_date else "") if x),
         status=CmInvoice.status, created=CmInvoice.issue_date, amount=CmInvoice.total),
    Kind("line", "Mobile line", "Mobile lines", "📱", "mobile", MbLine, _party_join(MbLine),
         lambda: [MbLine.msisdn, MbLine.iccid, MbLine.imsi, MbLine.user_name, MbLine.plan, _P.name, MbLine.brt_id],
         lambda: {"number": MbLine.msisdn, "msisdn": MbLine.msisdn, "sim": MbLine.iccid, "iccid": MbLine.iccid, "plan": MbLine.plan, "user": MbLine.user_name,
                  "payment": MbLine.payment_type, "customer": _P.name},
         lambda r: r.msisdn or f"Line #{r.id}", lambda r: " · ".join(x for x in (r.status, r.plan, r.payment_type, r.user_name) if x),
         status=MbLine.status, created=MbLine.created_at, amount=MbLine.balance),
    Kind("asset", "Service", "Services (assets)", "🔌", "customer", Asset, lambda q: q,
         lambda: [Asset.identifier, Asset.asset_type, Asset.inventory_system_ref, Asset.brt_id],
         lambda: {"identifier": Asset.identifier, "type": Asset.asset_type, "ref": Asset.inventory_system_ref},
         _asset_title, lambda r: r.status or "",
         status=Asset.status, created=Asset.created_at, party=lambda r: None, visibility="none"),
    Kind("premise", "Premises", "Premises", "📍", "customer", CmPremise, lambda q: q,
         lambda: [CmPremise.address, CmPremise.city, CmPremise.region, CmPremise.postal_code],
         lambda: {"address": CmPremise.address, "city": CmPremise.city, "region": CmPremise.region, "pin": CmPremise.postal_code, "type": CmPremise.premise_type},
         lambda r: r.address, lambda r: " · ".join(x for x in (r.city, r.region, r.postal_code) if x),
         created=CmPremise.created_at, party=lambda r: None, visibility="none"),
    Kind("product", "Product", "Products", "🏷", "catalog", ProductOffering, lambda q: q,
         lambda: [ProductOffering.name, ProductOffering.segment, ProductOffering.brt_id],
         lambda: {"name": ProductOffering.name, "segment": ProductOffering.segment},
         lambda r: r.name, lambda r: " · ".join(x for x in (r.segment, r.status, f"{(r.price or 0):,.2f}") if x),
         status=ProductOffering.status, created=ProductOffering.created_at, amount=ProductOffering.price, party=lambda r: None, visibility="none"),
)}

ALIASES = {
    "customer": "party", "customers": "party", "account": "party", "accounts": "party", "prospect": "party",
    "contacts": "contact", "person": "contact", "people": "contact",
    "leads": "lead", "opp": "opportunity", "opps": "opportunity", "opportunities": "opportunity", "deal": "opportunity", "deals": "opportunity",
    "quotes": "quote", "orders": "order", "tickets": "ticket", "case": "ticket", "cases": "ticket", "incident": "ticket",
    "outages": "outage", "maintenance": "outage", "workorder": "work_order", "job": "work_order", "jobs": "work_order",
    "bill": "invoice", "bills": "invoice", "invoices": "invoice", "lines": "line", "mobile": "line", "msisdn": "line", "sim": "line",
    "assets": "asset", "service": "asset", "services": "asset", "premises": "premise", "site": "premise", "address": "premise",
    "products": "product", "offering": "product", "offerings": "product", "plan": "product",
}

_STATUS_WORDS = {"status", "state", "stage"}
_TYPE_WORDS = {"type", "in", "is", "kind"}
_CREATED_WORDS = {"created", "date", "since", "on"}
_AMOUNT_WORDS = {"amount", "price", "total", "value", "balance"}


@dataclass
class Parsed:
    words: list[str] = field(default_factory=list)
    phrases: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    kinds: list[str] = field(default_factory=list)
    filters: list[tuple[str, list[str], bool]] = field(default_factory=list)  # (name, values, negated)
    ids: list[int] = field(default_factory=list)
    brt_ids: list[str] = field(default_factory=list)
    created: tuple[dt.datetime | None, dt.datetime | None] | None = None
    amount: tuple[str, float, float | None] | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.words or self.phrases or self.ids or self.brt_ids or self.filters or self.created or self.amount or self.exclude)


def _kind_key(word: str) -> str | None:
    w = word.strip().lower()
    return w if w in KINDS else ALIASES.get(w)


def _when(text: str, now: dt.datetime) -> dt.datetime | None:
    m = re.fullmatch(r"(\d+)\s*(h|d|w|m|y)", text)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        days = {"h": n / 24, "d": n, "w": 7 * n, "m": 30 * n, "y": 365 * n}[unit]
        return now - dt.timedelta(days=days)
    if text in ("today",):
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    if text in ("yesterday",):
        return (now - dt.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        return dt.datetime.fromisoformat(text)
    except ValueError:
        return None


def _range(value: str, now: dt.datetime) -> tuple[dt.datetime | None, dt.datetime | None] | None:
    value = value.strip().lower()
    if ".." in value:
        a, b = value.split("..", 1)
        start, end = _when(a, now) if a else None, _when(b, now) if b else None
        if end is not None and len(b) <= 10:
            end = end + dt.timedelta(days=1)  # a date includes the whole day
        return (start, end) if (start or end) else None
    for op in (">=", "<=", ">", "<"):
        if value.startswith(op):
            at = _when(value[len(op):], now)
            if at is None:
                return None
            return (at, None) if op[0] == ">" else (None, at)
    if re.fullmatch(r"\d+\s*(h|d|w|m|y)|today|yesterday", value):
        return (_when(value, now), None)
    day = _when(value, now)
    return (day, day + dt.timedelta(days=1)) if day else None


def _number(value: str) -> tuple[str, float, float | None] | None:
    value = value.replace(",", "").strip()
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\.\.(-?\d+(?:\.\d+)?)", value)
    if m:
        return ("between", float(m.group(1)), float(m.group(2)))
    m = re.fullmatch(r"(>=|<=|>|<|=)?\s*(-?\d+(?:\.\d+)?)", value)
    if m:
        return (m.group(1) or "=", float(m.group(2)), None)
    return None


def parse(q: str, now: dt.datetime | None = None) -> Parsed:
    now = now or utcnow()
    out = Parsed()
    try:
        tokens = shlex.split(q or "", posix=True)
    except ValueError:  # an unclosed quote: read it as plain words
        tokens = (q or "").replace('"', " ").split()
    raw_phrases = set(re.findall(r'"([^"]+)"', q or ""))
    for token in tokens:
        if not token:
            continue
        negated = token.startswith("-") and len(token) > 1
        body = token[1:] if negated else token
        if token in raw_phrases or (" " in token):
            (out.exclude if negated else out.phrases).append(body.lower())
            continue
        m = re.fullmatch(r"([A-Za-z_]+):(.*)", body)
        if m and m.group(2):
            name, value = m.group(1).lower(), m.group(2)
            if name in _TYPE_WORDS:
                for part in re.split(r"[,|]", value):
                    key = _kind_key(part)
                    if key and key not in out.kinds:
                        out.kinds.append(key)
                    elif not key:
                        out.notes.append(f"'{part}' isn't a kind of record")
            elif name == "id":
                out.ids += [int(x) for x in re.split(r"[,|]", value) if x.strip().lstrip("#").isdigit()]
            elif name in _CREATED_WORDS:
                rng = _range(value, now)
                if rng:
                    out.created = rng
                else:
                    out.notes.append(f"couldn't read the date '{value}' (try 7d, >2026-11-01 or 2026-11-01..2026-11-20)")
            elif name in _AMOUNT_WORDS:
                num = _number(value)
                if num:
                    out.amount = num
                else:
                    out.notes.append(f"couldn't read the amount '{value}' (try >1000 or 500..2000)")
            else:
                out.filters.append(("status" if name in _STATUS_WORDS else name, [v for v in value.lower().split("|") if v], negated))
            continue
        if re.fullmatch(r"#\d+", body):
            out.ids.append(int(body[1:]))
            continue
        if re.fullmatch(r"brt-[\w-]+", body, re.I):
            out.brt_ids.append(body.upper())
            continue
        (out.exclude if negated else out.words).append(body.lower())
    return out


def _contains(col, text: str):
    return func.lower(func.coalesce(cast(col, String), "")).like(f"%{text}%")


def _visible_party_ids(db: Session, access: Access) -> set[int] | None:
    return access_service.visible_ids(db, access, "party")


def _restrict(db: Session, access: Access, kind: Kind, query):
    """Only what the user may see: the record type's own visibility, else through its customer."""
    if access.unrestricted:
        return query
    model = kind.model
    if kind.visibility == "self":
        return access_service.apply(query, model, db, access, kind.key)
    parties = _visible_party_ids(db, access)
    if parties is None:
        return query
    if kind.visibility == "party":
        return query.filter(model.party_id.in_(parties or {-1}))
    if kind.visibility == "contact":
        linked = db.query(CmContactAccount.contact_id).filter(CmContactAccount.party_id.in_(parties or {-1}))
        return query.filter(CmContact.id.in_(linked))
    if kind.visibility == "order":
        orders = access_service.visible_ids(db, access, "order")
        return query if orders is None else query.filter(WorkOrder.order_id.in_(orders or {-1}))
    return query  # reference data everyone with the page sees (outages, products, premises, services)


def _filtered(db: Session, access: Access, tenant_id: int, kind: Kind, parsed: Parsed):
    """The kind's query with every condition, or None when a condition can't apply to it."""
    model = kind.model
    query = kind.join(db.query(model).filter(model.tenant_id == tenant_id))
    text = kind.text()
    fields = kind.fields()
    conditions = []
    for word in parsed.words + parsed.phrases:
        if parsed.ids and not parsed.words and not parsed.phrases:
            break
        conditions.append(or_(*[_contains(c, word) for c in text]))
    for word in parsed.exclude:
        conditions.append(not_(or_(*[_contains(c, word) for c in text])))
    for name, values, negated in parsed.filters:
        col = kind.status if name == "status" else fields.get(name)
        if col is None:
            return None  # this kind has no such field
        cond = or_(*[_contains(col, v) if name != "status" else func.lower(cast(col, String)) == v.replace(" ", "_") for v in values])
        if name == "status":
            cond = or_(cond, *[func.lower(cast(col, String)).like(f"%{v.replace(' ', '_')}%") for v in values])
        conditions.append(not_(cond) if negated else cond)
    if parsed.ids:
        conditions.append(model.id.in_(parsed.ids))
    if parsed.brt_ids:
        if not hasattr(model, "brt_id"):
            return None
        conditions.append(func.upper(model.brt_id).in_(parsed.brt_ids))
    if parsed.created:
        if kind.created is None:
            return None
        start, end = parsed.created
        col = kind.created
        is_date = isinstance(getattr(col, "type", None), Date) and not isinstance(col.type, DateTime)
        if start is not None:
            conditions.append(col >= (start.date() if is_date else start))
        if end is not None:
            conditions.append(col < (end.date() if is_date else end))
    if parsed.amount:
        if kind.amount is None:
            return None
        op, a, b = parsed.amount
        col = kind.amount
        conditions.append({">": col > a, ">=": col >= a, "<": col < a, "<=": col <= a, "=": col == a}.get(op, and_(col >= a, col <= (b or a))))
    if conditions:
        query = query.filter(and_(*conditions))
    return _restrict(db, access, kind, query)


def _score(title: str, hint: str, parsed: Parsed) -> int:
    t, h = title.lower(), hint.lower()
    score = 0
    for w in parsed.words + parsed.phrases:
        if t == w:
            score += 100
        elif t.startswith(w):
            score += 50
        elif re.search(rf"\b{re.escape(w)}", t):
            score += 30
        elif w in t:
            score += 20
        elif w in h:
            score += 8
        else:
            score += 2  # matched in a field that isn't shown
    return score


def _kinds_for(access: Access, parsed: Parsed, only: list[str] | None) -> list[Kind]:
    pages = set(access.pages)
    wanted = [k for k in (only or parsed.kinds or list(KINDS)) if k in KINDS]
    return [KINDS[k] for k in wanted if KINDS[k].page in pages or access.user.role == "admin"]


def search(db: Session, tenant_id: int, access: Access, q: str, kinds: list[str] | None = None, limit: int = 8) -> dict[str, Any]:
    parsed = parse(q)
    limit = max(1, min(limit, 50))
    allowed = _kinds_for(access, parsed, kinds)
    groups: list[dict[str, Any]] = []
    unknown_fields: set[str] = set()
    if not parsed.empty:
        for kind in allowed:
            query = _filtered(db, access, tenant_id, kind, parsed)
            if query is None:
                continue
            total = query.order_by(None).with_entities(func.count(func.distinct(kind.model.id))).scalar() or 0
            if not total:
                continue
            rows = query.distinct().order_by(kind.model.id.desc()).limit(max(limit * 4, 40)).all()
            items = []
            for r in rows:
                title, hint = kind.title(r), kind.hint(r)
                items.append({"id": r.id, "title": title, "hint": hint, "status": _v(getattr(r, kind.status.key, "")) if kind.status is not None else "",
                              "brt_id": getattr(r, "brt_id", None), "party_id": kind.party(r), "entity_type": kind.entity_type, "page": kind.page,
                              "score": _score(title, hint, parsed)})
            items.sort(key=lambda i: (-i["score"], -i["id"]))
            facets = []
            if kind.status is not None:
                facet_rows = query.order_by(None).with_entities(kind.status, func.count(func.distinct(kind.model.id))).group_by(kind.status).all()
                facets = sorted(({"value": _v(v), "count": c} for v, c in facet_rows if v is not None), key=lambda f: -f["count"])[:8]
            groups.append({"kind": kind.key, "label": kind.plural, "icon": kind.icon, "page": kind.page, "total": total,
                           "items": items[:limit], "facets": facets, "best": items[0]["score"] if items else 0})
        named = {name for name, _, _ in parsed.filters if name != "status"}
        for name in named:
            if not any(name in k.fields() for k in allowed):
                unknown_fields.add(name)
    groups.sort(key=lambda g: (-g["best"], -g["total"]))
    notes = list(parsed.notes) + [f"no record kind has a '{n}' field" for n in sorted(unknown_fields)]
    return {
        "query": q,
        "understood": _explain(parsed),
        "groups": groups,
        "total": sum(g["total"] for g in groups),
        "notes": notes,
        "kinds": [{"key": k.key, "label": k.plural, "icon": k.icon, "fields": sorted(k.fields()) + (["status"] if k.status is not None else [])
                   + (["created"] if k.created is not None else []) + (["amount"] if k.amount is not None else [])}
                  for k in _kinds_for(access, Parsed(), None)],
    }


def _explain(p: Parsed) -> list[str]:
    out = []
    if p.kinds:
        out.append("in " + ", ".join(KINDS[k].plural for k in p.kinds))
    out += [f'has "{w}"' for w in p.words + p.phrases]
    out += [f'without "{w}"' for w in p.exclude]
    for name, values, neg in p.filters:
        out.append(f"{name} {'is not' if neg else 'is'} {' or '.join(values)}")
    if p.ids:
        out.append("number " + ", ".join(f"#{i}" for i in p.ids))
    out += [f"BRT ID {b}" for b in p.brt_ids]
    if p.created:
        start, end = p.created
        out.append("created " + " and ".join(x for x in (f"from {start:%d %b %Y}" if start else "", f"before {end:%d %b %Y}" if end else "") if x))
    if p.amount:
        op, a, b = p.amount
        out.append(f"amount {a:,.0f}–{b:,.0f}" if op == "between" else f"amount {op} {a:,.0f}")
    return out
