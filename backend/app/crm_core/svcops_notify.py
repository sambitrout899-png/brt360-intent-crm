"""Telling affected customers about an incident or planned maintenance - deciding who hears what, on which channel,
when, in which words (crm_core/svcops_service.py decides that they should).

  plan(outage, stage)  one message per affected customer contact for a stage of the incident:
      advance / reminder (planned work coming), started, update (a new ETA, a public note), extended (overrunning),
      resolved (the all-clear, with a service credit when it was down long), cancelled.
  dispatch_due()       sends what is due through crm_core/notification_channels.py (the worker, every minute).

How it decides - per customer, per contact:
  - channel   what we can reach them on (a valid email, a mobile number), minus what they opted out of; their own
              preferred order first (Service Management -> preferences, else the contact's preferred channel); then
              what suits the moment: planned work far ahead -> email; urgent (started, reminder) -> WhatsApp / SMS;
              the all-clear -> where the bad news went. When the MOBILE network is what is down, SMS and WhatsApp may
              not arrive - email goes first and the phone message follows for the all-clear; when fixed broadband is
              down, the phone (mobile data) reaches them, home email may not. Business customers get a second channel
              (email for the record) on the important stages.
  - time      quiet hours (the customer's, else the tenant's) hold non-urgent messages until morning; a business
              customer's unplanned outage goes at once. A held "started" or "update" whose incident is fixed before
              morning is dropped - only the all-clear goes.
  - amount    one message per stage (an update waits update_gap_minutes after the last one unless the ETA moved a lot),
              at most max_messages per incident (the all-clear always goes); an older update not yet sent is replaced by
              a newer one.
  - words     the tenant's own templates, else composed once per incident, stage and language by the AI (our model,
              the external one when it can't; placeholders kept and checked), else the built-in ones - then filled in per
              customer: their name, their services, the area, times in local time, the ETA, their ticket, the credit.
              SMS is kept to one segment.
  - delivery  a failed WhatsApp falls back to SMS (and SMS to email) once; a provider error is retried 3 times.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crm_core import notification_channels as channels
from app.models.comms import CmContact, CmContactAccount, CmTicketDetail
from app.models.crm import Party
from app.models.svcops import CLOSED_STATUSES, SoImpact, SoNotification, SoOutage, SoPreference
from app.models.tenant import Tenant
from app.timeutils import utcnow

SMS_LIMIT = 160
RETRIES = 3
URGENT = {"started", "update", "reminder", "extended"}
_FAST = ["whatsapp", "sms", "email"]
_PHONE_CHANNELS = {"sms", "whatsapp"}

TEMPLATES: dict[str, dict[str, str]] = {
    "advance": {
        "subject": "Planned maintenance on {when}: your {service_word} may be interrupted",
        "email": ("Dear {name},\n\nWe will be carrying out planned maintenance on our network in {area} from {start} to {end}.\n\n"
                  "{summary}\n\nAffected: {services}\n\nYou don't need to do anything. We're sorry for any inconvenience."
                  "{portal_line}{ticket_line}\n\n{company}"),
        "whatsapp": ("Hi {name}, {company} here. Planned maintenance in {area} from {start} to {end} may interrupt your {service_word}. "
                     "No action is needed.{ticket_short}"),
        "sms": "{company}: planned maintenance in {area} {start}-{end_time} may interrupt your {service_word}. No action needed.",
    },
    "reminder": {
        "subject": "Reminder: planned maintenance starts {start}",
        "email": "Dear {name},\n\nA reminder that our planned maintenance in {area} starts at {start} and should finish by {end}.\n\n{company}",
        "whatsapp": "Hi {name}, reminder from {company}: maintenance in {area} starts {start}, finishing by {end_time}. Your {service_word} may drop during it.",
        "sms": "{company}: reminder - maintenance in {area} starts {start}, ends by {end_time}.",
    },
    "started": {
        "subject": "We're working on a {service_word} outage in {area}",
        "email": ("Dear {name},\n\n{summary}\n\nAffected: {services}\n{eta_line}\n\nWe'll let you know as soon as it is fixed - there's "
                  "no need to call us.{portal_line}{ticket_line}\n\n{company}"),
        "whatsapp": ("Hi {name}, {company} here. There's a {service_word} outage in {area} affecting your service. Our engineers are on it"
                     "{eta_clause}. We'll message you when it's fixed - no need to call.{ticket_short}"),
        "sms": "{company}: {service_word} outage in {area}. Engineers are on it{eta_clause}. We'll text when fixed.",
    },
    "update": {
        "subject": "Update on the {service_word} outage in {area}",
        "email": "Dear {name},\n\nAn update on the outage affecting your {service_word}: {update}\n{eta_line}\n\nThank you for your patience.\n\n{company}",
        "whatsapp": "Hi {name}, update from {company} on the outage in {area}: {update}{eta_clause_dot}",
        "sms": "{company} update: {update}{eta_clause_dot}",
    },
    "extended": {
        "subject": "The maintenance in {area} is taking longer than planned",
        "email": "Dear {name},\n\nOur maintenance in {area} is taking longer than planned. We now expect to finish by {eta}.\nWe're sorry for the extra disruption.\n\n{company}",
        "whatsapp": "Hi {name}, the maintenance in {area} is running late - we now expect to finish by {eta}. Sorry for the disruption. - {company}",
        "sms": "{company}: maintenance in {area} is running late, now expected done by {eta_time}. Sorry.",
    },
    "resolved": {
        "subject": "Your {service_word} is back to normal{subject_ticket}",
        "email": ("Dear {name},\n\nGood news - the {issue_word} affecting your {service_word} in {area} is fixed{fixed_at} and everything should be "
                  "working normally again.{down_for_line}\n\nAffected: {services}{closed_line}\n\nIf anything still isn't working, restart your "
                  "equipment first. Still not right? {reopen_line}{credit_line}\n\nThank you for your patience.\n\n{company}"),
        "whatsapp": ("Hi {name}, good news - the {issue_word} in {area} is fixed and your {service_word} should be working again.{closed_short} "
                     "Not working? Restart your equipment, or reply here and we'll reopen it.{credit_short} - {company}"),
        "sms": "{company}: the {issue_word} in {area} is fixed - your {service_word} should work now.{closed_sms} Still down? Reply or call us.",
    },
    "cancelled": {
        "subject": "Planned maintenance on {when} is cancelled",
        "email": "Dear {name},\n\nThe planned maintenance in {area} on {start} has been cancelled - your service won't be interrupted.\n\n{company}",
        "whatsapp": "Hi {name}, the maintenance planned in {area} on {start} is cancelled - your service won't be interrupted. - {company}",
        "sms": "{company}: the maintenance in {area} on {start} is cancelled. No interruption.",
    },
}
PLACEHOLDERS = re.compile(r"\{(\w+)\}")
_SERVICE_WORD = {"mobile": "mobile service", "broadband": "broadband", "voice": "phone line", "tv": "TV service"}


def _j(text: str | None, default: Any) -> Any:
    try:
        return json.loads(text) if text else default
    except ValueError:
        return default


def _list(text: str | None) -> list[str]:
    return [p.strip() for p in (text or "").split(",") if p.strip()]


def _hhmm(value: str, default: str) -> dt.time:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(value or default))
    m = m or re.fullmatch(r"(\d{1,2}):(\d{2})", default)
    return dt.time(int(m.group(1)) % 24, int(m.group(2)) % 60)


# ================================================================== who and how


def preference(db: Session, tenant_id: int, party_id: int) -> SoPreference | None:
    return db.query(SoPreference).filter(SoPreference.tenant_id == tenant_id, SoPreference.party_id == party_id).first()


def save_preference(db: Session, tenant_id: int, party_id: int, data: dict[str, Any]) -> dict[str, Any]:
    party = db.get(Party, party_id)
    if party is None or party.tenant_id != tenant_id:
        raise ValueError("Customer not found")
    row = preference(db, tenant_id, party_id)
    if row is None:
        row = SoPreference(tenant_id=tenant_id, party_id=party_id)
        db.add(row)
    for key in ("channels", "opted_out"):
        if key in data:
            value = data[key] if isinstance(data[key], str) else ",".join(data[key] or [])
            words = [w for w in _list(value.lower()) if w in ("email", "sms", "whatsapp", "all")]
            setattr(row, key, ",".join(dict.fromkeys(words)))
    for key in ("quiet_start", "quiet_end"):
        if key in data:
            v = str(data[key] or "").strip()
            if v and not re.fullmatch(r"\d{1,2}:\d{2}", v):
                raise ValueError("Quiet hours are HH:MM")
            setattr(row, key, v)
    if "language" in data:
        row.language = str(data["language"] or "").strip().lower()[:10]
    db.flush()
    return preference_out(row)


def preference_out(row: SoPreference | None) -> dict[str, Any]:
    if row is None:
        return {"channels": [], "opted_out": [], "quiet_start": "", "quiet_end": "", "language": ""}
    return {"channels": _list(row.channels), "opted_out": _list(row.opted_out), "quiet_start": row.quiet_start, "quiet_end": row.quiet_end,
            "language": row.language}


def recipients(db: Session, tenant_id: int, party: Party, segment: str) -> list[dict[str, Any]]:
    """Whom to tell at a customer: a consumer - themselves; a business - its primary and technical contacts (up to 3)."""
    links = (db.query(CmContactAccount).filter(CmContactAccount.tenant_id == tenant_id, CmContactAccount.party_id == party.id)
             .order_by(CmContactAccount.is_primary.desc(), CmContactAccount.id).all())
    business = segment.upper().startswith("B2B")
    out: list[dict[str, Any]] = []
    for link in links:
        c = db.get(CmContact, link.contact_id)
        if c is None or not c.active:
            continue
        if business and not (link.is_primary or re.search(r"tech|it|primary|operations|admin", link.role or "", re.I)) and out:
            continue
        out.append({"contact_id": c.id, "name": " ".join(x for x in (c.first_name, c.last_name) if x).strip() or party.name,
                    "first": c.first_name or (c.last_name if not business else ""), "email": c.email, "phone": c.phone,
                    "preferred": {"phone": "sms"}.get(c.preferred_channel or "", c.preferred_channel or "")})
        if len(out) >= (3 if business else 1):
            break
    if not out or not any(r["email"] or r["phone"] for r in out):
        first = party.name.split()[0] if party.party_type == "individual" and party.name else ""
        out = [{"contact_id": None, "name": party.name, "first": first, "email": party.email or "", "phone": party.phone or "", "preferred": ""}]
    elif party.email or party.phone:
        # the account's own details fill what the contact lacks
        r = out[0]
        r["email"] = r["email"] or party.email or ""
        r["phone"] = r["phone"] or party.phone or ""
    return out


def choose_channels(stage: str, outage: SoOutage, impact: SoImpact, person: dict[str, Any], pref: SoPreference | None, s: dict[str, Any],
                    used_before: list[str]) -> list[tuple[str, str]]:
    """The channel(s) for this person and moment, each with why."""
    reach = {"email": channels.valid_email(person.get("email")), "sms": bool(channels.e164(person.get("phone"))),
             "whatsapp": bool(channels.e164(person.get("phone")))}
    opted = set(_list(pref.opted_out if pref else ""))
    if "all" in opted:
        return []
    allowed = [c for c in ("email", "sms", "whatsapp") if reach[c] and s["channels"].get(c, True) and c not in opted]
    if not allowed:
        return []
    kinds = set(_list((impact.service_types or outage.service_types or "").lower()))
    mobile_down = "mobile" in kinds and outage.kind == "unplanned" and outage.status not in CLOSED_STATUSES
    fixed_down = bool(kinds - {"mobile"}) and outage.kind == "unplanned"
    reasons: dict[str, str] = {}
    if stage == "advance":
        order, reasons["email"] = ["email", "whatsapp", "sms"], "planned work ahead - email gives the details to keep"
    elif stage in ("resolved", "cancelled") and used_before:
        order = list(dict.fromkeys([*used_before, *_FAST]))
        reasons[used_before[0]] = "the all-clear goes where the first message went"
    else:
        order = list(_FAST)
        reasons["whatsapp"] = reasons["sms"] = "urgent - reaches the phone straight away"
    if mobile_down and stage in URGENT:
        order = ["email", *[c for c in order if c != "email"]]
        reasons["email"] = "the mobile network is what is down - SMS / WhatsApp may not arrive"
    elif fixed_down and stage in URGENT:
        reasons.setdefault("sms", "home broadband is down - the phone still gets it")
        reasons.setdefault("whatsapp", "home broadband is down - mobile data still gets it")
    preferred = [*_list(pref.channels if pref else ""), *([person["preferred"]] if person.get("preferred") else [])]
    if preferred and not (mobile_down and stage in URGENT):
        order = list(dict.fromkeys([*[p for p in preferred if p in order], *order]))
        reasons[order[0]] = "the customer's preferred channel"
    picked = [c for c in order if c in allowed]
    business = (impact.segment or "").upper().startswith("B2B")
    many = 2 if business and stage in ("started", "advance", "resolved", "extended") else 1
    out = picked[:many]
    if business and many == 2 and "email" in picked and "email" not in out:
        out = [out[0], "email"]
    return [(c, reasons.get(c, "can be reached there") + (" + email for the business's record" if business and c == "email" and len(out) > 1 and c != out[0] else ""))
            for c in out]


def send_time(stage: str, outage: SoOutage, impact: SoImpact, pref: SoPreference | None, s: dict[str, Any], now: dt.datetime) -> tuple[dt.datetime, str]:
    """Now, or the end of the customer's quiet hours."""
    from app.crm_core.svcops_service import offset_of

    business = (impact.segment or "").upper().startswith("B2B")
    if stage in ("started", "update") and outage.kind == "unplanned" and business and s.get("urgent_ignores_quiet"):
        return now, ""
    start = _hhmm(pref.quiet_start if pref and pref.quiet_start else s.get("quiet_start"), "21:00")
    end = _hhmm(pref.quiet_end if pref and pref.quiet_end else s.get("quiet_end"), "08:00")
    if start == end:
        return now, ""
    offset = offset_of(s)
    local = now + offset
    t = local.time()
    quiet = (start <= t or t < end) if start > end else (start <= t < end)
    if not quiet:
        return now, ""
    morning = dt.datetime.combine(local.date() if t < end else local.date() + dt.timedelta(days=1), end)
    return morning - offset, f"held for quiet hours until {end.strftime('%H:%M')}"


# ================================================================== words


def _tenant_name(db: Session, tenant_id: int) -> str:
    t = db.get(Tenant, tenant_id)
    return (t.display_name or t.name) if t else "Your provider"


def compose(db: Session, tenant_id: int, outage: SoOutage, stage: str, language: str = "en") -> dict[str, str]:
    """The stage's texts with placeholders - the tenant's own, else the AI's (composed once and kept on the incident),
    else the built-in ones."""
    from app.crm_core import llm
    from app.crm_core.svcops_service import settings

    s = settings(db, tenant_id)
    base = dict(TEMPLATES.get(stage, TEMPLATES["update"]))
    own = (s.get("templates") or {}).get(stage) or {}
    base.update({k: v for k, v in own.items() if k in base and isinstance(v, str) and v.strip()})
    if own and language == "en":
        return base
    cache = _j(outage.messages_json, {})
    key = f"{stage}:{language}:{outage.eta.isoformat() if outage.eta else ''}:{len(cache.get('update_note', ''))}"
    if key in cache.get("composed", {}):
        return cache["composed"][key]
    if not s.get("use_ai"):
        return base
    allowed = set(PLACEHOLDERS.findall(" ".join(TEMPLATES["started"].values()) + " " + " ".join(base.values())))
    system = ("You write customer messages for a telecom operator about network incidents and planned maintenance. Rewrite the "
              "message templates you get for this specific incident so they read naturally - warm, calm, short, specific, no jargon, "
              "no blame, never promise what isn't given. Keep EVERY {placeholder} you use exactly as written (they are filled in per "
              "customer later) and add no new ones. The sms must stay under 150 characters before filling in. "
              f"Write in the language with code '{language}'. Answer JSON: {{\"subject\", \"email\", \"whatsapp\", \"sms\"}}.")
    facts = {"stage": stage, "kind": outage.kind, "what_customers_notice": outage.customer_summary, "cause_for_customers": outage.cause if outage.kind == "planned" else "",
             "templates": base, "placeholders_available": sorted(allowed)}

    def usable(a: dict[str, Any]) -> bool:
        if not all(isinstance(a.get(k), str) and a[k].strip() for k in ("subject", "email", "whatsapp", "sms")):
            return False
        used = set(PLACEHOLDERS.findall(" ".join(a[k] for k in ("subject", "email", "whatsapp", "sms"))))
        return used <= allowed and "{name}" in a["email"] and len(a["sms"]) <= 170

    try:
        with llm.budget(25):
            answer, target = llm.chat_json_smart(db, tenant_id, system, json.dumps(facts), check=usable, max_tokens=900)
        texts = {k: answer[k].strip() for k in ("subject", "email", "whatsapp", "sms")}
        texts["_by"] = target.label
    except Exception:  # noqa: BLE001 - LlmUnavailable or anything else: the built-in words
        return base
    cache.setdefault("composed", {})[key] = texts
    outage.messages_json = json.dumps(cache)
    return texts


class _Blank(dict):
    def __missing__(self, key: str) -> str:
        return ""


def fill(text: str, ctx: dict[str, Any]) -> str:
    out = text.format_map(_Blank(ctx))
    out = re.sub(r"[ \t]+([,.!])", r"\1", out)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def context(db: Session, tenant_id: int, outage: SoOutage, impact: SoImpact, person: dict[str, Any], stage: str) -> dict[str, Any]:
    from app.config import get_settings
    from app.crm_core.svcops_service import _label, fmt_local, offset_of, settings
    from app.models.inventory import InvItem

    s = settings(db, tenant_id)
    offset = offset_of(s)
    services = [x.get("label") for x in _j(impact.services_json, []) if x.get("label")]
    kind = (impact.service_types or outage.service_types or "").split(",")[0].strip()
    root = db.get(InvItem, outage.root_item_id) if outage.root_item_id else None
    area = (outage.region.split(",")[0].strip() if outage.region else "") or (root.name if root and root.name else _label(root)) or "your area"
    ticket = ""
    if impact.ticket_id:
        d = db.query(CmTicketDetail).filter(CmTicketDetail.ticket_id == impact.ticket_id).first()
        ticket = d.ticket_number if d else f"TT-{impact.ticket_id:06d}"
    eta = fmt_local(s, outage.eta)
    eta_time = (outage.eta + offset).strftime("%H:%M") if outage.eta else ""
    end_time = (outage.ends_at + offset).strftime("%H:%M") if outage.ends_at else ""
    portal = get_settings().customer_portal_url
    credit = impact.credit_due and stage == "resolved"
    update = _j(outage.messages_json, {}).get("update_note") or (f"we now expect service back by {eta}" if eta else "our engineers are still working on it")
    # the all-clear: when it was fixed, how long it was down, the customer's ticket closed with it - and how to get it reopened
    ticket_closed = False
    if impact.ticket_id:
        from app.models.assurance import TroubleTicket

        t = db.get(TroubleTicket, impact.ticket_id)
        ticket_closed = t is not None and t.status in ("resolved", "closed")
    start = outage.detected_at or outage.starts_at
    down = ""
    if outage.resolved_at and start and outage.kind == "unplanned":
        mins = max(1, int((outage.resolved_at - start).total_seconds() // 60))
        down = f"{mins // 60} h {mins % 60:02d} min" if mins >= 60 else f"{mins} min"
    support = s.get("support_phone") or ""
    reopen = (f"Reply to this message{f' or call {support}' if support else ''} and we'll reopen your ticket {ticket} straight away."
              if ticket else f"Reply to this message{f' or call {support}' if support else ''} and we'll look into it straight away.")
    return {
        "name": person.get("first") or person.get("name") or "there", "company": _tenant_name(db, tenant_id), "area": area,
        "services": ", ".join(services[:3]) or _SERVICE_WORD.get(kind, "your service"),
        "service_word": _SERVICE_WORD.get(kind, "service"), "issue_word": "maintenance" if outage.kind == "planned" else "outage",
        "summary": outage.customer_summary, "start": fmt_local(s, outage.starts_at), "end": fmt_local(s, outage.ends_at), "end_time": end_time,
        "when": fmt_local(s, outage.starts_at).split(",")[0], "eta": eta, "eta_time": eta_time,
        "eta_line": f"We expect it to be fixed by {eta}." if eta and outage.kind == "unplanned" else "",
        "eta_clause": f" and expect it fixed by {eta_time}" if eta_time and outage.kind == "unplanned" else "",
        "eta_clause_dot": f" Expected fix: {eta_time}." if eta_time else "", "update": update.rstrip("."),
        "ticket": ticket, "ticket_line": f"\n\nYour reference: {ticket}." if ticket else "", "ticket_short": f" Ref {ticket}." if ticket else "",
        "portal_line": f"\n\nCheck the status any time: {portal}" if portal else "",
        "credit_line": "\n\nBecause this took longer than it should have, we'll apply a service credit to your next bill." if credit else "",
        "credit_short": " A service credit will be on your next bill." if credit else "",
        "number": outage.number, "support_phone": support,
        "fixed_at": f" (at {fmt_local(s, outage.resolved_at)})" if outage.resolved_at and stage == "resolved" else "",
        "down_for_line": f" Your service was affected for about {down}." if down else "",
        "closed_line": f"\nYour ticket {ticket} is now closed." if ticket_closed else "",
        "closed_short": f" Ticket {ticket} is closed." if ticket_closed else "",
        "closed_sms": f" Ticket {ticket} closed." if ticket_closed else "",
        "subject_ticket": f" - ticket {ticket} closed" if ticket_closed else "",
        "reopen_line": reopen,
    }


def render(texts: dict[str, str], channel: str, ctx: dict[str, Any]) -> tuple[str, str]:
    subject = fill(texts.get("subject", ""), ctx)
    body = fill(texts.get(channel) or texts.get("sms", ""), ctx)
    if channel == "sms" and len(body) > SMS_LIMIT:
        # one segment: drop the optional parts, then cut at a word
        short = fill(texts.get("sms", ""), {**ctx, "area": ctx["area"].split("(")[0].strip()[:30], "services": ""})
        body = short if len(short) <= SMS_LIMIT else short[: SMS_LIMIT - 1].rsplit(" ", 1)[0] + "…"
    return subject[:300], body


# ================================================================== planning


def _used_channels(db: Session, impact: SoImpact) -> list[str]:
    rows = (db.query(SoNotification.channel).filter(SoNotification.impact_id == impact.id, SoNotification.status.in_(("sent", "simulated")))
            .order_by(SoNotification.id).all())
    return list(dict.fromkeys(c for (c,) in rows))


def plan(db: Session, tenant_id: int, outage: SoOutage, stage: str, by: str = "", force: bool = False, preview: bool = False,
         party_ids: list[int] | None = None, channel_only: str = "") -> dict[str, Any]:
    """The messages a stage sends (queued / scheduled) - or, with preview, what they would be."""
    from app.crm_core.svcops_service import fmt_local, note, settings

    s = settings(db, tenant_id)
    if not preview and not force:
        if not outage.auto_notify:
            return {"queued": 0, "skipped": "automatic notifications are off for this incident"}
        if not s.get("auto_notify") or not s["notify_stages"].get(stage, True):
            return {"queued": 0, "skipped": f"automatic '{stage}' notifications are switched off (Settings)"}
    now = utcnow()
    q = db.query(SoImpact).filter(SoImpact.outage_id == outage.id, SoImpact.active.is_(True))
    if party_ids:
        q = q.filter(SoImpact.party_id.in_(party_ids))
    impacts = q.order_by(SoImpact.priority.desc(), SoImpact.id).all()
    counts: dict[str, int] = {"queued": 0, "scheduled": 0, "opted_out": 0, "unreachable": 0, "throttled": 0, "already": 0}
    by_channel: dict[str, int] = {}
    samples: list[dict[str, Any]] = []
    texts_by_lang: dict[str, dict[str, str]] = {}
    gap = dt.timedelta(minutes=int(s.get("update_gap_minutes") or 0))
    for impact in impacts:
        told = _list(impact.stages)
        if stage in told and stage not in ("update", "extended") and not force:
            counts["already"] += 1
            continue
        if stage == "update" and impact.last_notified_at and now - impact.last_notified_at < gap and not force:
            counts["throttled"] += 1
            continue
        if impact.messages >= int(s.get("max_messages") or 99) and stage not in ("resolved", "cancelled") and not force:
            counts["throttled"] += 1
            continue
        if stage in ("resolved", "cancelled") and not told and outage.kind == "planned" and stage == "cancelled":
            counts["already"] += 1  # never told of the work - nothing to cancel
            continue
        party = db.get(Party, impact.party_id)
        if party is None:
            continue
        pref = preference(db, tenant_id, party.id)
        if pref is not None and "all" in _list(pref.opted_out):
            counts["opted_out"] += 1
            continue
        language = (pref.language if pref and pref.language else "en")
        texts = texts_by_lang.get(language) or texts_by_lang.setdefault(language, compose(db, tenant_id, outage, stage, language))
        used = _used_channels(db, impact)
        when, held = send_time(stage, outage, impact, pref, s, now)
        sent_any = False
        for person in recipients(db, tenant_id, party, impact.segment):
            picks = choose_channels(stage, outage, impact, person, pref, s, used)
            if channel_only:
                picks = [(c, "chosen by hand") for c in [channel_only] if (c in ("email",) and channels.valid_email(person.get("email")))
                         or (c in _PHONE_CHANNELS and channels.e164(person.get("phone")))]
            if not picks:
                continue
            ctx = context(db, tenant_id, outage, impact, person, stage)
            for channel, why in picks:
                subject, body = render(texts, channel, ctx)
                address = person["email"] if channel == "email" else channels.e164(person["phone"])
                sent_any = True
                by_channel[channel] = by_channel.get(channel, 0) + 1
                if preview:
                    if len(samples) < 6:
                        samples.append({"customer": impact.name, "to": person["name"], "channel": channel, "address": address, "subject": subject,
                                        "body": body, "why": why + (f"; {held}" if held else ""), "at": fmt_local(s, when)})
                    continue
                if stage == "update":
                    # a newer update replaces one still waiting
                    for old in db.query(SoNotification).filter(SoNotification.impact_id == impact.id, SoNotification.stage == "update",
                                                               SoNotification.channel == channel, SoNotification.status.in_(("queued", "scheduled"))):
                        old.status, old.detail = "skipped", "replaced by a newer update"
                row = SoNotification(tenant_id=tenant_id, outage_id=outage.id, impact_id=impact.id, party_id=party.id, contact_id=person["contact_id"],
                                     recipient=person["name"][:200], channel=channel, address=address[:200], stage=stage, language=language,
                                     subject=subject, body=body, why=(why + (f"; {held}" if held else ""))[:400],
                                     status="scheduled" if when > now else "queued", scheduled_for=when)
                db.add(row)
                counts["scheduled" if when > now else "queued"] += 1
        if not sent_any:
            counts["unreachable"] += 1
            continue
        if not preview:
            impact.stages = ",".join(dict.fromkeys([*told, stage]))
            impact.messages += 1
            impact.last_notified_at = now
    if preview:
        return {"stage": stage, "customers": len(impacts), "messages": sum(by_channel.values()), "by_channel": by_channel, **counts,
                "samples": samples, "composed_by": texts_by_lang.get("en", {}).get("_by", "templates")}
    outage.stages_sent = ",".join(dict.fromkeys([*_list(outage.stages_sent), stage]))
    total = counts["queued"] + counts["scheduled"]
    note(db, outage, "notification",
         f"'{stage}' messages: {total} to {len(impacts) - counts['already'] - counts['throttled'] - counts['opted_out'] - counts['unreachable']} customer(s) ("
         + ", ".join(f"{n} {c}" for c, n in sorted(by_channel.items())) + ")"
         + (f"; {counts['scheduled']} held for quiet hours" if counts["scheduled"] else "")
         + (f"; {counts['unreachable']} can't be reached (no email or mobile)" if counts["unreachable"] else "")
         + (f"; {counts['opted_out']} opted out" if counts["opted_out"] else "")
         + (f"; {counts['throttled']} held back (enough messages already)" if counts["throttled"] else ""), public=False, by=by or "Service Management")
    db.flush()
    return {"stage": stage, "by_channel": by_channel, **counts}


# ================================================================== sending


def _fallback(db: Session, row: SoNotification) -> SoNotification | None:
    """A message that couldn't go: once more on the next channel that reaches the same person."""
    order = {"whatsapp": "sms", "sms": "email"}
    nxt = order.get(row.channel)
    if not nxt or row.why.startswith("fallback"):
        return None
    party = db.get(Party, row.party_id) if row.party_id else None
    impact = db.get(SoImpact, row.impact_id) if row.impact_id else None
    outage = db.get(SoOutage, row.outage_id)
    if party is None or impact is None or outage is None:
        return None
    pref = preference(db, row.tenant_id, party.id)
    if nxt in _list(pref.opted_out if pref else ""):
        return None
    person = next((p for p in recipients(db, row.tenant_id, party, impact.segment) if p["contact_id"] == row.contact_id), None)
    if person is None:
        return None
    if nxt == "sms" and not channels.e164(person.get("phone")):
        nxt = "email"  # WhatsApp failed and there is no SMS number either - email, if there is one
    address = person["email"] if nxt == "email" else channels.e164(person["phone"])
    if not address or (nxt == "email" and not channels.valid_email(address)):
        return None
    if db.query(SoNotification.id).filter(SoNotification.impact_id == row.impact_id, SoNotification.stage == row.stage,
                                          SoNotification.channel == nxt).first():
        return None
    texts = compose(db, row.tenant_id, outage, row.stage, row.language)
    subject, body = render(texts, nxt, context(db, row.tenant_id, outage, impact, person, row.stage))
    new = SoNotification(tenant_id=row.tenant_id, outage_id=row.outage_id, impact_id=row.impact_id, party_id=row.party_id, contact_id=row.contact_id,
                         recipient=row.recipient, channel=nxt, address=address[:200], stage=row.stage, language=row.language, subject=subject, body=body,
                         why=f"fallback: {row.channel} failed ({row.detail[:120]})"[:400], status="queued", scheduled_for=utcnow())
    db.add(new)
    return new


def dispatch_due(db: Session, tenant_id: int, limit: int = 500) -> dict[str, int]:
    """Sends the messages whose time has come (one tenant). Committed by the caller."""
    from app.crm_core import comm_service

    now = utcnow()
    rows = (db.query(SoNotification).filter(SoNotification.tenant_id == tenant_id, SoNotification.status.in_(("queued", "scheduled")),
                                            SoNotification.scheduled_for <= now).order_by(SoNotification.scheduled_for, SoNotification.id).limit(limit).all())
    counts = {"sent": 0, "simulated": 0, "failed": 0, "skipped": 0, "retry": 0}
    for row in rows:
        outage = db.get(SoOutage, row.outage_id)
        if outage is not None and row.stage in URGENT and outage.status in CLOSED_STATUSES:
            row.status, row.detail = "skipped", f"superseded - {outage.number} was {outage.status} before this went"
            counts["skipped"] += 1
            continue
        if outage is not None and row.stage in ("advance", "reminder") and outage.status == "cancelled":
            row.status, row.detail = "skipped", "the maintenance was cancelled"
            counts["skipped"] += 1
            continue
        row.attempts += 1
        result = channels.send(row.channel, row.address, row.subject, row.body)
        row.provider, row.provider_ref, row.detail = result.provider, result.ref[:120], result.detail[:500]
        if result.status in ("sent", "simulated"):
            row.status, row.sent_at = result.status, now
            counts[result.status] += 1
            impact = db.get(SoImpact, row.impact_id) if row.impact_id else None
            if impact is not None and impact.ticket_id:
                d = db.query(CmTicketDetail).filter(CmTicketDetail.ticket_id == impact.ticket_id).first()
                if d is not None:
                    d.customer_notified_at = now
            continue
        if row.attempts < RETRIES and not re.search(r"not a phone number|not an email", result.detail):
            row.status, row.scheduled_for = "queued", now + dt.timedelta(minutes=5 * row.attempts)
            counts["retry"] += 1
            continue
        row.status = "failed"
        counts["failed"] += 1
        _fallback(db, row)
    db.flush()
    return counts


def summary(db: Session, outage: SoOutage) -> dict[str, Any]:
    rows = db.query(SoNotification.stage, SoNotification.channel, SoNotification.status, func.count(SoNotification.id)).filter(
        SoNotification.outage_id == outage.id).group_by(SoNotification.stage, SoNotification.channel, SoNotification.status).all()
    by_stage: dict[str, dict[str, int]] = {}
    by_status: dict[str, int] = {}
    by_channel: dict[str, int] = {}
    for stage, channel, status, n in rows:
        by_stage.setdefault(stage, {})
        by_stage[stage][status] = by_stage[stage].get(status, 0) + n
        by_status[status] = by_status.get(status, 0) + n
        by_channel[channel] = by_channel.get(channel, 0) + n
    recent = [notification_out(n) for n in db.query(SoNotification).filter(SoNotification.outage_id == outage.id)
              .order_by(SoNotification.id.desc()).limit(100)]
    return {"by_stage": by_stage, "by_status": by_status, "by_channel": by_channel, "recent": recent, "stages_sent": _list(outage.stages_sent)}


def notification_out(n: SoNotification) -> dict[str, Any]:
    return {"id": n.id, "outage_id": n.outage_id, "party_id": n.party_id, "recipient": n.recipient, "channel": n.channel, "address": n.address,
            "stage": n.stage, "language": n.language, "subject": n.subject, "body": n.body, "why": n.why, "status": n.status,
            "scheduled_for": n.scheduled_for, "sent_at": n.sent_at, "attempts": n.attempts, "provider": n.provider, "detail": n.detail}


def listing(db: Session, tenant_id: int, status: str = "", party_id: int | None = None, limit: int = 200) -> list[dict[str, Any]]:
    q = db.query(SoNotification).filter(SoNotification.tenant_id == tenant_id)
    if status:
        q = q.filter(SoNotification.status == status)
    if party_id:
        q = q.filter(SoNotification.party_id == party_id)
    return [notification_out(n) for n in q.order_by(SoNotification.id.desc()).limit(min(limit, 500))]
