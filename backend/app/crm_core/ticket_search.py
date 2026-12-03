"""Finding tickets - one search box that understands plain language, plus a filter for every ticket parameter.

    interpret("critical broadband tickets for Acme reopened this week")
      -> filters {severity: critical, product_line: connectivity, customer: Acme, reopened: true, created_from: <monday>}
         and the chips the page shows ("Severity: critical", ...), each removable

What the words can say (rules first - instant and predictable; the AI, when set up, reads what the rules left over):
  a ticket          TT-000123, ticket 123, #123
  an outage         INC-000004, CHG-000002 (the tickets an outage raised or linked)
  status            open / unresolved / pending, resolved / closed / fixed, reopened, pending verification, diagnosing
  how urgent        critical, high, medium, low; P1..P4; urgent
  where from        network / outage, order fallout, proactive (raised for an outage), customer
  product           broadband / fibre / internet, mobile / SIM, voice / VoIP, billing
  customer          for / of / from <name>, a phone number, an email, business / B2B, consumer / B2C
  who has it        assigned to <name or team>, unassigned; with a technician / dispatched, no technician
  late              overdue / breached (past the committed time and still open)
  when              today, yesterday, this week, last week, this month, last N days, since 2026-11-01, older than N days
  equipment         an identifier like BLR-EX-01 (the service item the ticket is on)
  anything else     looked for in the description, category, resolution and numbers

search() applies the filters with the caller's data scope and returns the tickets with what a list needs (customer,
team, technician and visit, outage, SLA state) and counts per status / severity / priority / origin / product.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

from sqlalchemy import and_, exists, func, or_
from sqlalchemy.orm import Session

from app.models.assurance import Technician, TechnicianAssignment, TroubleTicket, WorkOrder
from app.models.comms import CmTicketDetail
from app.models.crm import Party, PartyProfile
from app.models.field_service import FsRequestDetail
from app.models.lifecycle import EntityRecordMeta, Position
from app.timeutils import utcnow

CLOSED = ("resolved", "closed")
SORTS = ("newest", "oldest", "priority", "severity", "updated")
FILTERS = ("ticket", "outage", "status", "severity", "priority", "origin", "product_line", "category", "sla_class", "segment", "customer",
           "assignee", "unassigned", "technician", "dispatched", "overdue", "reopened", "created_from", "created_to", "node", "text")
_SEV_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}
_PRODUCTS = [("connectivity", r"\b(?:broadband|fib(?:re|er)|internet|ftth|wi-?fi|connectivity|router|ont)\b"),
             ("mobile", r"\b(?:mobile|sim|cellular|4g|5g|signal|network\s+coverage)\b"),
             ("voip", r"\b(?:voip|voice|landline|calls?|phone\s+line)\b"), ("billing", r"\b(?:billing|bill|invoice|charge[sd]?)\b")]
_LABELS = {"ticket": "Ticket", "outage": "Outage", "status": "Status", "severity": "Severity", "priority": "Priority", "origin": "Raised by",
           "product_line": "Product", "category": "Category", "sla_class": "SLA", "segment": "Customer type", "customer": "Customer",
           "assignee": "Assigned to", "unassigned": "Unassigned", "technician": "Technician", "dispatched": "Technician sent",
           "overdue": "Overdue", "reopened": "Reopened", "created_from": "Raised from", "created_to": "Raised until", "node": "Equipment",
           "text": "Words"}
_STOP = {"ticket", "tickets", "show", "me", "find", "list", "all", "the", "a", "an", "of", "for", "with", "and", "that", "are", "is", "which",
         "what", "any", "please", "get", "search", "in", "on", "from", "by", "to", "raised", "opened", "created", "case", "cases", "issue", "issues",
         "complaint", "complaints", "our", "my"}


def _date(text: str) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(text)
    except ValueError:
        return None


def interpret(q: str, now: dt.datetime | None = None) -> tuple[dict[str, Any], str]:
    """(filters, the words left over) from plain language - rules only."""
    now = now or utcnow()
    t = " " + " ".join((q or "").split()) + " "
    f: dict[str, Any] = {}

    def take(pattern: str, flags: int = re.I) -> re.Match | None:
        nonlocal t
        m = re.search(pattern, t, flags)
        if m:
            t = t[: m.start()] + " " + t[m.end():]
        return m

    if m := take(r"(?:\bTT[-\s]?|\bticket\s+(?:no\.?\s*|number\s+)?|#)(\d{1,9})\b"):
        f["ticket"] = int(m.group(1))
    if m := take(r"\b(INC|CHG)[-\s]?(\d{1,6})\b"):
        f["outage"] = f"{m.group(1).upper()}-{int(m.group(2)):06d}"
    if m := take(r"[\w.+-]+@[\w-]+\.[\w.]{2,}"):
        f["customer"] = m.group(0)
    elif m := take(r"(?<!\d)(?:\+?91[\s-]?)?([6-9]\d{9})(?!\d)"):
        f["customer"] = m.group(1)
    if take(r"\b(?:re-?opened|reopen)\b"):
        f["reopened"] = True
    if take(r"\bpending\s+verification\b|\bto\s+verify\b"):
        f["status"] = "pending_verification"
    elif take(r"\b(?:unresolved|open|pending|outstanding|active|not\s+(?:yet\s+)?(?:fixed|resolved|closed))\b"):
        f["status"] = "open"
    elif take(r"\b(?:resolved|closed|fixed|done|completed)\b"):
        f["status"] = "resolved"
    elif take(r"\bdiagnos\w*\b"):
        f["status"] = "diagnosing"
    if take(r"\b(?:overdue|breach(?:ed|ing)?|late|past\s+(?:due|sla))\b"):
        f["overdue"] = True
    if m := take(r"\bP([1-4])\b", 0):
        f["priority"] = f"P{m.group(1)}"
    for sev in ("critical", "high", "medium", "low"):
        if take(rf"\b{sev}(?:\s+(?:severity|priority))?\b"):
            f["severity"] = sev
            break
    else:
        if take(r"\b(?:urgent|severe|major)\b"):
            f["severity"] = "critical"
    if take(r"\b(?:order\s+)?fallout\b"):
        f["origin"] = "fallout"
    elif take(r"\bproactive\b"):
        f["origin"] = "proactive"
    elif take(r"\b(?:network|outage)\s+tickets?\b|\bparent\s+tickets?\b"):
        f["origin"] = "network"
    for line, words in _PRODUCTS:
        if take(words):
            f["product_line"] = line
            break
    if take(r"\b(?:business|b2b|enterprise|corporate)\b"):
        f["segment"] = "B2B"
    elif take(r"\b(?:consumer|residential|b2c|retail|home)\b"):
        f["segment"] = "B2C"
    if take(r"\bunassigned\b|\bnot\s+assigned\b|\bnobody\s+(?:has|owns)\b"):
        f["unassigned"] = True
    elif m := take(r"\bassigned\s+to\s+([\w .&'-]+?)(?=\s+(?:with|for|from|since|in|on|that|who|today|yesterday|this|last|older)\b|\s*$)"):
        f["assignee"] = m.group(1).strip()
    if take(r"\b(?:no|without)\s+(?:a\s+)?(?:technician|engineer|visit)\b|\bnot\s+dispatched\b"):
        f["dispatched"] = False
    elif m := take(r"\b(?:technician|engineer)\s+([A-Z][\w'-]+(?:\s+[A-Z][\w'-]+)?)", 0):
        f["technician"] = m.group(1)
    elif take(r"\b(?:with\s+(?:a\s+)?(?:technician|engineer)|dispatched|visit\s+booked|technician\s+sent)\b"):
        f["dispatched"] = True
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if take(r"\btoday\b"):
        f["created_from"] = day
    elif take(r"\byesterday\b"):
        f["created_from"], f["created_to"] = day - dt.timedelta(days=1), day
    elif take(r"\bthis\s+week\b"):
        f["created_from"] = day - dt.timedelta(days=day.weekday())
    elif take(r"\blast\s+week\b"):
        monday = day - dt.timedelta(days=day.weekday())
        f["created_from"], f["created_to"] = monday - dt.timedelta(days=7), monday
    elif take(r"\bthis\s+month\b"):
        f["created_from"] = day.replace(day=1)
    elif m := take(r"\b(?:last|past|in\s+the\s+last)\s+(\d{1,3})\s+days?\b"):
        f["created_from"] = day - dt.timedelta(days=int(m.group(1)))
    elif m := take(r"\bolder\s+than\s+(\d{1,3})\s+days?\b"):
        f["created_to"] = day - dt.timedelta(days=int(m.group(1)))
    if m := take(r"\bsince\s+(\d{4}-\d{2}-\d{2})\b"):
        f["created_from"] = _date(m.group(1)) or f.get("created_from")
    if m := take(r"\b(?:until|before)\s+(\d{4}-\d{2}-\d{2})\b"):
        f["created_to"] = _date(m.group(1)) or f.get("created_to")
    if m := take(r"\b([A-Z]{2,}[A-Z0-9]*(?:[-/][A-Z0-9]+)+)\b", 0):
        f["node"] = m.group(1)
    if "customer" not in f and (m := take(r"\b(?:for|of|from|customer|account)\s+([A-Z][\w&.'-]*(?:\s+[A-Z][\w&.'-]*){0,4})", 0)):
        f["customer"] = m.group(1).strip()
    words = [w for w in re.findall(r"[\w'-]+", t) if w.lower() not in _STOP]
    return f, " ".join(words)


def _ai(db: Session, tenant_id: int, q: str, rest: str, have: dict[str, Any]) -> dict[str, Any]:
    """What the AI reads into the words the rules didn't place (e.g. 'customers complaining the speed dropped after
    the upgrade'): a filter or two and the words to look for. Checked - unknown keys and values are dropped."""
    from app.crm_core import llm

    system = ("You turn a support agent's search for trouble tickets into filters. JSON only: {\"filters\": {...}, \"text\": \"<words to look for in the "
              "description, or empty>\"}. Allowed filters: status (open|resolved|diagnosing|pending_verification), severity (critical|high|medium|low), "
              "priority (P1..P4), origin (customer|network|fallout|proactive), product_line (connectivity|mobile|voip|billing), segment (B2B|B2C), "
              "customer (a name), assignee (a person or team), dispatched (true|false), overdue (true), reopened (true). Use only what the search says.")

    def usable(a: dict[str, Any]) -> bool:
        return isinstance(a.get("filters"), dict)

    try:
        with llm.budget(12):
            answer, _ = llm.chat_json_smart(db, tenant_id, system, f"Search: {q}\nAlready understood: {have}\nNot yet placed: {rest}", check=usable, max_tokens=250)
    except Exception:  # noqa: BLE001 - LlmUnavailable or anything else: the rules' reading stands
        return {}
    allowed = {"status": {"open", "resolved", "diagnosing", "pending_verification"}, "severity": set(_SEV_RANK), "priority": {"P1", "P2", "P3", "P4"},
               "origin": {"customer", "network", "fallout", "proactive"}, "product_line": {"connectivity", "mobile", "voip", "billing"},
               "segment": {"B2B", "B2C"}}
    out: dict[str, Any] = {}
    for k, v in (answer.get("filters") or {}).items():
        if k in allowed and str(v) in allowed[k]:
            out[k] = str(v)
        elif k in ("customer", "assignee") and isinstance(v, str) and 1 < len(v) < 80:
            out[k] = v.strip()
        elif k in ("dispatched", "overdue", "reopened") and isinstance(v, bool):
            out[k] = v
    if isinstance(answer.get("text"), str):
        out["text"] = answer["text"].strip()[:120]
    return out


def _bool(v: Any) -> bool | None:
    if v in (None, ""):
        return None
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def chips(filters: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for k in FILTERS:
        v = filters.get(k)
        if v in (None, "", False) and not (k == "dispatched" and v is False):
            continue
        shown = v.strftime("%d %b %Y") if isinstance(v, dt.datetime) else ("no" if v is False else "yes" if v is True else str(v).replace("_", " "))
        out.append({"key": k, "label": _LABELS[k], "value": shown})
    return out


def search(db: Session, tenant_id: int, visible: set[int] | None, q: str = "", given: dict[str, Any] | None = None, sort: str = "newest",
           limit: int = 100, use_ai: bool = True) -> dict[str, Any]:
    given = {k: v for k, v in (given or {}).items() if k in FILTERS and v not in (None, "")}
    read, rest = interpret(q)
    read_by = "rules"
    if use_ai and rest and len(rest.split()) >= 3:
        extra = _ai(db, tenant_id, q, rest, read)
        if extra:
            read_by = "rules + AI"
            text = extra.pop("text", None)
            read.update({k: v for k, v in extra.items() if k not in read})
            rest = text if text is not None else rest
    filters = {**read, **given}  # what the person set in the filter panel wins over what the words say
    if rest and "text" not in given:
        filters["text"] = rest
    for k in ("created_from", "created_to"):
        if isinstance(filters.get(k), str):
            filters[k] = _date(filters[k]) or None
    for k in ("unassigned", "dispatched", "overdue", "reopened"):
        if k in filters:
            filters[k] = _bool(filters[k])
    now = utcnow()

    meta = and_(EntityRecordMeta.tenant_id == tenant_id, EntityRecordMeta.entity_type == "ticket", EntityRecordMeta.entity_id == TroubleTicket.id)
    query = (db.query(TroubleTicket, CmTicketDetail, Party, PartyProfile, EntityRecordMeta)
             .outerjoin(CmTicketDetail, CmTicketDetail.ticket_id == TroubleTicket.id)
             .outerjoin(Party, Party.id == TroubleTicket.party_id)
             .outerjoin(PartyProfile, PartyProfile.party_id == Party.id)
             .outerjoin(EntityRecordMeta, meta)
             .filter(TroubleTicket.tenant_id == tenant_id))
    if visible is not None:
        query = query.filter(or_(TroubleTicket.party_id.is_(None), TroubleTicket.party_id.in_(visible or {0})))
    if filters.get("ticket"):
        n = int(filters["ticket"])
        query = query.filter(or_(TroubleTicket.id == n, CmTicketDetail.ticket_number == f"TT-{n:06d}"))
    if filters.get("outage"):
        from app.models.svcops import SoImpact, SoOutage

        outage = db.query(SoOutage).filter(SoOutage.tenant_id == tenant_id, SoOutage.number == filters["outage"]).first()
        ids = {i for (i,) in db.query(SoImpact.ticket_id).filter(SoImpact.outage_id == outage.id, SoImpact.ticket_id.isnot(None))} if outage else set()
        if outage and outage.parent_ticket_id:
            ids.add(outage.parent_ticket_id)
        query = query.filter(or_(TroubleTicket.id.in_(ids or {0}), CmTicketDetail.ref_number == filters["outage"]))
    status = filters.get("status")
    if status == "open":
        query = query.filter(TroubleTicket.status.notin_(CLOSED))
    elif status == "resolved":
        query = query.filter(TroubleTicket.status.in_(CLOSED))
    elif status == "pending_verification":
        query = query.filter(CmTicketDetail.sub_status == "pending_verification")
    elif status:
        query = query.filter(TroubleTicket.status == status)
    for key, column in (("severity", TroubleTicket.severity), ("priority", TroubleTicket.priority), ("sla_class", TroubleTicket.sla_class)):
        if filters.get(key):
            query = query.filter(func.lower(column) == str(filters[key]).lower())
    if filters.get("product_line"):
        query = query.filter(or_(TroubleTicket.product_line.ilike(f"%{filters['product_line']}%"), TroubleTicket.category.ilike(f"{filters['product_line']}%")))
    if filters.get("category"):
        query = query.filter(TroubleTicket.category.ilike(f"%{filters['category']}%"))
    if filters.get("origin"):
        if filters["origin"] == "customer":
            query = query.filter(or_(CmTicketDetail.origin.is_(None), CmTicketDetail.origin == "customer"))
        else:
            query = query.filter(CmTicketDetail.origin == filters["origin"])
    if filters.get("segment"):
        seg = filters["segment"].upper()
        query = query.filter(PartyProfile.segment.ilike(f"{seg}%") if seg == "B2B" else or_(PartyProfile.segment.ilike("B2C%"), and_(
            PartyProfile.segment.is_(None), Party.party_type == "individual")))
    if filters.get("customer"):
        c = str(filters["customer"]).strip()
        like = f"%{c}%"
        digits = re.sub(r"\D", "", c)
        conds = [Party.name.ilike(like), Party.email.ilike(like), Party.brt_id == c]
        if len(digits) >= 6:
            conds.append(Party.phone.ilike(f"%{digits[-10:]}%"))
        if c.isdigit():
            conds.append(Party.id == int(c))
        query = query.filter(or_(*conds))
    if filters.get("unassigned"):
        query = query.filter(or_(EntityRecordMeta.id.is_(None), and_(EntityRecordMeta.owner_user_id.is_(None), EntityRecordMeta.owner_position_id.is_(None),
                                                                     EntityRecordMeta.owner_department_id.is_(None))))
    elif filters.get("assignee"):
        from app.models.auth import User
        from app.models.org import Department

        like = f"%{filters['assignee']}%"
        users = [u for (u,) in db.query(User.id).filter(User.tenant_id == tenant_id, or_(User.name.ilike(like), User.email.ilike(like)))]
        positions = [p for (p,) in db.query(Position.id).filter(Position.tenant_id == tenant_id, Position.name.ilike(like))]
        departments = [d for (d,) in db.query(Department.id).filter(Department.tenant_id == tenant_id, Department.name.ilike(like))]
        query = query.filter(or_(EntityRecordMeta.owner_user_id.in_(users or {0}), EntityRecordMeta.owner_position_id.in_(positions or {0}),
                                 EntityRecordMeta.owner_department_id.in_(departments or {0}), CmTicketDetail.group_name.ilike(like),
                                 CmTicketDetail.owner_name.ilike(like)))
    visits = exists().where(and_(WorkOrder.ticket_id == TroubleTicket.id, WorkOrder.status != "cancelled"))
    if filters.get("technician"):
        like = f"%{filters['technician']}%"
        query = query.filter(exists().where(and_(WorkOrder.ticket_id == TroubleTicket.id, TechnicianAssignment.work_order_id == WorkOrder.id,
                                                 Technician.id == TechnicianAssignment.technician_id, Technician.name.ilike(like))))
    elif filters.get("dispatched") is True:
        query = query.filter(visits)
    elif filters.get("dispatched") is False:
        query = query.filter(~visits)
    if filters.get("overdue"):
        query = query.filter(TroubleTicket.status.notin_(CLOSED), exists().where(and_(
            FsRequestDetail.ticket_id == TroubleTicket.id, FsRequestDetail.committed_at.isnot(None), FsRequestDetail.committed_at < now)))
    if filters.get("reopened"):
        query = query.filter(or_(CmTicketDetail.reopened_count > 0, CmTicketDetail.sub_status == "reopened"))
    if filters.get("created_from"):
        query = query.filter(TroubleTicket.created_at >= filters["created_from"])
    if filters.get("created_to"):
        query = query.filter(TroubleTicket.created_at < filters["created_to"])
    if filters.get("node"):
        like = f"%{filters['node']}%"
        query = query.filter(or_(CmTicketDetail.service_item.ilike(like), TroubleTicket.description.ilike(like)))
    if filters.get("text"):
        for word in str(filters["text"]).split()[:6]:  # every word somewhere - description, category, resolution, numbers, customer
            like = f"%{word}%"
            query = query.filter(or_(TroubleTicket.description.ilike(like), TroubleTicket.category.ilike(like), TroubleTicket.product_line.ilike(like),
                                     CmTicketDetail.resolution.ilike(like), CmTicketDetail.ticket_number.ilike(like), CmTicketDetail.ref_number.ilike(like),
                                     CmTicketDetail.service_item.ilike(like), Party.name.ilike(like)))
    rows = query.order_by(TroubleTicket.id.desc()).limit(2000).all()
    facets: dict[str, dict[str, int]] = {"status": {}, "severity": {}, "priority": {}, "origin": {}, "product_line": {}}
    for t, d, _, _, _ in rows:
        for key, value in (("status", t.status), ("severity", t.severity), ("priority", t.priority), ("origin", (d.origin if d else "") or "customer"),
                           ("product_line", t.product_line or "general")):
            facets[key][value] = facets[key].get(value, 0) + 1
    key = {"oldest": lambda r: r[0].id, "updated": lambda r: -(r[0].updated_at or r[0].created_at).timestamp(),
           "priority": lambda r: (r[0].priority or "P9", -r[0].id), "severity": lambda r: (_SEV_RANK.get(r[0].severity, 9), -r[0].id)}.get(sort)
    if key:
        rows = sorted(rows, key=key)
    shown = rows[: max(1, min(limit, 500))]
    return {"query": q, "read_by": read_by, "filters": {k: (v.isoformat() if isinstance(v, dt.datetime) else v) for k, v in filters.items()},
            "chips": chips(filters), "total": len(rows), "capped": len(rows) >= 2000, "facets": facets,
            "results": [_row(db, tenant_id, t, d, p, prof, m, now) for t, d, p, prof, m in shown]}


def _row(db: Session, tenant_id: int, t: TroubleTicket, d: CmTicketDetail | None, p: Party | None, prof: PartyProfile | None,
         m: EntityRecordMeta | None, now: dt.datetime) -> dict[str, Any]:
    owner = ""
    if m is not None:
        if m.owner_user_id:
            from app.models.auth import User

            u = db.get(User, m.owner_user_id)
            owner = (u.name or u.email) if u else ""
        if m.owner_position_id:
            pos = db.get(Position, m.owner_position_id)
            owner = f"{owner} · {pos.name}" if owner and pos else (pos.name if pos else owner)
        if not owner and m.owner_department_id:
            from app.models.org import Department

            dep = db.get(Department, m.owner_department_id)
            owner = dep.name if dep else ""
    wo = (db.query(WorkOrder).filter(WorkOrder.ticket_id == t.id, WorkOrder.status != "cancelled").order_by(WorkOrder.id.desc()).first())
    tech = None
    if wo is not None:
        a = db.query(TechnicianAssignment).filter(TechnicianAssignment.work_order_id == wo.id).first()
        tech = db.get(Technician, a.technician_id) if a else None
    fs = db.query(FsRequestDetail).filter(FsRequestDetail.ticket_id == t.id).first()
    open_ = t.status not in CLOSED
    rca = t.root_cause_analysis
    return {
        "id": t.id, "number": d.ticket_number if d and d.ticket_number else f"TT-{t.id:06d}", "status": t.status, "sub_status": d.sub_status if d else "",
        "severity": t.severity, "priority": t.priority, "category": t.category, "product_line": t.product_line, "sla_class": t.sla_class,
        "description": t.description, "created_at": t.created_at, "updated_at": t.updated_at, "closed_at": d.closed_at if d else None,
        "customer": {"id": p.id, "name": p.name, "segment": (prof.segment if prof and prof.segment else ("B2C" if p.party_type == "individual" else "B2B"))} if p else None,
        "origin": (d.origin if d else "") or "customer", "parent_ticket_id": d.parent_ticket_id if d else None, "outage": d.ref_number if d else "",
        "service_item": d.service_item if d else "", "group": d.group_name if d else "", "owner": owner, "reopened_count": d.reopened_count if d else 0,
        "resolution": d.resolution if d else "",
        "children": db.query(CmTicketDetail.id).filter(CmTicketDetail.parent_ticket_id == t.id).count() if d and d.origin == "network" else 0,
        "visit": {"work_order_id": wo.id, "status": wo.status, "window": wo.scheduled_window, "technician": tech.name if tech else None} if wo else None,
        "committed_at": fs.committed_at if fs else None, "overdue": bool(open_ and fs and fs.committed_at and fs.committed_at < now),
        "root_cause": {"probable_cause": rca.probable_cause, "confidence": rca.confidence, "field_dispatch_required": rca.field_dispatch_required,
                       "escalated_to_human": rca.escalated_to_human} if rca else None,
    }
