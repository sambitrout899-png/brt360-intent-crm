"""Service Management - network alarms, outages, planned maintenance and recurring problems, beside the customer tickets
(models/svcops.py). Customer notifications are crm_core/svcops_notify.py.

  events     ingest_event(): an alarm from monitoring (an NMS, EMS, probe - through the Integration Hub's inbound API
             running INT-176, or by hand). The same alarm again only counts up; a clear closes it; an alarm on
             equipment inside a running maintenance window is suppressed (the noise maintenance makes); otherwise it is
             CORRELATED into the open incident it belongs to - on equipment that incident already took down, on the
             equipment feeding it (then the incident's root moves up to it: topology-aware root cause), or in the same
             place within the correlation window. A critical / major alarm nothing explains raises a new incident by
             itself; a burst of minor ones in one place (a storm) raises a degraded-service incident.
  incidents  declare() / update(): INC-... (unplanned) and CHG-... (planned maintenance). Each new one is triaged
             (the AI - our model first, the external one for what it can't - else the rules: cause, severity, a
             customer-friendly summary, a restoration estimate from how long similar incidents took here), its impact
             analysed, its tickets raised, and the affected customers told - all without anyone touching it.
  impact     analyse_impact(): inventory says what goes down with the root (what it holds, what depends on or
             connects through it) and the services - and customers - using any of it; where inventory doesn't reach,
             the customers whose service address is in the area the incident covers. Each gets a priority (business
             customer, many services, already complaining, hit before recently).
  tickets    raise_tickets(): one network (parent) ticket for the network operations team and one child ticket per affected customer for
             the CSR team - the customer's own open ticket is linked instead of a second one - assigned to the CSR
             position (Settings, else the position whose name says CSR / customer care / contact centre / business care).
  problems   a cause behind repeated incidents on the same equipment (PRB-...) is raised by itself; workaround and
             known error are kept on it.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models.assurance import TroubleTicket
from app.models.comms import CmAccountDetail, CmAddress, CmPremise, CmTicketDetail
from app.models.crm import Party, PartyProfile
from app.models.inventory import InvItem, InvItemType
from app.models.svcops import (
    CLOSED_STATUSES, PLANNED_STATUSES, UNPLANNED_STATUSES, SoEvent, SoImpact, SoNotification, SoOutage, SoOutageUpdate, SoProblem,
    SoSettings,
)
from app.timeutils import utcnow


class OpsError(ValueError):
    pass


DEFAULTS: dict[str, Any] = {
    # alarms -> outages
    "auto_raise": True,  # a critical / major alarm nothing explains raises an incident by itself
    "auto_raise_severities": ["critical", "major"],
    "correlation_minutes": 30,
    "storm_count": 3,  # this many minor alarms in one place within the window = a degraded-service incident
    # when the network comes back (every alarm of the outage cleared): close the INC, its tickets and tell the customers -
    # "immediately", "after_quiet" (once no alarm came back for auto_resolve_minutes) or "off" (a person resolves it)
    "auto_close": "after_quiet",
    "auto_resolve_minutes": 15,
    "close_customer_tickets": True,  # the customers' own tickets linked to the outage close with it (else they wait for verification)
    "cancel_field_visits": True,  # technician visits booked for those tickets and not started are cancelled - not needed any more
    # tickets
    "auto_tickets": True,
    "ticket_cap": 300,  # child tickets per incident; beyond that the top-priority customers get one, everyone is still told
    "csr_position_id": None,
    "csr_department_id": None,
    "noc_position_id": None,
    "close_child_tickets": True,  # resolving the incident resolves the customers' tickets it raised
    "recurring_count": 2,  # this many incidents on the same equipment ...
    "recurring_days": 30,  # ... within this many days raise a problem
    "use_ai": True,
    # the network: BRT 360's own Inventory and / or an external inventory (network_status_changed, external_impact)
    "watch_inventory": True,  # equipment going down / degraded / back up in BRT 360 Inventory raises / clears alarms by itself
    "inventory_source": "auto",  # auto | brt | external | none - who says what an outage takes down (auto: BRT 360 when it holds the equipment)
    "external_inventory": {
        "mode": "simulated",  # simulated (BRT 360's simulated OSS - logged in the Integration Hub) | hub (a real system's Hub operation)
        "operation": "",  # the Integration Hub operation that answers "which services run on these nodes" ({"nodes": [...]} in)
        "items_path": "services",  # where the list is in its answer
        "service_id_path": "id", "service_name_path": "name",
        "customer_path": "customer.id",  # where a service's customer is - matched to a BRT ID, party id, account, email, phone or name
    },
    # notifications (svcops_notify)
    "auto_notify": True,
    "notify_stages": {"advance": True, "reminder": True, "started": True, "update": True, "resolved": True, "cancelled": True, "extended": True},
    "advance_hours": 48,  # planned work: customers hear this long before ...
    "reminder_hours": 2,  # ... and again shortly before it starts
    "channels": {"email": True, "sms": True, "whatsapp": True},
    "quiet_start": "21:00",
    "quiet_end": "08:00",
    "utc_offset": "+05:30",
    "urgent_ignores_quiet": True,  # a business customer's unplanned outage is sent even in quiet hours
    "max_messages": 5,  # per customer per incident (the all-clear always goes)
    "update_gap_minutes": 30,  # an update this soon after the last message waits, unless the ETA moved a lot
    "credit_after_hours": 4,  # down longer than this = a service credit is due (said in the all-clear)
    "support_phone": "",
    "templates": {},  # {stage: {channel: text}} - the tenant's own words; placeholders {name} {services} {area} {eta} ...
}
_SEV_RANK = {"critical": 4, "major": 3, "minor": 2, "warning": 1, "info": 0, "clear": -1}
_TICKET_SEV = {"sev1": "critical", "sev2": "high", "sev3": "medium", "sev4": "low"}
_CAUSES = [
    ("fibre_cut", "Fibre cut", r"fib(?:re|er)\s*(?:cut|break|damage)|\bcut\b|\blos\b|loss\s+of\s+signal|cable\s+(?:cut|damage)"),
    ("power", "Power failure", r"\bpower\b|mains|battery|generator|\bups\b|electric"),
    ("equipment", "Equipment failure", r"node[\s_-]*down|unreachable|hardware|card|board|\bfan\b|overheat|equipment|reboot|crash"),
    ("congestion", "Congestion", r"latency|congest|packet\s+loss|utili[sz]ation|capacity|slow|jitter"),
    ("software", "Software or configuration fault", r"software|config|upgrade|firmware|bug|patch"),
    ("weather", "Weather damage", r"storm|flood|rain|lightning|cyclone"),
]
_DEFAULT_HOURS = {"fibre_cut": 4.0, "power": 2.0, "equipment": 3.0, "congestion": 1.0, "software": 1.5, "weather": 6.0, "maintenance": 2.0, "": 2.0}
_MOBILE_TYPES = {"radio_site", "gnodeb", "enodeb", "cell", "bts", "sim", "msc", "mme", "upf", "amf"}
_CSR_NAMES = re.compile(r"\bcsr\b|customer\s+(?:care|service|support|experience)|contact\s+cent(?:er|re)|call\s+cent(?:er|re)|business\s+care|"
                        r"service\s+desk|help\s*desk|customer\s+relations", re.I)
_NOC_NAMES = re.compile(r"\bnoc\b|network\s+operations|network\s+ops|assurance|field\s+ops", re.I)


# ================================================================== helpers


def _j(text: str | None, default: Any) -> Any:
    try:
        return json.loads(text) if text else default
    except ValueError:
        return default


def _dumps(value: Any) -> str:
    return json.dumps(value, default=str)


def _yes(value: Any) -> bool:
    return value is True or str(value or "").strip().lower() in ("true", "1", "yes", "on", "y")


def parse_when(value: Any) -> dt.datetime | None:
    """A time from a form, an API (ISO, with or without zone) or the command bar ("in 2 hours", "tomorrow 02:00").
    A time without a zone is the tenant's local time - it is turned into UTC with the tenant's offset by the caller."""
    if value in (None, ""):
        return None
    if isinstance(value, dt.datetime):
        return value.astimezone(dt.timezone.utc).replace(tzinfo=None) if value.tzinfo else value
    text = str(value).strip()
    try:
        parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed.astimezone(dt.timezone.utc).replace(tzinfo=None) if parsed.tzinfo else parsed
    except ValueError:
        pass
    raise OpsError(f"'{text}' is not a date and time (use 2026-11-24T02:00)")


def offset_of(s: dict[str, Any]) -> dt.timedelta:
    m = re.fullmatch(r"([+-])(\d{1,2}):?(\d{2})", str(s.get("utc_offset") or "+00:00").strip())
    if not m:
        return dt.timedelta()
    delta = dt.timedelta(hours=int(m.group(2)), minutes=int(m.group(3)))
    return -delta if m.group(1) == "-" else delta


_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _relative(text: str, s: dict[str, Any]) -> dt.datetime | None:
    """Local time from words: '17:30', '5pm', 'today 17:30', 'tomorrow 02:00', 'tonight 1am', 'sunday 2am',
    '2026-11-30 02:00', 'in 2 hours'. A bare time already past today is tomorrow's."""
    t = text.strip().lower()
    now_local = utcnow() + offset_of(s)
    if m := re.fullmatch(r"in\s+(\d+(?:\.\d+)?)\s*(h|hours?|hrs?|m|mins?|minutes?)", t):
        n = float(m.group(1))
        return now_local + (dt.timedelta(hours=n) if m.group(2).startswith("h") else dt.timedelta(minutes=n))
    m = re.fullmatch(r"(?:(today|tomorrow|tonight|(?:on\s+)?(mon|tue|wed|thu|fri|sat|sun)\w*|(\d{4}-\d{2}-\d{2}))[ t]+(?:at\s+)?)?"
                     r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", t)
    if not m:
        return None
    hour, minute = int(m.group(4)), int(m.group(5) or 0)
    if m.group(6) == "pm" and hour < 12:
        hour += 12
    if m.group(6) == "am" and hour == 12:
        hour = 0
    if m.group(1) == "tonight" and m.group(6) is None and hour < 12 and hour >= 6:
        hour += 12  # "tonight 9" = 21:00
    if hour > 23 or minute > 59:
        return None
    day = now_local.date()
    word = m.group(1) or ""
    if m.group(3):
        day = dt.date.fromisoformat(m.group(3))
    elif word == "tomorrow":
        day = day + dt.timedelta(days=1)
    elif word == "tonight" and hour < 6:
        day = day + dt.timedelta(days=1)  # "tonight 2am" = the small hours after today
    elif m.group(2):
        ahead = (_WEEKDAYS.index(m.group(2)) - day.weekday()) % 7 or 7
        day = day + dt.timedelta(days=ahead)
    when = dt.datetime.combine(day, dt.time(hour, minute))
    if not word and not m.group(3) and when <= now_local:
        when += dt.timedelta(days=1)
    return when


def local_to_utc(s: dict[str, Any], value: Any) -> dt.datetime | None:
    """A time typed without a zone is local; one with a zone is taken as it is."""
    if value in (None, ""):
        return None
    if isinstance(value, str) and re.search(r"(?:Z|[+-]\d{2}:?\d{2})$", value.strip()):
        return parse_when(value)
    if isinstance(value, str):
        try:
            parsed = parse_when(value)
        except OpsError:
            parsed = _relative(value, s)
            if parsed is None:
                raise
    else:
        parsed = parse_when(value)
    return parsed - offset_of(s) if parsed else None


def fmt_local(s: dict[str, Any], when: dt.datetime | None) -> str:
    if when is None:
        return ""
    local = when + offset_of(s)
    return local.strftime("%a %d %b, %H:%M")


def _ids(value: Any) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [p.strip() for p in re.split(r"[,;\n]+", str(value)) if p.strip()]


# ================================================================== settings


def settings(db: Session, tenant_id: int) -> dict[str, Any]:
    row = db.query(SoSettings).filter(SoSettings.tenant_id == tenant_id).first()
    data = _j(row.data_json, {}) if row else {}
    out = {**DEFAULTS, **{k: v for k, v in data.items() if k in DEFAULTS}}
    out["notify_stages"] = {**DEFAULTS["notify_stages"], **(data.get("notify_stages") or {})}
    out["channels"] = {**DEFAULTS["channels"], **(data.get("channels") or {})}
    out["external_inventory"] = {**DEFAULTS["external_inventory"], **(data.get("external_inventory") or {})}
    return out


def save_settings(db: Session, tenant_id: int, data: dict[str, Any]) -> dict[str, Any]:
    from app.models.lifecycle import Position

    unknown = [k for k in data if k not in DEFAULTS]
    if unknown:
        raise OpsError(f"Unknown setting(s): {', '.join(unknown)}")
    current = settings(db, tenant_id)
    for key in ("csr_position_id", "noc_position_id"):
        if data.get(key) not in (None, ""):
            p = db.get(Position, int(data[key]))
            if p is None or p.tenant_id != tenant_id:
                raise OpsError("That position isn't in this organization")
    for key in ("quiet_start", "quiet_end"):
        if key in data and data[key] not in ("", None) and not re.fullmatch(r"\d{1,2}:\d{2}", str(data[key])):
            raise OpsError("Quiet hours are HH:MM")
    if "utc_offset" in data and not re.fullmatch(r"[+-]\d{1,2}:?\d{2}", str(data["utc_offset"])):
        raise OpsError("The UTC offset is like +05:30")
    if "auto_close" in data and data["auto_close"] not in ("immediately", "after_quiet", "off"):
        raise OpsError("When the network is back the outage closes immediately, after_quiet or off")
    if "inventory_source" in data and data["inventory_source"] not in ("auto", "brt", "external", "none"):
        raise OpsError("Where outages are looked up: auto, brt, external or none")
    if (data.get("external_inventory") or {}).get("mode") not in (None, "simulated", "hub"):
        raise OpsError("The external inventory is reached simulated or through an Integration Hub operation (hub)")
    merged = {**current, **data}
    for key in ("notify_stages", "channels", "external_inventory"):
        merged[key] = {**current[key], **(data.get(key) or {})}
    row = db.query(SoSettings).filter(SoSettings.tenant_id == tenant_id).first()
    if row is None:
        row = SoSettings(tenant_id=tenant_id)
        db.add(row)
    row.data_json = _dumps(merged)
    db.flush()
    return settings(db, tenant_id)


# ================================================================== records


def _number(db: Session, tenant_id: int, model, prefix: str) -> str:
    count = db.query(func.count(model.id)).filter(model.tenant_id == tenant_id, model.number.like(f"{prefix}-%")).scalar() or 0
    return f"{prefix}-{count + 1:06d}"


def outage_of(db: Session, tenant_id: int, ref: Any) -> SoOutage:
    text = str(ref or "").strip()
    if not text:
        raise OpsError("Which incident? (its number, like INC-000012)")
    q = db.query(SoOutage).filter(SoOutage.tenant_id == tenant_id)
    row = q.filter(SoOutage.number.ilike(text)).first()
    if row is None and text.isdigit():
        row = q.filter(SoOutage.id == int(text)).first() or q.filter(SoOutage.number.like(f"%-{int(text):06d}")).first()
    if row is None:
        raise OpsError(f"No incident or maintenance '{text}'")
    return row


def note(db: Session, outage: SoOutage, kind: str, text: str, status: str = "", public: bool = False, by: str = "") -> SoOutageUpdate:
    row = SoOutageUpdate(tenant_id=outage.tenant_id, outage_id=outage.id, kind=kind, text=text[:4000], status=status or outage.status,
                         public=public, by=by[:200], at=utcnow())
    db.add(row)
    return row


def _items(db: Session, tenant_id: int, refs: list[str]) -> tuple[list[InvItem], list[str]]:
    from app.crm_core import inventory_service as inv

    found, unknown = [], []
    for ref in refs:
        try:
            found.append(inv.resolve_item(db, tenant_id, ref))
        except ValueError:
            unknown.append(ref)
    return found, unknown


def _type_code(db: Session, item: InvItem | None) -> str:
    if item is None:
        return ""
    t = db.get(InvItemType, item.type_id)
    return t.code if t else ""


def _service_kind(db: Session, items: list[InvItem], hint: str = "") -> str:
    hint = (hint or "").lower()
    if re.search(r"mobile|cell|4g|5g|lte|radio|sms|voice\s+calls", hint):
        return "mobile"
    if any(_type_code(db, i) in _MOBILE_TYPES for i in items):
        return "mobile"
    if re.search(r"tv|iptv", hint):
        return "tv"
    if re.search(r"voice|voip|landline", hint):
        return "voice"
    return "broadband" if items or re.search(r"broadband|fib|internet|ftth|wifi|wi-fi", hint) else ""


def _label(item: InvItem | None) -> str:
    if item is None:
        return ""
    return f"{item.name} ({item.identifier})" if item.name and item.name != item.identifier else item.identifier


# ================================================================== AI / rules triage


def cause_of(text: str) -> tuple[str, str]:
    for code, label, words in _CAUSES:
        if re.search(words, text or "", re.I):
            return code, label
    return "", ""


def predict_eta(db: Session, tenant_id: int, cause_code: str, start: dt.datetime) -> tuple[dt.datetime, str]:
    """When service is likely back: the median of how long similar incidents here took (3 or more of them), else the
    usual time for that cause."""
    rows = (db.query(SoOutage.detected_at, SoOutage.resolved_at).filter(SoOutage.tenant_id == tenant_id, SoOutage.kind == "unplanned",
                                                                       SoOutage.status == "resolved", SoOutage.cause_code == cause_code,
                                                                       SoOutage.detected_at.isnot(None), SoOutage.resolved_at.isnot(None))
            .order_by(SoOutage.id.desc()).limit(50).all())
    minutes = sorted((r - d).total_seconds() / 60 for d, r in rows if r > d)
    if len(minutes) >= 3:
        mid = minutes[len(minutes) // 2]
        return start + dt.timedelta(minutes=max(15.0, mid)), f"history ({len(minutes)} similar incidents)"
    return start + dt.timedelta(hours=_DEFAULT_HOURS.get(cause_code, 2.0)), "usual time for the cause"


def _severity_from(customers: int, business: int, root: InvItem | None) -> str:
    if customers >= 500 or (root is not None and root.kind == "location" and customers >= 50):
        return "sev1"
    if customers >= 50 or business >= 1:
        return "sev2"
    if customers >= 1:
        return "sev3"
    return "sev4"


def triage(db: Session, tenant_id: int, outage: SoOutage, events: list[SoEvent] | None = None, keep: set[str] | None = None) -> dict[str, Any]:
    """Title, cause, severity, a summary for customers and a restoration estimate - the AI's reading when a model
    is set up (checked; our model first, the external one when it can't), the rules' otherwise. Fields the person
    gave (keep) are never replaced."""
    from app.crm_core import llm

    keep = keep or set()
    s = settings(db, tenant_id)
    events = events or []
    root = db.get(InvItem, outage.root_item_id) if outage.root_item_id else None
    facts_text = " ".join([outage.title, outage.description, outage.cause, *[f"{e.event_type} {e.message}" for e in events]])
    impact = _j(outage.impact_json, {})
    kind = outage.service_types or _service_kind(db, [root] if root else [], facts_text)
    where = _label(root) or outage.region or "your area"
    planned = outage.kind == "planned"
    code, label = ("maintenance", "Planned maintenance") if planned else cause_of(facts_text)
    business = int(impact.get("business", 0))
    rules = {
        "title": (f"Planned {kind or 'network'} maintenance - {where}" if planned else f"{(kind or 'Network').capitalize()} outage - {where}"),
        "cause": outage.cause or label or ("Under investigation" if not planned else "Planned maintenance"),
        "cause_code": code,
        "severity": "sev3" if planned else _severity_from(outage.customers, business, root),
        "customer_summary": (f"We're carrying out planned work on our {kind or 'network'} in {where}. Your service may be unavailable during the work."
                             if planned else
                             f"Some customers in {where} have no {kind or 'service'} right now. Our engineers are working on it."),
    }
    out, source = dict(rules), "rules"
    if s.get("use_ai"):
        facts = {"kind": outage.kind, "title_given": outage.title, "description": outage.description[:1500], "where": where,
                 "root_equipment_type": _type_code(db, root), "service": kind, "customers_affected": outage.customers, "business_customers": business,
                 "alarms": [{"type": e.event_type, "severity": e.severity, "node": e.node, "message": e.message[:200]} for e in events[:15]],
                 "window": [str(outage.starts_at or ""), str(outage.ends_at or "")] if planned else None}
        system = ("You are the duty manager of a telecom operator's network operations centre. Read the incident and answer as JSON: "
                  '{"title": "<= 90 chars, what is down and where", "cause": "<= 120 chars, the most likely cause in plain words", '
                  '"cause_code": "one of fibre_cut, power, equipment, congestion, software, weather, maintenance, unknown", '
                  '"severity": "sev1 (many customers or a whole area / business-critical) .. sev4 (minor)", '
                  '"customer_summary": "<= 280 chars for customers: what they may notice, that we are on it - calm, no jargon, no blame, no ETA", '
                  '"eta_hours": "number - how long restoration usually takes for this cause, or null", "notes": "<= 300 chars for the engineers"}')

        def usable(a: dict[str, Any]) -> bool:
            return isinstance(a.get("title"), str) and isinstance(a.get("customer_summary"), str) and 5 < len(a["customer_summary"]) <= 600

        try:
            with llm.budget(25):
                answer, target = llm.chat_json_smart(db, tenant_id, system, _dumps(facts), check=usable, max_tokens=500)
            for key in ("title", "cause", "customer_summary"):
                if isinstance(answer.get(key), str) and answer[key].strip():
                    out[key] = answer[key].strip()[:300 if key != "customer_summary" else 600]
            if answer.get("severity") in ("sev1", "sev2", "sev3", "sev4") and not planned:
                # never below what the numbers say
                out["severity"] = min(answer["severity"], rules["severity"])
            if answer.get("cause_code") in _DEFAULT_HOURS and not planned:
                out["cause_code"] = answer["cause_code"]
            if isinstance(answer.get("eta_hours"), (int, float)) and 0 < float(answer["eta_hours"]) < 96:
                out["eta_hours"] = float(answer["eta_hours"])
            out["notes"] = str(answer.get("notes") or "")[:600]
            source = target.label
        except llm.LlmUnavailable:
            pass
        except Exception:  # noqa: BLE001 - the rules' reading stands
            pass
    for key in ("title", "cause", "severity", "customer_summary"):
        if key not in keep:
            setattr(outage, key, out[key])
    if "cause" not in keep or not outage.cause_code:
        outage.cause_code = out["cause_code"]
    if not planned and "eta" not in keep:
        start = outage.detected_at or utcnow()
        eta, how = predict_eta(db, tenant_id, outage.cause_code, start)
        if how == "usual time for the cause" and out.get("eta_hours"):
            eta, how = start + dt.timedelta(hours=out["eta_hours"]), "AI estimate"
        outage.eta, outage.eta_source = eta, how
    outage.ai_notes = f"Read by {source}." + (f" {out['notes']}" if out.get("notes") else "")
    return {"source": source, **{k: getattr(outage, k) for k in ("title", "cause", "cause_code", "severity", "customer_summary")}}


# ================================================================== impact


def _coverage_words(db: Session, outage: SoOutage, root: InvItem | None) -> list[str]:
    words: list[str] = []
    item = root
    for _ in range(4):  # the root and the locations above it until one says what it covers
        if item is None:
            break
        attrs = _j(item.attributes_json, {})
        if attrs.get("coverage"):
            words += [w.strip() for w in str(attrs["coverage"]).split(",") if len(w.strip()) >= 3]
            break
        item = db.get(InvItem, item.parent_id) if item.parent_id else None
    words += [w.strip() for w in re.split(r"[,;]+", outage.region or "") if len(w.strip()) >= 3]
    return list(dict.fromkeys(w.lower() for w in words))[:15]


def _parties_in_area(db: Session, tenant_id: int, words: list[str]) -> set[int]:
    if not words:
        return set()
    found: set[int] = set()
    for w in words:
        like = f"%{w}%"
        found |= {p for (p,) in db.query(CmAddress.party_id).filter(CmAddress.tenant_id == tenant_id, CmAddress.party_id.isnot(None),
                                                                    (CmAddress.raw.ilike(like)) | (CmAddress.city.ilike(like))
                                                                    | (CmAddress.region.ilike(like)) | (CmAddress.postal_code.ilike(like))
                                                                    | (CmAddress.street.ilike(like)))}
        found |= {p for (p,) in db.query(CmPremise.party_id).filter(CmPremise.tenant_id == tenant_id, CmPremise.party_id.isnot(None),
                                                                    (CmPremise.address.ilike(like)) | (CmPremise.city.ilike(like))
                                                                    | (CmPremise.region.ilike(like)) | (CmPremise.postal_code.ilike(like)))}
        found |= {p for (p,) in db.query(CmAccountDetail.party_id).filter(CmAccountDetail.tenant_id == tenant_id,
                                                                          (CmAccountDetail.region.ilike(like)) | (CmAccountDetail.site.ilike(like)))}
    return found


def _customers_with_service(db: Session, tenant_id: int, parties: set[int], kind: str) -> set[int]:
    """Of these parties, the ones with a live service of that kind (mobile: a line; else an active service account)."""
    from app.models.accounts import ServiceAccount
    from app.models.mobile import MbLine

    if not parties:
        return set()
    lines = {p for (p,) in db.query(MbLine.party_id).filter(MbLine.tenant_id == tenant_id, MbLine.party_id.in_(parties), MbLine.status == "active")}
    if kind == "mobile":
        return lines
    accounts = {p for (p,) in db.query(ServiceAccount.party_id).filter(ServiceAccount.tenant_id == tenant_id, ServiceAccount.party_id.in_(parties),
                                                                     ServiceAccount.status == "active")}
    any_service = db.query(ServiceAccount.id).filter(ServiceAccount.tenant_id == tenant_id).first() is not None
    # an organization that keeps no service accounts here: everyone at the address is taken as served
    return accounts if any_service else parties


def analyse_impact(db: Session, tenant_id: int, outage: SoOutage) -> dict[str, Any]:
    """Who is affected, and how much it matters to each - SoImpact rows (kept; one no longer affected is marked inactive)."""
    from app.crm_core import inventory_service as inv

    item_ids = [int(i) for i in _j(outage.item_ids_json, [])]
    roots = [db.get(InvItem, i) for i in item_ids]
    roots = [r for r in roots if r is not None and r.tenant_id == tenant_id]
    root = db.get(InvItem, outage.root_item_id) if outage.root_item_id else (roots[0] if roots else None)
    affected: set[int] = set()
    services: dict[int, list[dict[str, Any]]] = {}
    protected: list[str] = []
    for r in roots or ([root] if root else []):
        result = inv.impact(db, tenant_id, r)
        affected |= {a["id"] for a in result["affected"]}
        affected.add(r.id)
        protected += result.get("protected", [])
        for s in result["services"]:
            row = db.get(InvItem, s["id"])
            if row is not None and row.party_id:
                services.setdefault(row.party_id, []).append({"id": row.id, "identifier": row.identifier, "label": row.name or row.identifier,
                                                              "type": s.get("type_code", "")})
    how = {p: "network" for p in services}
    # equipment BRT 360 doesn't hold (an external inventory / NMS names it): that inventory says what runs on it; failing
    # that, the customers' own service records that name it
    source = network_source(db, tenant_id)
    nodes = _external_nodes(outage) if (source == "external" or not roots) else []
    external_note = ""
    if nodes:
        found, external_note = external_impact(db, tenant_id, nodes) if source == "external" else (
            {}, "no external inventory is set up - the customers' service records were searched")
        if source == "none" and (settings(db, tenant_id).get("external_inventory") or {}).get("mode") == "hub":
            external_note = "no Integration Hub operation is set for the external inventory - the customers' service records were searched"
        for party_id, svc in found.items():
            if party_id not in services:
                services[party_id], how[party_id] = svc, "external"
        for party_id, svc in _assets_naming(db, tenant_id, nodes).items():
            if party_id not in services:
                services[party_id], how[party_id] = svc, "service record"
    kind = (outage.service_types or "").split(",")[0].strip() or _service_kind(db, roots, outage.title + " " + outage.description)
    # where inventory doesn't link services to customers: the customers whose service address is in the covered area
    words = _coverage_words(db, outage, root)
    area = _customers_with_service(db, tenant_id, _parties_in_area(db, tenant_id, words), kind) - set(services)
    for p in area:
        services[p] = []
        how[p] = "area"
    existing = {i.party_id: i for i in db.query(SoImpact).filter(SoImpact.outage_id == outage.id)}
    since = utcnow() - dt.timedelta(days=30)
    business = 0
    for party_id, svc in services.items():
        party = db.get(Party, party_id)
        if party is None or party.tenant_id != tenant_id:
            continue
        profile = db.query(PartyProfile).filter(PartyProfile.party_id == party_id).first()
        segment = (profile.segment if profile and profile.segment else ("B2B" if party.party_type == "organization" else "B2C"))
        score, reasons = 40, []
        if segment.upper().startswith("B2B"):
            score += 30
            reasons.append("business customer")
            business += 1
        if len(svc) > 1:
            score += min(15, 5 * len(svc))
            reasons.append(f"{len(svc)} services down")
        complaining = db.query(TroubleTicket.id).filter(TroubleTicket.tenant_id == tenant_id, TroubleTicket.party_id == party_id,
                                                        TroubleTicket.status.notin_(("resolved", "closed"))).count()
        if complaining:
            score += 10
            reasons.append("has an open ticket")
        repeat = (db.query(SoImpact.id).join(SoOutage, SoOutage.id == SoImpact.outage_id)
                  .filter(SoImpact.tenant_id == tenant_id, SoImpact.party_id == party_id, SoImpact.outage_id != outage.id,
                          SoOutage.kind == "unplanned", SoOutage.created_at >= since).count())
        if repeat:
            score += 15
            reasons.append(f"hit by {repeat} other outage(s) this month")
        row = existing.pop(party_id, None)
        if row is None:
            row = SoImpact(tenant_id=tenant_id, outage_id=outage.id, party_id=party_id)
            db.add(row)
        row.name, row.segment, row.services_json, row.how, row.active = party.name, segment, _dumps(svc), how[party_id], True
        row.service_types = kind
        row.priority, row.priority_reasons = min(100, score), ", ".join(reasons)
    for gone in existing.values():
        gone.active = False
    db.flush()
    customers = db.query(SoImpact).filter(SoImpact.outage_id == outage.id, SoImpact.active.is_(True)).count()
    service_count = sum(len(v) for v in services.values())
    outage.customers, outage.services = customers, service_count
    if not outage.service_types and kind:
        outage.service_types = kind
    summary = {"customers": customers, "business": business, "services": service_count, "affected_items": len(affected),
               "by_network": sum(1 for v in how.values() if v == "network"), "by_area": sum(1 for v in how.values() if v == "area"),
               "by_external": sum(1 for v in how.values() if v == "external"), "by_service_record": sum(1 for v in how.values() if v == "service record"),
               "source": source, "external_nodes": nodes, "external_note": external_note,
               "area_words": words, "protected": sorted(set(protected)), "item_ids": sorted(affected)[:3000], "at": str(utcnow())}
    outage.impact_json = _dumps(summary)
    return summary


# ================================================================== the network: BRT 360 Inventory or an external one


def network_source(db: Session, tenant_id: int) -> str:
    """Who says what an outage takes down: "brt" (BRT 360 Inventory), "external" (an outside inventory / OSS) or "none"."""
    from app.crm_core import inventory_service as inv

    s = settings(db, tenant_id)
    chosen = s.get("inventory_source") or "auto"
    if chosen != "auto":
        return chosen
    if inv.in_use(db, tenant_id):
        return "brt"
    ext = s.get("external_inventory") or {}
    return "external" if (ext.get("mode") == "simulated" or ext.get("operation")) else "none"


def _external_nodes(outage: SoOutage) -> list[str]:
    """The equipment an outage names that BRT 360 Inventory doesn't hold - as monitoring or a person named it."""
    data = _j(outage.impact_json, {})
    nodes = data.get("external_nodes") or data.get("nodes")
    if nodes:
        return [str(n) for n in nodes][:50]
    return [w.strip() for w in re.split(r"[,;]+", outage.region or "") if w.strip()][:20]


def _party_of_ref(db: Session, tenant_id: int, ref: Any) -> int | None:
    """A customer as another system names them: our party id, BRT ID, email, phone or name."""
    text = str(ref or "").strip()
    if not text:
        return None
    q = db.query(Party).filter(Party.tenant_id == tenant_id)
    if text.isdigit() and (p := q.filter(Party.id == int(text)).first()):
        return p.id
    if p := q.filter(Party.brt_id == text).first():
        return p.id
    if "@" in text and (p := q.filter(Party.email.ilike(text)).first()):
        return p.id
    digits = re.sub(r"\D", "", text)
    if len(digits) >= 8 and (p := q.filter(Party.phone.ilike(f"%{digits[-10:]}%")).first()):
        return p.id
    p = q.filter(Party.name.ilike(text)).first()
    return p.id if p else None


def _asset_party(db: Session, tenant_id: int, ref: str) -> tuple[int | None, Any]:
    """The customer of a service as another system names it - our asset's id there (inventory_system_ref) or identifier."""
    from app.models.accounts import ServiceAccount
    from app.models.fulfillment import Asset

    if not ref:
        return None, None
    a = db.query(Asset).filter(Asset.tenant_id == tenant_id, (Asset.inventory_system_ref == ref) | (Asset.identifier == ref)).first()
    if a is None:
        return None, None
    sa = db.get(ServiceAccount, a.service_account_id)
    return (sa.party_id if sa else None), a


def _dig(obj: Any, path: str) -> Any:
    if not path:
        return obj
    for part in re.findall(r"[^.\[\]]+", str(path)):
        if isinstance(obj, list) and part.isdigit():
            obj = obj[int(part)] if len(obj) > int(part) else None
        elif isinstance(obj, dict):
            obj = obj.get(part)
        else:
            return None
        if obj is None:
            return None
    return obj


def _simulated_inventory(db: Session, tenant_id: int, nodes: list[str]) -> dict[str, Any]:
    """BRT 360's simulated OSS inventory: the services whose technical details name the nodes, answered like a TMF639
    resource inventory would - each exchange logged in the Integration Hub under "Resource Inventory (OSS)"."""
    from app.capabilities import service

    def respond(_request: dict[str, Any]) -> dict[str, Any]:
        out = []
        for party_id, svc in _assets_naming(db, tenant_id, nodes).items():
            party = db.get(Party, party_id)
            for s_ in svc:
                out.append({"id": s_["identifier"], "name": s_["label"], "customer": {"id": party.brt_id if party is not None else party_id,
                                                                                       "name": party.name if party else ""}})
        return {"resourceIds": nodes, "services": out}

    return service("stub.exchange")("stub_inventory", "POST", "/resourceInventoryManagement/v4/impactedService", {"resources": nodes}, respond,
                                    db=db, tenant_id=tenant_id, source="service-management:impact")


def external_impact(db: Session, tenant_id: int, nodes: list[str]) -> tuple[dict[int, list[dict[str, Any]]], str]:
    """{party_id: [services]} the external inventory says run on these nodes, and a note on how it went."""
    from app.capabilities import service

    ext = settings(db, tenant_id).get("external_inventory") or {}
    try:
        if ext.get("mode") == "hub":
            if not ext.get("operation"):
                return {}, "no Integration Hub operation is set for the external inventory"
            answer = service("hub.call")(db, tenant_id, ext["operation"], {"nodes": nodes, "node": nodes[0] if nodes else ""},
                                         source="service-management:impact", force_sync=True)
            reply = answer.get("reply") if isinstance(answer, dict) else None
            if isinstance(answer, dict) and answer.get("simulated"):
                return {}, "a rehearsal - the external inventory wasn't asked"
        else:
            reply = _simulated_inventory(db, tenant_id, nodes)
    except Exception as exc:  # noqa: BLE001 - the Hub logged the failed call; impact goes on with what else is known
        return {}, f"the external inventory didn't answer: {getattr(exc, 'message', '') or exc}"[:300]
    rows = _dig(reply, ext.get("items_path") or "")
    if not isinstance(rows, list):
        return {}, "the external inventory's answer had no list of services there"
    out: dict[int, list[dict[str, Any]]] = {}
    unmatched = 0
    for r in rows:
        sid = str(_dig(r, ext.get("service_id_path") or "id") or "")
        label = str(_dig(r, ext.get("service_name_path") or "name") or sid)
        party_id, asset = _asset_party(db, tenant_id, sid)
        if party_id is None:
            party_id = _party_of_ref(db, tenant_id, _dig(r, ext.get("customer_path") or "customer.id"))
        if party_id is None:
            unmatched += 1
            continue
        out.setdefault(party_id, []).append({"id": asset.id if asset is not None else None, "identifier": sid, "label": label, "type": "external"})
    note = f"{len(rows)} service(s) from the external inventory" + (f", {unmatched} not matched to a customer here" if unmatched else "")
    return out, note


def _assets_naming(db: Session, tenant_id: int, nodes: list[str]) -> dict[int, list[dict[str, Any]]]:
    """Customers whose own service records (installed assets) name the equipment - in their technical details, their id in
    the inventory, or their identifier. What is left when no inventory can be asked."""
    from app.crm_core import fs_service
    from app.models.accounts import ServiceAccount
    from app.models.fulfillment import Asset, AssetStatus

    out: dict[int, list[dict[str, Any]]] = {}
    words = [n for n in nodes if len(n) >= 3]
    if not words:
        return out
    q = db.query(Asset).filter(Asset.tenant_id == tenant_id, Asset.status != AssetStatus.decommissioned)
    for asset in q.filter(or_(*[or_(Asset.attributes.ilike(f"%{w}%"), Asset.instance_json.ilike(f"%{w}%"),
                                    Asset.inventory_system_ref == w, Asset.identifier.ilike(f"%{w}%")) for w in words])).limit(2000):
        sa = db.get(ServiceAccount, asset.service_account_id)
        if sa is None or not sa.party_id:
            continue
        out.setdefault(sa.party_id, []).append({"id": asset.id, "identifier": asset.identifier, "label": fs_service.asset_label(db, asset) or asset.identifier,
                                                "type": asset.asset_type})
    return out


def test_lookup(db: Session, tenant_id: int, node: str) -> dict[str, Any]:
    """What an outage on this node would take down, as Service Management would find it - nothing is kept."""
    from app.crm_core import inventory_service as inv

    source = network_source(db, tenant_id)
    out: dict[str, Any] = {"node": node, "source": source}
    try:
        item = inv.resolve_item(db, tenant_id, node)
    except ValueError:
        item = None
    if item is not None and source in ("brt", "auto"):
        result = inv.impact(db, tenant_id, item)
        out.update(found_in="BRT 360 Inventory", customers=[c["name"] for c in result["customers"]], services=len(result["services"]))
        return out
    found, note = external_impact(db, tenant_id, [node]) if source in ("external", "auto") else ({}, "")
    records = _assets_naming(db, tenant_id, [node])
    parties = {**records, **found}
    out.update(found_in="external inventory" if found else ("service records" if records else "nowhere"), note=note,
               customers=[db.get(Party, p).name for p in parties if db.get(Party, p)], services=sum(len(v) for v in parties.values()))
    return out


_SEVERITY_OF = {"down": "critical", "degraded": "major"}


def network_status_changed(db: Session, tenant_id: int, item: InvItem, before: str, after: str, source: str = "") -> dict[str, Any] | None:
    """BRT 360 Inventory saw equipment change: down / degraded raises an alarm (correlated or raising an outage as any
    alarm does), back up clears it. Off with settings watch_inventory."""
    if not settings(db, tenant_id).get("watch_inventory"):
        return None
    if after in ("down", "degraded") and before != after:
        t = _type_code(db, item)
        event_type = "degraded" if after == "degraded" else ("link_down" if t in ("port", "splitter_port", "fibre", "microwave_link", "link") else "node_down")
        severity = _SEVERITY_OF[after]
        if after == "degraded":
            # degraded equipment nobody's service runs through is only watched (a storm of them still raises)
            from app.crm_core import inventory_service as inv

            if not inv.impact(db, tenant_id, item)["customers"]:
                severity = "minor"
        return ingest_event(db, tenant_id, {"node": item.identifier, "severity": severity, "event_type": event_type, "source": f"inventory:{source or 'manual'}",
                                            "message": f"{_label(item)} reported {after} by {source or 'BRT 360 Inventory'}"}, by="Network monitoring")
    if after == "up" and before in ("down", "degraded"):
        return ingest_event(db, tenant_id, {"node": item.identifier, "severity": "clear", "event_type": "node_down", "source": f"inventory:{source or 'manual'}"},
                            by="Network monitoring")
    return None


def ingest_batch(db: Session, tenant_id: int, events: list[dict[str, Any]], by: str = "") -> dict[str, Any]:
    """Many alarms / status changes at once (an NMS poll): equipment higher up first, so one outage forms with the right
    root and the rest join it; each one judged as a single alarm would be."""
    from app.crm_core import inventory_service as inv

    def depth(e: dict[str, Any]) -> int:
        try:
            item = inv.resolve_item(db, tenant_id, e.get("node"))
        except ValueError:
            return 99
        n, cur = 0, item
        while cur is not None and cur.parent_id and n < 20:
            cur, n = db.get(InvItem, cur.parent_id), n + 1
        return n

    clears = [e for e in events if str(e.get("severity") or "").lower() in ("clear", "cleared", "ok", "up", "resolved", "normal")]
    raises = sorted((e for e in events if e not in clears), key=depth)
    results, counts = [], {}
    for e in raises + clears:
        try:
            out = ingest_event(db, tenant_id, {**e, "severity": "clear" if e in clears else e.get("severity")}, by=by)
            counts[out["action"]] = counts.get(out["action"], 0) + 1
            results.append({"node": e.get("node"), "action": out["action"], "outage": (out.get("outage") or {}).get("number")})
        except OpsError as exc:
            counts["rejected"] = counts.get("rejected", 0) + 1
            results.append({"node": e.get("node"), "action": "rejected", "why": str(exc)})
    return {"counts": counts, "results": results}


# ================================================================== tickets


def _team(db: Session, tenant_id: int, s: dict[str, Any], key: str, names: re.Pattern) -> tuple[int | None, int | None, str]:
    from app.models.lifecycle import Position
    from app.models.org import Department

    pid = s.get(f"{key}_position_id")
    if pid:
        p = db.get(Position, int(pid))
        if p is not None and p.tenant_id == tenant_id and p.is_active:
            return p.id, None, p.name
    for p in db.query(Position).filter(Position.tenant_id == tenant_id, Position.is_active.is_(True)).order_by(Position.id):
        if names.search(p.name or ""):
            return p.id, None, p.name
    did = s.get(f"{key}_department_id")
    for d in db.query(Department).filter(Department.tenant_id == tenant_id, Department.is_active.is_(True)).order_by(Department.id):
        if (did and d.id == int(did)) or (not did and names.search(d.name or "")):
            return None, d.id, d.name
    return None, None, ""


def csr_team(db: Session, tenant_id: int) -> dict[str, Any]:
    pid, did, name = _team(db, tenant_id, settings(db, tenant_id), "csr", _CSR_NAMES)
    return {"position_id": pid, "department_id": did, "name": name}


def _assign(db: Session, tenant_id: int, ticket: TroubleTicket, team: tuple[int | None, int | None, str], reason: str) -> None:
    from app.crm_core import lifecycle_service

    pid, did, _ = team
    if pid or did:
        lifecycle_service.assign(db, tenant_id, "ticket", ticket.id, None, pid, reason, "svcops", did)


def raise_tickets(db: Session, tenant_id: int, outage: SoOutage, by: str = "") -> dict[str, Any]:
    """The network ticket (network operations team) and a child ticket per affected customer (CSR team) - highest priority first, up to the cap.
    A customer's own open ticket raised since it started is linked under the network ticket instead of a new one."""
    from app.crm_core import comm_service, ticket_service

    s = settings(db, tenant_id)
    planned = outage.kind == "planned"
    severity = "low" if planned else _TICKET_SEV.get(outage.severity, "high")
    root = db.get(InvItem, outage.root_item_id) if outage.root_item_id else None
    where = _label(root) or outage.region
    created = linked = 0
    parent = db.get(TroubleTicket, outage.parent_ticket_id) if outage.parent_ticket_id else None
    if parent is None:
        parent = TroubleTicket(tenant_id=tenant_id, party_id=None, category="planned_maintenance" if planned else "network_outage", severity=severity,
                               product_line=outage.service_types or "network", sla_class="premium",
                               priority=ticket_service.assign_priority("premium", severity), status="open",
                               description=f"{outage.number}: {outage.title}. {outage.cause or ''} Affects {outage.customers} customer(s).".strip())
        db.add(parent)
        db.flush()
        pd = comm_service.ticket_detail(db, tenant_id, parent)
        pd.origin, pd.ref_number, pd.service_item = "network", outage.number, (root.identifier if root else outage.region)[:100]
        noc = _team(db, tenant_id, s, "noc", _NOC_NAMES)
        pd.group_name = noc[2][:100]
        _assign(db, tenant_id, parent, noc, f"Network ticket of {outage.number}")
        outage.parent_ticket_id = parent.id
        created += 1
    team = _team(db, tenant_id, s, "csr", _CSR_NAMES)
    impacts = (db.query(SoImpact).filter(SoImpact.outage_id == outage.id, SoImpact.active.is_(True), SoImpact.ticket_id.is_(None))
               .order_by(SoImpact.priority.desc(), SoImpact.id).all())
    already = db.query(SoImpact).filter(SoImpact.outage_id == outage.id, SoImpact.ticket_id.isnot(None)).count()
    room = max(0, int(s.get("ticket_cap") or 0) - already)
    since = (outage.detected_at or outage.created_at or utcnow()) - dt.timedelta(hours=2)
    for impact in impacts:
        own = (db.query(TroubleTicket).filter(TroubleTicket.tenant_id == tenant_id, TroubleTicket.party_id == impact.party_id,
                                              TroubleTicket.status.notin_(("resolved", "closed")), TroubleTicket.created_at >= since,
                                              TroubleTicket.id != parent.id).order_by(TroubleTicket.id.desc()).first()) if not planned else None
        if own is not None:
            d = comm_service.ticket_detail(db, tenant_id, own)
            if d.parent_ticket_id is None:
                d.parent_ticket_id = parent.id
            impact.ticket_id = own.id
            linked += 1
            continue
        if room <= 0:
            continue
        services = ", ".join(s_["label"] for s_ in _j(impact.services_json, [])[:3]) or (outage.service_types or "service")
        sla = "premium" if impact.segment.upper().startswith("B2B") else "standard"
        t = TroubleTicket(tenant_id=tenant_id, party_id=impact.party_id, category="planned_maintenance" if planned else "network_outage",
                          severity=severity, product_line=outage.service_types or "network", sla_class=sla,
                          priority=ticket_service.assign_priority(sla, severity), status="open",
                          description=(f"{'Planned maintenance' if planned else 'Network outage'} {outage.number} affects {impact.name}: {services} "
                                       f"({where}). Tell the customer and keep them updated until it is "
                                       f"{'finished' if planned else 'fixed'}." + (f" Priority: {impact.priority_reasons}." if impact.priority_reasons else "")))
        db.add(t)
        db.flush()
        d = comm_service.ticket_detail(db, tenant_id, t)
        d.parent_ticket_id, d.origin, d.ref_number = parent.id, "proactive", outage.number
        d.service_item = (root.identifier if root else outage.region)[:100]
        d.group_name = team[2][:100]
        _assign(db, tenant_id, t, team, f"Customer notification for {outage.number}")
        impact.ticket_id = t.id
        created += 1
        room -= 1
    db.flush()
    outage.tickets = db.query(SoImpact).filter(SoImpact.outage_id == outage.id, SoImpact.ticket_id.isnot(None)).count() + 1
    uncovered = db.query(SoImpact).filter(SoImpact.outage_id == outage.id, SoImpact.active.is_(True), SoImpact.ticket_id.is_(None)).count()
    text = (f"Raised {created} ticket(s), linked {linked} the customers had opened"
            + (f" - assigned to {team[2]}" if team[2] else " - no CSR team found (Service Management -> Settings)")
            + (f"; {uncovered} lower-priority customer(s) are covered by the network ticket and notifications only" if uncovered else "") + ".")
    note(db, outage, "ticket", text, by=by or "Service Management")
    db.flush()
    return {"parent_ticket_id": parent.id, "created": created, "linked": linked, "uncovered": uncovered, "team": team[2]}


def _close_tickets(db: Session, tenant_id: int, outage: SoOutage, resolution: str) -> dict[str, int]:
    """The network ticket, the CSR tickets the outage raised and (close_customer_tickets) the customers' own tickets it
    linked - resolved with the outage; field visits booked for them and not started are cancelled (cancel_field_visits)."""
    from app.crm_core import comm_service

    s = settings(db, tenant_id)
    counts = {"closed": 0, "customer_tickets": 0, "waiting_verification": 0, "visits_cancelled": 0}
    ids = [i.ticket_id for i in db.query(SoImpact).filter(SoImpact.outage_id == outage.id, SoImpact.ticket_id.isnot(None))]
    if outage.parent_ticket_id:
        ids.append(outage.parent_ticket_id)
    # tickets hung under the network ticket by hand (INT-95) close with it too
    if outage.parent_ticket_id:
        ids += [d.ticket_id for d in db.query(CmTicketDetail).filter(CmTicketDetail.parent_ticket_id == outage.parent_ticket_id)]
    now = utcnow()
    for tid in dict.fromkeys(ids):
        t = db.get(TroubleTicket, tid)
        if t is None or t.status in ("resolved", "closed"):
            continue
        d = comm_service.ticket_detail(db, tenant_id, t)
        mine = d.origin in ("proactive", "network") and d.ref_number == outage.number
        if (mine and (s.get("close_child_tickets") or tid == outage.parent_ticket_id)) or (not mine and s.get("close_customer_tickets")):
            t.status, d.sub_status, d.closed_at = "resolved", "resolved", now
            d.resolution = f"Resolved with {outage.number}: {resolution}"[:2000]
            counts["closed"] += 1
            if not mine:
                counts["customer_tickets"] += 1
            if s.get("cancel_field_visits"):
                counts["visits_cancelled"] += _cancel_visits(db, t, outage)
        else:
            d.sub_status = "pending_verification"  # the customer's own ticket: check with them it works again
            counts["waiting_verification"] += 1
    db.flush()
    return counts


def _cancel_visits(db: Session, ticket: TroubleTicket, outage: SoOutage) -> int:
    """Technician visits for a ticket the outage fixed, not started yet: cancelled and the engineer freed."""
    from app.models.assurance import TechnicianAssignment, WorkOrder
    from app.models.field_service import FsActivity

    n = 0
    for wo in db.query(WorkOrder).filter(WorkOrder.ticket_id == ticket.id, WorkOrder.status.in_(("unscheduled", "scheduled"))):
        db.query(TechnicianAssignment).filter(TechnicianAssignment.work_order_id == wo.id).delete()
        act = db.query(FsActivity).filter(FsActivity.work_order_id == wo.id).first()
        if act is not None:
            act.planned_start = act.planned_end = None
            act.notes = (f"{act.notes}\n" if act.notes else "") + f"Cancelled - fixed with {outage.number}"
        wo.status, wo.scheduled_window = "cancelled", f"not needed - fixed with {outage.number}"
        n += 1
    return n


# ================================================================== incidents


def declare(db: Session, tenant_id: int, data: dict[str, Any], by: str = "", source: str = "manual",
            events: list[SoEvent] | None = None) -> dict[str, Any]:
    """A new incident or planned maintenance - triaged, impact analysed, tickets raised, customers told."""
    s = settings(db, tenant_id)
    kind = "planned" if str(data.get("kind") or "").lower() in ("planned", "maintenance", "planned_maintenance", "change") else "unplanned"
    refs = _ids(data.get("items") or data.get("node") or data.get("item"))
    items, unknown = _items(db, tenant_id, refs)
    region = str(data.get("region") or "").strip() or (", ".join(unknown) if unknown and not items else "")
    if not items and not region:
        raise OpsError("What is affected? Name the equipment (an inventory item) or the area")
    now = utcnow()
    starts = local_to_utc(s, data.get("starts_at"))
    ends = local_to_utc(s, data.get("ends_at"))
    if kind == "planned":
        if starts is None or ends is None:
            raise OpsError("Planned maintenance needs when it starts and ends")
        if ends <= starts:
            raise OpsError("The maintenance must end after it starts")
    o = SoOutage(tenant_id=tenant_id, kind=kind, number=_number(db, tenant_id, SoOutage, "CHG" if kind == "planned" else "INC"),
                 title=str(data.get("title") or "")[:300], description=str(data.get("description") or "")[:4000],
                 region=region[:200], service_types=str(data.get("service_types") or data.get("service_type") or "")[:200],
                 cause=str(data.get("cause") or "")[:300], source=source, created_by=by[:200],
                 auto_notify=_yes(data.get("notify")) if data.get("notify") not in (None, "") else bool(s.get("auto_notify")))
    if kind == "planned":
        o.starts_at, o.ends_at, o.eta, o.eta_source = starts, ends, ends, "planned window"
        o.status = "in_progress" if starts <= now < ends else "scheduled"
        o.detected_at = starts
    else:
        o.status, o.detected_at, o.starts_at = "detected", starts or now, starts or now
    root = items[0] if items else None
    o.root_item_id = root.id if root else None
    o.item_ids_json = _dumps([i.id for i in items])
    if data.get("severity") in ("sev1", "sev2", "sev3", "sev4"):
        o.severity = data["severity"]
    if unknown:
        o.impact_json = _dumps({"nodes": unknown})  # equipment BRT 360 Inventory doesn't hold - the external inventory is asked about it
    db.add(o)
    db.flush()
    note(db, o, "status", f"{'Maintenance scheduled' if kind == 'planned' else 'Incident raised'} by {by or source}"
         + (f" - {', '.join(unknown)} isn't in BRT 360 Inventory; looked up in the external inventory and the customers' service records"
            if unknown else ""), by=by)
    if kind == "unplanned":
        for i in items:
            _set_oper(db, i, "down", o.number)
    impact = analyse_impact(db, tenant_id, o)
    keep = {k for k in ("title", "cause", "customer_summary") if data.get(k)} | ({"severity"} if data.get("severity") else set()) \
        | ({"eta"} if data.get("eta") else set())
    if data.get("customer_summary"):
        o.customer_summary = str(data["customer_summary"])[:600]
    if data.get("eta") and kind == "unplanned":
        o.eta, o.eta_source = local_to_utc(s, data["eta"]), "engineer"
    read = triage(db, tenant_id, o, events, keep)
    note(db, o, "ai", f"{o.ai_notes} Cause: {o.cause}. Severity {o.severity}. {impact['customers']} customer(s), {impact['services']} service(s)"
         + (f"; restoration expected {fmt_local(s, o.eta)} ({o.eta_source})" if o.eta and kind == "unplanned" else "") + ".", by="AI")
    tickets = raise_tickets(db, tenant_id, o, by) if s.get("auto_tickets") else None
    notified = _notify(db, tenant_id, o, "advance" if kind == "planned" and o.status == "scheduled" else "started", by)
    db.flush()
    return {"outage": outage_out(db, o), "impact": impact, "triage": read, "tickets": tickets, "notifications": notified}


def _notify(db: Session, tenant_id: int, outage: SoOutage, stage: str, by: str = "", force: bool = False) -> dict[str, Any] | None:
    from app.crm_core import svcops_notify

    if stage == "advance" and outage.starts_at:
        s = settings(db, tenant_id)
        # the advance notice goes when it is advance_hours before the work (now, if that is already past)
        lead = outage.starts_at - dt.timedelta(hours=float(s.get("advance_hours") or 0))
        if lead > utcnow() and not force:
            note(db, outage, "notification", f"Customers will be told {fmt_local(s, lead)} ({s.get('advance_hours')} h before the work).", by="Service Management")
            return {"queued": 0, "deferred_until": str(lead)}
    return svcops_notify.plan(db, tenant_id, outage, stage, by=by, force=force)


def _set_oper(db: Session, item: InvItem, status: str, reference: str) -> None:
    from app.crm_core import inventory_service as inv

    if item.oper_status == status or item.oper_status == "suspended":
        return
    before = item.oper_status
    item.oper_status = status
    inv._history(db, item, "status", {"oper_status": [before, status], "reference": reference}, "discovery", reference)


_ALLOWED = {
    "detected": {"investigating", "identified", "monitoring", "resolved", "cancelled"},
    "investigating": {"identified", "monitoring", "resolved", "cancelled"},
    "identified": {"investigating", "monitoring", "resolved", "cancelled"},
    "monitoring": {"investigating", "identified", "resolved"},
    "resolved": {"investigating"},  # reopened
    "scheduled": {"in_progress", "cancelled"},
    "in_progress": {"completed", "cancelled"},
    "completed": set(),
    "cancelled": set(),
}


def update(db: Session, tenant_id: int, outage: SoOutage, data: dict[str, Any], by: str = "") -> dict[str, Any]:
    """A status change, a new ETA, a cause found, equipment added, a note (public = customers hear it)."""
    s = settings(db, tenant_id)
    status = str(data.get("status") or "").strip().lower().replace(" ", "_")
    status = {"resolve": "resolved", "fixed": "resolved", "restored": "resolved", "complete": "completed", "done": "completed",
              "start": "in_progress", "started": "in_progress", "cancel": "cancelled", "reopen": "investigating",
              "ack": "investigating", "acknowledge": "investigating", "acknowledged": "investigating"}.get(status, status)
    changed: list[str] = []
    stage: str | None = None
    if status and status != outage.status:
        valid = UNPLANNED_STATUSES if outage.kind == "unplanned" else PLANNED_STATUSES
        if status not in valid:
            raise OpsError(f"{outage.number} can be {', '.join(sorted(_ALLOWED.get(outage.status, set()))) or 'nothing more'}")
        if status not in _ALLOWED.get(outage.status, set()):
            raise OpsError(f"{outage.number} is {outage.status.replace('_', ' ')} - it can't go to {status.replace('_', ' ')}")
        before = outage.status
        outage.status = status
        if outage.acknowledged_at is None and before == "detected":
            outage.acknowledged_at = utcnow()
        changed.append(f"status {before} -> {status}")
        if status in ("resolved", "completed"):
            stage = "resolved"
        elif status == "cancelled":
            stage = "cancelled"
        elif status == "in_progress":
            stage = "started"
        elif before == "resolved":
            outage.resolved_at = None
            stage = "started"
    if data.get("eta") not in (None, ""):
        eta = local_to_utc(s, data["eta"])
        moved = outage.eta is None or abs((eta - outage.eta).total_seconds()) >= 30 * 60
        outage.eta, outage.eta_source = eta, "engineer"
        if outage.kind == "planned" and eta and outage.ends_at and eta > outage.ends_at:
            outage.ends_at = eta
            stage = stage or "extended"
        changed.append(f"ETA {fmt_local(s, eta)}")
        if moved and stage is None and outage.status not in CLOSED_STATUSES:
            stage = "update"
    for key in ("cause", "customer_summary", "title"):
        if data.get(key):
            setattr(outage, key, str(data[key])[:600 if key == "customer_summary" else 300])
            changed.append(key.replace("_", " "))
            if key == "cause":
                outage.cause_code = cause_of(outage.cause)[0] or outage.cause_code
    if data.get("severity") in ("sev1", "sev2", "sev3", "sev4") and data["severity"] != outage.severity:
        outage.severity = data["severity"]
        changed.append(f"severity {outage.severity}")
    added = _ids(data.get("add_items"))
    if added:
        items, unknown = _items(db, tenant_id, added)
        if unknown and network_source(db, tenant_id) == "brt":
            raise OpsError(f"Not in BRT 360 Inventory: {', '.join(unknown)}")
        ids = list(dict.fromkeys([*_j(outage.item_ids_json, []), *[i.id for i in items]]))
        outage.item_ids_json = _dumps(ids)
        if unknown:  # equipment an external inventory holds: asked about with the rest
            data_ = _j(outage.impact_json, {})
            data_["external_nodes"] = list(dict.fromkeys([*_external_nodes(outage), *unknown]))
            outage.impact_json = _dumps(data_)
        analyse_impact(db, tenant_id, outage)
        raise_tickets(db, tenant_id, outage, by)
        changed.append(f"added {', '.join([*(i.identifier for i in items), *unknown])}")
    text = str(data.get("note") or "").strip()
    public = _yes(data.get("public"))
    if text and public and stage is None and outage.status not in CLOSED_STATUSES:
        stage = "update"
    if not changed and not text:
        raise OpsError("Nothing to change - give a status, an ETA, a cause or a note")
    note(db, outage, "status" if status else "note", "; ".join(changed) + (f" - {text}" if text else "") if changed else text,
         public=public or stage is not None, by=by)
    if text and public:
        outage.messages_json = _dumps({**_j(outage.messages_json, {}), "update_note": text[:500]})
    out: dict[str, Any] = {"changed": changed}
    if stage == "resolved":
        out["resolution"] = _resolve(db, tenant_id, outage, text or outage.cause or "Service restored", by)
    if stage == "cancelled" and outage.kind == "unplanned":
        _restore(db, tenant_id, outage)
    if stage:
        out["notifications"] = _notify(db, tenant_id, outage, stage, by)
    db.flush()
    out["outage"] = outage_out(db, outage)
    return out


def _restore(db: Session, tenant_id: int, outage: SoOutage) -> None:
    for i in _j(outage.item_ids_json, []):
        item = db.get(InvItem, int(i))
        if item is not None and item.oper_status in ("down", "degraded"):
            _set_oper(db, item, "up", outage.number)
    for e in db.query(SoEvent).filter(SoEvent.outage_id == outage.id, SoEvent.status == "open"):
        e.status, e.cleared_at = "cleared", utcnow()
        if e.item_id:
            item = db.get(InvItem, e.item_id)
            if item is not None and item.oper_status in ("down", "degraded"):
                _set_oper(db, item, "up", outage.number)


def _resolve(db: Session, tenant_id: int, outage: SoOutage, resolution: str, by: str) -> dict[str, Any]:
    s = settings(db, tenant_id)
    outage.resolved_at = utcnow()
    if outage.kind == "unplanned":
        _restore(db, tenant_id, outage)
    tickets = _close_tickets(db, tenant_id, outage, resolution)
    start = outage.detected_at or outage.starts_at or outage.created_at
    hours = (outage.resolved_at - start).total_seconds() / 3600 if start else 0
    credit = outage.kind == "unplanned" and hours >= float(s.get("credit_after_hours") or 0) > 0
    if credit:
        db.query(SoImpact).filter(SoImpact.outage_id == outage.id, SoImpact.active.is_(True)).update({SoImpact.credit_due: True})
    problem = check_recurring(db, tenant_id, outage) if outage.kind == "unplanned" else None
    outage.messages_json = _dumps({**_j(outage.messages_json, {}), "resolution": resolution[:300]})
    note(db, outage, "status", f"{'Completed' if outage.kind == 'planned' else 'Resolved'} after {hours:.1f} h. {tickets['closed']} ticket(s) closed"
         + (f" (incl. {tickets['customer_tickets']} the customers raised)" if tickets["customer_tickets"] else "")
         + (f", {tickets['waiting_verification']} waiting for the customer to confirm" if tickets["waiting_verification"] else "")
         + (f", {tickets['visits_cancelled']} technician visit(s) cancelled" if tickets["visits_cancelled"] else "")
         + ("; customers are due a service credit" if credit else "") + (f"; recurring - problem {problem.number}" if problem else "") + ".", by=by)
    return {"hours": round(hours, 2), "tickets_closed": tickets["closed"], "customer_tickets_closed": tickets["customer_tickets"],
            "visits_cancelled": tickets["visits_cancelled"], "credit_due": credit, "problem": problem.number if problem else None}


# ================================================================== alarms


def ingest_event(db: Session, tenant_id: int, data: dict[str, Any], by: str = "") -> dict[str, Any]:
    """One alarm from monitoring - deduplicated, cleared, suppressed, correlated or raised as a new incident."""
    from app.crm_core import inventory_service as inv

    s = settings(db, tenant_id)
    now = utcnow()
    severity = str(data.get("severity") or "major").strip().lower()
    severity = {"cleared": "clear", "ok": "clear", "resolved": "clear", "normal": "clear", "crit": "critical", "high": "major",
                "medium": "minor", "low": "warning", "warn": "warning"}.get(severity, severity)
    if severity not in _SEV_RANK:
        raise OpsError("Severity is critical, major, minor, warning, info or clear")
    node = str(data.get("node") or data.get("item") or "").strip()
    event_type = re.sub(r"[^a-z0-9]+", "_", str(data.get("event_type") or "alarm").lower()).strip("_")[:60] or "alarm"
    region = str(data.get("region") or "").strip()
    if not node and not region:
        raise OpsError("Which equipment (node) or area is the alarm about?")
    item = None
    if node:
        try:
            item = inv.resolve_item(db, tenant_id, node)
        except ValueError:
            item = None
    external = str(data.get("external_id") or "").strip()[:120]
    key = (f"x:{data.get('source') or ''}:{external}" if external else f"n:{(item.id if item else node.lower() or region.lower())}:{event_type}")[:300]
    if severity == "clear":
        return _clear(db, tenant_id, key, item, node, event_type, by)
    open_same = db.query(SoEvent).filter(SoEvent.tenant_id == tenant_id, SoEvent.dedupe_key == key, SoEvent.status.in_(("open", "suppressed"))).first()
    if open_same is not None:
        open_same.count += 1
        open_same.last_seen_at = now
        if _SEV_RANK[severity] > _SEV_RANK.get(open_same.severity, 0):
            open_same.severity = severity
        return {"action": "duplicate", "event": event_out(open_same), "outage": open_same.outage_id and outage_out(db, db.get(SoOutage, open_same.outage_id))}
    db.flush()
    e = SoEvent(tenant_id=tenant_id, source=str(data.get("source") or "manual")[:60], external_id=external, dedupe_key=key, node=node[:200],
                item_id=item.id if item else None, region=region[:200], event_type=event_type, severity=severity,
                service_type=str(data.get("service_type") or "")[:60], message=str(data.get("message") or "")[:4000],
                raised_at=parse_when(data.get("raised_at")) or now, last_seen_at=now, raw_json=_dumps(data.get("raw") or {}))
    db.add(e)
    db.flush()
    if item is not None and _SEV_RANK[severity] >= 2:
        _set_oper(db, item, "down" if _SEV_RANK[severity] >= 3 else "degraded", f"alarm {e.id}")
    # equipment BRT 360 doesn't hold is matched by its name (an external inventory's node), like an area
    named = region or (node if item is None else "")
    # inside maintenance: the work makes the noise
    for o in db.query(SoOutage).filter(SoOutage.tenant_id == tenant_id, SoOutage.kind == "planned", SoOutage.status.in_(("scheduled", "in_progress"))):
        if o.starts_at and o.ends_at and o.starts_at - dt.timedelta(minutes=15) <= now <= o.ends_at + dt.timedelta(minutes=30) and _covers(db, o, item, named):
            e.status, e.outage_id, e.correlation = "suppressed", o.id, f"inside maintenance {o.number}"
            note(db, o, "alarm", f"Alarm suppressed - {event_type} on {node or region} during the work", by="Network monitoring")
            return {"action": "suppressed", "event": event_out(e), "outage": outage_out(db, o)}
    window = now - dt.timedelta(minutes=int(s.get("correlation_minutes") or 30))
    open_incidents = (db.query(SoOutage).filter(SoOutage.tenant_id == tenant_id, SoOutage.kind == "unplanned",
                                                SoOutage.status.notin_(CLOSED_STATUSES)).order_by(SoOutage.id.desc()).all())
    for o in open_incidents:
        why = _correlates(db, tenant_id, o, item, named, window)
        if why:
            e.outage_id, e.correlation = o.id, why
            o.last_event_at = now
            if o.status == "monitoring" and _SEV_RANK[severity] >= 3:
                o.status = "investigating"
                note(db, o, "status", "A new alarm came in while monitoring - back to investigating", by="Network monitoring")
            if why.startswith("feeds"):  # upstream equipment: it is the root
                ids = list(dict.fromkeys([item.id, *_j(o.item_ids_json, [])]))
                o.root_item_id, o.item_ids_json = item.id, _dumps(ids)
                before = o.customers
                analyse_impact(db, tenant_id, o)
                note(db, o, "ai", f"Root cause moved to {_label(item)} - it {why}. Impact {before} -> {o.customers} customer(s).", by="Network monitoring")
                raise_tickets(db, tenant_id, o, "Network monitoring")
                if o.customers > before:
                    _notify(db, tenant_id, o, "started", "Network monitoring")
            else:
                note(db, o, "alarm", f"{severity} {event_type} on {node or region} - {why}", by="Network monitoring")
            return {"action": "correlated", "event": event_out(e), "outage": outage_out(db, o)}
    raise_now = s.get("auto_raise") and severity in (s.get("auto_raise_severities") or [])
    storm = False
    if not raise_now and s.get("auto_raise") and _SEV_RANK[severity] >= 1 and item is not None:
        nearby = (db.query(SoEvent).filter(SoEvent.tenant_id == tenant_id, SoEvent.status == "open", SoEvent.outage_id.is_(None),
                                          SoEvent.raised_at >= window).all())
        place = item.location_id
        same = [x for x in nearby if x.item_id and (db.get(InvItem, x.item_id) or item).location_id == place]
        storm = len(same) >= int(s.get("storm_count") or 3)
    if not (raise_now or storm):
        e.correlation = "watching - not severe enough to raise an incident on its own"
        return {"action": "watch", "event": event_out(e), "outage": None}
    group = [e]
    if storm:
        group = [x for x in db.query(SoEvent).filter(SoEvent.tenant_id == tenant_id, SoEvent.status == "open", SoEvent.outage_id.is_(None),
                                                     SoEvent.raised_at >= window).all()
                 if x.item_id and db.get(InvItem, x.item_id) and db.get(InvItem, x.item_id).location_id == item.location_id]
    location = db.get(InvItem, item.location_id) if storm and item and item.location_id else None
    created = declare(db, tenant_id, {"kind": "unplanned", "items": [location.identifier if location else item.identifier] if item else ([node] if node else []),
                                      "region": region if not item else "", "service_types": e.service_type,
                                      "description": "; ".join(f"{x.severity} {x.event_type} on {x.node or x.region}: {x.message}" for x in group)[:3000],
                                      "severity": "sev3" if storm else None},
                      by=by or "Network monitoring", source="monitoring", events=group)
    o = db.query(SoOutage).filter(SoOutage.tenant_id == tenant_id, SoOutage.number == created["outage"]["number"]).first()
    for x in group:
        x.outage_id, x.correlation = o.id, ("alarm storm in one place" if storm else "raised the incident")
    o.last_event_at = now
    return {"action": "raised", "event": event_out(e), "outage": outage_out(db, o), "tickets": created["tickets"], "notifications": created["notifications"]}


def _affected_ids(outage: SoOutage) -> set[int]:
    return {int(i) for i in _j(outage.impact_json, {}).get("item_ids", [])} | {int(i) for i in _j(outage.item_ids_json, [])}


def _covers(db: Session, outage: SoOutage, item: InvItem | None, region: str) -> bool:
    if item is not None:
        return item.id in _affected_ids(outage)
    return bool(region) and region.lower() in (outage.region or "").lower()


def _correlates(db: Session, tenant_id: int, outage: SoOutage, item: InvItem | None, region: str, window: dt.datetime) -> str:
    from app.crm_core import inventory_service as inv

    if item is not None:
        if item.id in _affected_ids(outage):
            return "on equipment this incident already took down"
        if outage.root_item_id:
            reach = {a["id"] for a in inv.impact(db, tenant_id, item)["affected"]}
            if outage.root_item_id in reach:
                root = db.get(InvItem, outage.root_item_id)
                return f"feeds {root.identifier if root else 'the root'}"
            root = db.get(InvItem, outage.root_item_id)
            recent = (outage.last_event_at or outage.detected_at or outage.created_at) >= window
            if root is not None and recent and root.location_id and root.location_id == item.location_id:
                return "in the same place within the correlation window"
        return ""
    recent = (outage.last_event_at or outage.detected_at or outage.created_at) >= window
    if region and recent and outage.region and (region.lower() in outage.region.lower() or outage.region.lower() in region.lower()):
        return "in the same area within the correlation window"
    return ""


def _clear(db: Session, tenant_id: int, key: str, item: InvItem | None, node: str, event_type: str, by: str) -> dict[str, Any]:
    s = settings(db, tenant_id)
    q = db.query(SoEvent).filter(SoEvent.tenant_id == tenant_id, SoEvent.status.in_(("open", "suppressed")))
    rows = q.filter(SoEvent.dedupe_key == key).all()
    if not rows and item is not None:
        rows = q.filter(SoEvent.item_id == item.id).all()
    if not rows:
        return {"action": "nothing_to_clear", "event": None, "outage": None}
    now = utcnow()
    outages = set()
    for e in rows:
        e.status, e.cleared_at = "cleared", now
        db.flush()
        if e.outage_id:
            outages.add(e.outage_id)
        if e.item_id and not q.filter(SoEvent.item_id == e.item_id, SoEvent.status == "open").first():
            target = db.get(InvItem, e.item_id)
            if target is not None:
                _set_oper(db, target, "up", f"alarm {e.id} cleared")
    out = None
    for oid in outages:
        o = db.get(SoOutage, oid)
        if o is None or o.kind != "unplanned" or o.status in CLOSED_STATUSES:
            continue
        still = db.query(SoEvent).filter(SoEvent.outage_id == o.id, SoEvent.status == "open").count()
        if still == 0 and o.status != "monitoring":
            o.status = "monitoring"
            if o.acknowledged_at is None:
                o.acknowledged_at = now
            o.last_event_at = now
            mode, minutes = s.get("auto_close") or "after_quiet", int(s.get("auto_resolve_minutes") or 0)
            if mode == "immediately" or (mode == "after_quiet" and minutes <= 0):
                # the network is back: the INC and its tickets close and the customers get the all-clear now
                note(db, o, "status", "Every alarm has cleared - the network is back", by=by or "Network monitoring")
                update(db, tenant_id, o, {"status": "resolved", "note": "The network is back - every alarm cleared"}, by=by or "Network monitoring")
            else:
                note(db, o, "status", "Every alarm has cleared - service should be back"
                     + (f"; it closes by itself, with its tickets and the customers told, after {minutes} quiet minutes" if mode == "after_quiet"
                        else "; resolve it once confirmed"), by=by or "Network monitoring")
        out = o
    return {"action": "cleared", "event": event_out(rows[0]), "cleared": len(rows), "outage": outage_out(db, out) if out else None}


# ================================================================== problems


def check_recurring(db: Session, tenant_id: int, outage: SoOutage) -> SoProblem | None:
    """Repeated incidents on the same equipment: their problem (raised once, then each new one is added to it)."""
    s = settings(db, tenant_id)
    if not outage.root_item_id:
        return None
    if outage.problem_id:
        return db.get(SoProblem, outage.problem_id)
    since = utcnow() - dt.timedelta(days=int(s.get("recurring_days") or 30))
    same = (db.query(SoOutage).filter(SoOutage.tenant_id == tenant_id, SoOutage.kind == "unplanned", SoOutage.root_item_id == outage.root_item_id,
                                      SoOutage.created_at >= since, SoOutage.status != "cancelled").all())
    if len(same) < int(s.get("recurring_count") or 2):
        return None
    problem = next((db.get(SoProblem, o.problem_id) for o in same if o.problem_id), None)
    root = db.get(InvItem, outage.root_item_id)
    if problem is None:
        problem = SoProblem(tenant_id=tenant_id, number=_number(db, tenant_id, SoProblem, "PRB"), title=f"Recurring outages on {_label(root)}",
                            item_id=outage.root_item_id, source="recurring", status="new",
                            root_cause=f"Likely: {outage.cause}" if outage.cause else "")
        db.add(problem)
        db.flush()
    for o in same:
        o.problem_id = problem.id
    _problem_stats(db, problem)
    return problem


def _problem_stats(db: Session, p: SoProblem) -> None:
    rows = db.query(SoOutage).filter(SoOutage.problem_id == p.id).all()
    p.occurrences = len(rows)
    p.minutes_down = round(sum(((o.resolved_at or utcnow()) - (o.detected_at or o.created_at)).total_seconds() / 60 for o in rows), 1)


def save_problem(db: Session, tenant_id: int, data: dict[str, Any], problem_id: int | None = None) -> dict[str, Any]:
    if problem_id:
        p = db.get(SoProblem, problem_id)
        if p is None or p.tenant_id != tenant_id:
            raise OpsError("Problem not found")
    else:
        if not str(data.get("title") or "").strip():
            raise OpsError("A problem needs a title")
        p = SoProblem(tenant_id=tenant_id, number=_number(db, tenant_id, SoProblem, "PRB"), title=str(data["title"])[:300], source="manual")
        db.add(p)
    for key in ("title", "root_cause", "workaround", "fix"):
        if data.get(key) is not None:
            setattr(p, key, str(data[key])[:4000])
    if data.get("status"):
        if data["status"] not in ("new", "investigating", "known_error", "resolved", "closed"):
            raise OpsError("A problem is new, investigating, known_error, resolved or closed")
        p.status = data["status"]
    if data.get("item"):
        p.item_id = _items(db, tenant_id, [str(data["item"])])[0][0].id if _items(db, tenant_id, [str(data["item"])])[0] else p.item_id
    db.flush()
    for ref in _ids(data.get("outages")):
        o = outage_of(db, tenant_id, ref)
        o.problem_id = p.id
    _problem_stats(db, p)
    db.flush()
    return problem_out(db, p)


def problem_out(db: Session, p: SoProblem) -> dict[str, Any]:
    item = db.get(InvItem, p.item_id) if p.item_id else None
    return {"id": p.id, "number": p.number, "title": p.title, "status": p.status, "item": _label(item), "root_cause": p.root_cause,
            "workaround": p.workaround, "fix": p.fix, "source": p.source, "occurrences": p.occurrences, "minutes_down": p.minutes_down,
            "outages": [o.number for o in db.query(SoOutage).filter(SoOutage.problem_id == p.id).order_by(SoOutage.id)],
            "created_at": p.created_at, "updated_at": p.updated_at}


def problems(db: Session, tenant_id: int) -> list[dict[str, Any]]:
    return [problem_out(db, p) for p in db.query(SoProblem).filter(SoProblem.tenant_id == tenant_id).order_by(SoProblem.id.desc()).limit(200)]


# ================================================================== views


def event_out(e: SoEvent | None) -> dict[str, Any] | None:
    if e is None:
        return None
    return {"id": e.id, "source": e.source, "external_id": e.external_id, "node": e.node, "item_id": e.item_id, "region": e.region,
            "event_type": e.event_type, "severity": e.severity, "service_type": e.service_type, "message": e.message, "status": e.status,
            "outage_id": e.outage_id, "correlation": e.correlation, "count": e.count, "raised_at": e.raised_at, "last_seen_at": e.last_seen_at,
            "cleared_at": e.cleared_at}


def outage_out(db: Session, o: SoOutage | None, full: bool = False) -> dict[str, Any] | None:
    if o is None:
        return None
    s = settings(db, o.tenant_id)
    root = db.get(InvItem, o.root_item_id) if o.root_item_id else None
    out = {"id": o.id, "number": o.number, "kind": o.kind, "title": o.title, "status": o.status, "severity": o.severity, "region": o.region,
           "root": _label(root) or None, "root_item_id": o.root_item_id, "service_types": o.service_types, "cause": o.cause, "cause_code": o.cause_code,
           "customer_summary": o.customer_summary, "starts_at": o.starts_at, "ends_at": o.ends_at, "eta": o.eta, "eta_source": o.eta_source,
           "eta_local": fmt_local(s, o.eta), "starts_local": fmt_local(s, o.starts_at), "ends_local": fmt_local(s, o.ends_at),
           "detected_at": o.detected_at, "acknowledged_at": o.acknowledged_at, "resolved_at": o.resolved_at, "customers": o.customers,
           "services": o.services, "tickets": o.tickets, "parent_ticket_id": o.parent_ticket_id, "problem_id": o.problem_id, "source": o.source,
           "auto_notify": o.auto_notify, "created_by": o.created_by, "created_at": o.created_at, "open": o.status not in CLOSED_STATUSES,
           "notified": db.query(SoNotification).filter(SoNotification.outage_id == o.id, SoNotification.status.in_(("sent", "simulated"))).count(),
           "alarms": db.query(SoEvent).filter(SoEvent.outage_id == o.id).count()}
    if not full:
        return out
    from app.crm_core import svcops_notify

    items = [db.get(InvItem, int(i)) for i in _j(o.item_ids_json, [])]
    impact = _j(o.impact_json, {})
    impact.pop("item_ids", None)
    impacts = db.query(SoImpact).filter(SoImpact.outage_id == o.id).order_by(SoImpact.active.desc(), SoImpact.priority.desc(), SoImpact.id).limit(500).all()
    problem = db.get(SoProblem, o.problem_id) if o.problem_id else None
    return {**out, "description": o.description, "ai_notes": o.ai_notes, "items": [_label(i) for i in items if i is not None], "impact": impact,
            "customers_list": [{"id": i.id, "party_id": i.party_id, "name": i.name, "segment": i.segment, "services": _j(i.services_json, []),
                                "how": i.how, "priority": i.priority, "why": i.priority_reasons, "ticket_id": i.ticket_id, "stages": _ids(i.stages),
                                "messages": i.messages, "credit_due": i.credit_due, "active": i.active} for i in impacts],
            "timeline": [{"id": u.id, "at": u.at, "kind": u.kind, "status": u.status, "text": u.text, "public": u.public, "by": u.by}
                         for u in db.query(SoOutageUpdate).filter(SoOutageUpdate.outage_id == o.id).order_by(SoOutageUpdate.id.desc()).limit(200)],
            "events": [event_out(e) for e in db.query(SoEvent).filter(SoEvent.outage_id == o.id).order_by(SoEvent.id.desc()).limit(200)],
            "notifications": svcops_notify.summary(db, o),
            "problem": problem_out(db, problem) if problem else None,
            "next": sorted(_ALLOWED.get(o.status, set()))}


def list_outages(db: Session, tenant_id: int, status: str = "", kind: str = "", limit: int = 200) -> list[dict[str, Any]]:
    q = db.query(SoOutage).filter(SoOutage.tenant_id == tenant_id)
    if kind:
        q = q.filter(SoOutage.kind == kind)
    if status == "open":
        q = q.filter(SoOutage.status.notin_(CLOSED_STATUSES))
    elif status == "closed":
        q = q.filter(SoOutage.status.in_(CLOSED_STATUSES))
    elif status:
        q = q.filter(SoOutage.status == status)
    return [outage_out(db, o) for o in q.order_by(SoOutage.id.desc()).limit(min(limit, 500))]


def list_events(db: Session, tenant_id: int, status: str = "", limit: int = 200) -> list[dict[str, Any]]:
    q = db.query(SoEvent).filter(SoEvent.tenant_id == tenant_id)
    if status:
        q = q.filter(SoEvent.status == status)
    return [event_out(e) for e in q.order_by(SoEvent.id.desc()).limit(min(limit, 500))]


def overview(db: Session, tenant_id: int) -> dict[str, Any]:
    now = utcnow()
    month = now - dt.timedelta(days=30)
    open_rows = db.query(SoOutage).filter(SoOutage.tenant_id == tenant_id, SoOutage.status.notin_(CLOSED_STATUSES)).all()
    unplanned = [o for o in open_rows if o.kind == "unplanned"]
    upcoming = [o for o in open_rows if o.kind == "planned"]
    done = (db.query(SoOutage).filter(SoOutage.tenant_id == tenant_id, SoOutage.kind == "unplanned", SoOutage.status == "resolved",
                                      SoOutage.resolved_at >= month).all())
    mttr = [((o.resolved_at - o.detected_at).total_seconds() / 60) for o in done if o.detected_at and o.resolved_at]
    acked = (db.query(SoOutage).filter(SoOutage.tenant_id == tenant_id, SoOutage.kind == "unplanned", SoOutage.acknowledged_at.isnot(None),
                                       SoOutage.created_at >= month).all())
    mtta = [((o.acknowledged_at - o.detected_at).total_seconds() / 60) for o in acked if o.detected_at and o.acknowledged_at >= o.detected_at]
    day = now - dt.timedelta(hours=24)
    events = db.query(SoEvent.status, func.count(SoEvent.id)).filter(SoEvent.tenant_id == tenant_id, SoEvent.raised_at >= day).group_by(SoEvent.status).all()
    ev = dict(events)
    total_events = sum(ev.values())
    raised = db.query(func.count(SoOutage.id)).filter(SoOutage.tenant_id == tenant_id, SoOutage.source == "monitoring", SoOutage.created_at >= day).scalar() or 0
    week = now - dt.timedelta(days=7)
    by_channel = dict(db.query(SoNotification.channel, func.count(SoNotification.id)).filter(
        SoNotification.tenant_id == tenant_id, SoNotification.created_at >= week, SoNotification.status.in_(("sent", "simulated"))).group_by(SoNotification.channel).all())
    pending = db.query(func.count(SoNotification.id)).filter(SoNotification.tenant_id == tenant_id, SoNotification.status.in_(("queued", "scheduled"))).scalar() or 0
    failed = db.query(func.count(SoNotification.id)).filter(SoNotification.tenant_id == tenant_id, SoNotification.status == "failed",
                                                            SoNotification.created_at >= week).scalar() or 0
    return {"open_incidents": len(unplanned), "planned_open": len(upcoming),
            "customers_affected_now": sum(o.customers for o in unplanned if o.status != "monitoring"),
            "sev1_open": sum(1 for o in unplanned if o.severity == "sev1"),
            "mttr_minutes": round(sorted(mttr)[len(mttr) // 2], 1) if mttr else None,
            "mtta_minutes": round(sorted(mtta)[len(mtta) // 2], 1) if mtta else None,
            "resolved_30d": len(done),
            "events_24h": total_events, "events_by_status_24h": ev,
            "noise_reduction_pct": round(100 * (1 - (raised / total_events)), 1) if total_events else None,
            "notifications_7d": by_channel, "notifications_pending": pending, "notifications_failed_7d": failed,
            "problems_open": db.query(func.count(SoProblem.id)).filter(SoProblem.tenant_id == tenant_id, SoProblem.status.notin_(("resolved", "closed"))).scalar() or 0,
            "active": [outage_out(db, o) for o in sorted(open_rows, key=lambda o: (o.kind != "unplanned", o.severity, -(o.id)))][:20],
            "csr_team": csr_team(db, tenant_id)}


def customer_outages(db: Session, tenant_id: int, party_id: int) -> list[dict[str, Any]]:
    """The open incidents and maintenance a customer is affected by - the CSR desk and the portal show them."""
    s = settings(db, tenant_id)
    rows = (db.query(SoOutage, SoImpact).join(SoImpact, SoImpact.outage_id == SoOutage.id)
            .filter(SoImpact.tenant_id == tenant_id, SoImpact.party_id == party_id, SoImpact.active.is_(True),
                    SoOutage.status.notin_(CLOSED_STATUSES)).order_by(SoOutage.id.desc()).limit(10).all())
    return [{"number": o.number, "kind": o.kind, "title": o.title, "status": o.status, "summary": o.customer_summary,
             "eta_local": fmt_local(s, o.eta), "starts_local": fmt_local(s, o.starts_at), "ends_local": fmt_local(s, o.ends_at),
             "services": [x["label"] for x in _j(i.services_json, [])], "ticket_id": i.ticket_id, "told": _ids(i.stages)} for o, i in rows]


# ================================================================== the worker


def tick(db: Session, tenant_id: int) -> dict[str, int]:
    """Time-driven steps of one tenant: planned work starting / overrunning, reminders and advance notices coming due,
    incidents quiet long enough after every alarm cleared."""
    s = settings(db, tenant_id)
    now = utcnow()
    counts = {"started": 0, "advance": 0, "reminder": 0, "extended": 0, "auto_resolved": 0}
    for o in db.query(SoOutage).filter(SoOutage.tenant_id == tenant_id, SoOutage.kind == "planned", SoOutage.status.in_(("scheduled", "in_progress"))):
        sent = set(_ids(o.stages_sent))
        if o.status == "scheduled" and o.starts_at:
            if "advance" not in sent and now >= o.starts_at - dt.timedelta(hours=float(s.get("advance_hours") or 0)) and now < o.starts_at:
                _notify(db, tenant_id, o, "advance", "Service Management", force=True)
                counts["advance"] += 1
            elif "reminder" not in sent and now >= o.starts_at - dt.timedelta(hours=float(s.get("reminder_hours") or 0)) and now < o.starts_at:
                _notify(db, tenant_id, o, "reminder", "Service Management")
                counts["reminder"] += 1
            if now >= o.starts_at:
                o.status = "in_progress"
                note(db, o, "status", "The maintenance window has started", by="Service Management")
                _notify(db, tenant_id, o, "started", "Service Management")
                counts["started"] += 1
        if o.status == "in_progress" and o.ends_at and now > o.ends_at + dt.timedelta(minutes=15) and "extended" not in sent:
            o.eta, o.eta_source = now + dt.timedelta(hours=1), "overrun"
            note(db, o, "status", "The work is taking longer than planned - customers told it is extended", public=True, by="Service Management")
            _notify(db, tenant_id, o, "extended", "Service Management")
            counts["extended"] += 1
    minutes = int(s.get("auto_resolve_minutes") or 0)
    if (s.get("auto_close") or "after_quiet") == "after_quiet" and minutes > 0:
        # every alarm cleared and none came back for the quiet time: the INC, its tickets close and the customers are told
        for o in db.query(SoOutage).filter(SoOutage.tenant_id == tenant_id, SoOutage.kind == "unplanned", SoOutage.status == "monitoring"):
            quiet_since = o.last_event_at or o.updated_at
            if quiet_since and now - quiet_since >= dt.timedelta(minutes=minutes) and not db.query(SoEvent).filter(
                    SoEvent.outage_id == o.id, SoEvent.status == "open").first():
                update(db, tenant_id, o, {"status": "resolved", "note": f"The network is back - every alarm cleared and stayed clear for {minutes} minutes"},
                       by="Network monitoring")
                counts["auto_resolved"] += 1
    return counts


def run_due(session_factory) -> None:
    """Every minute: each tenant with incidents or messages waiting - its time-driven steps, then the messages due."""
    from app import rls
    from app.crm_core import svcops_notify

    with session_factory() as db:
        tenants = {t for (t,) in db.query(SoOutage.tenant_id).filter(SoOutage.status.notin_(CLOSED_STATUSES)).distinct()}
        tenants |= {t for (t,) in db.query(SoNotification.tenant_id).filter(SoNotification.status.in_(("queued", "scheduled"))).distinct()}
    for tenant_id in sorted(tenants):
        with session_factory() as db:
            try:
                rls.scope(db, tenant_id)
                tick(db, tenant_id)
                db.commit()
                svcops_notify.dispatch_due(db, tenant_id)
                db.commit()
            except Exception:  # noqa: BLE001 - one tenant's trouble never stops the others
                db.rollback()
                import logging

                logging.getLogger(__name__).exception("Service management tick failed for tenant %s", tenant_id)
