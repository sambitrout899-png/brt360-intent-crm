"""Campaign management - campaign to lead, end to end.

A campaign (objective, B2B / B2C segment, channel, the offerings it promotes, budget, schedule, message) gets an
audience - picked from the customer base by a rule (segment, industry, region, prospects or customers) or added
as contacts (a bought list, an event's sign-ups) - is launched (its messages go out through the simulated
marketing gateway, recorded like every outside system) and records each response. A response becomes a lead in
the standard pathway: a contact who is not a party yet first becomes a PROSPECT (INT-15, the prospect page's own
rules), then the LEAD is generated for that prospect (INT-46: source "campaign", the campaign on the lead, the
offering they responded to, territory assignment) - so every campaign lead is in the normal lead-to-order journey.
Results: sent, opened, responded, leads, opportunities, won, revenue, cost per lead and ROI.
"""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

from sqlalchemy.orm import Session

from app.models.campaigns import CAMPAIGN_STATUSES, CHANNELS, MEMBER_STATUSES, Campaign, CampaignMember
from app.models.crm import Lead, Opportunity, Party, PartyProfile
from app.timeutils import utcnow

OBJECTIVES = ("acquisition", "upsell", "retention", "win_back", "awareness")
# what each status may move to
MOVES = {"draft": ("scheduled", "active", "cancelled"), "scheduled": ("active", "draft", "cancelled"), "active": ("paused", "completed", "cancelled"),
         "paused": ("active", "completed", "cancelled"), "completed": (), "cancelled": ()}


class CampaignError(ValueError):
    pass


def get(db: Session, tenant_id: int, campaign_id: int) -> Campaign:
    c = db.get(Campaign, campaign_id)
    if c is None or c.tenant_id != tenant_id:
        raise CampaignError("Campaign not found")
    return c


def _date(value: Any) -> dt.date | None:
    if value in (None, ""):
        return None
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError as exc:
        raise CampaignError(f"'{value}' is not a date (YYYY-MM-DD)") from exc


def save(db: Session, tenant_id: int, data: dict[str, Any], campaign_id: int | None = None) -> Campaign:
    c = get(db, tenant_id, campaign_id) if campaign_id else Campaign(tenant_id=tenant_id, status="draft")
    if c.status in ("completed", "cancelled"):
        raise CampaignError(f"The campaign is {c.status} - it can't be changed")
    if "name" in data or c.id is None:
        name = str(data.get("name") or "").strip()
        if not name:
            raise CampaignError("Give the campaign a name")
        c.name = name[:200]
    for key, allowed in (("objective", OBJECTIVES), ("channel", CHANNELS), ("segment", ("B2B", "B2C"))):
        if data.get(key) is not None:
            value = str(data[key]).strip()
            value = value.upper() if key == "segment" else value.lower()
            if value not in allowed:
                raise CampaignError(f"{key.title()} must be one of: {', '.join(allowed)}")
            setattr(c, key, value)
    for key in ("subject", "message", "region", "owner_name"):
        if data.get(key) is not None:
            setattr(c, key, str(data[key])[:300 if key == "subject" else 5000])
    for key in ("budget", "actual_cost"):
        if data.get(key) is not None:
            if float(data[key]) < 0:
                raise CampaignError(f"{key.replace('_', ' ').title()} can't be negative")
            setattr(c, key, float(data[key]))
    if data.get("target_leads") is not None:
        c.target_leads = max(0, int(data["target_leads"]))
    if data.get("offerings") is not None:
        names = data["offerings"] if isinstance(data["offerings"], list) else str(data["offerings"]).split(",")
        c.offerings = ", ".join(_known_offerings(db, tenant_id, [str(n).strip() for n in names if str(n).strip()]))
    if "start_date" in data:
        c.start_date = _date(data["start_date"])
    if "end_date" in data:
        c.end_date = _date(data["end_date"])
    if c.start_date and c.end_date and c.end_date < c.start_date:
        raise CampaignError("The campaign ends before it starts")
    if c.id is None:
        db.add(c)
    db.flush()
    return c


def _known_offerings(db: Session, tenant_id: int, names: list[str]) -> list[str]:
    from app.models.catalog import ProductOffering

    known = {o.name.lower(): o.name for o in db.query(ProductOffering).filter(ProductOffering.tenant_id == tenant_id)}
    out = []
    for n in names:
        if n.lower() not in known:
            raise CampaignError(f"There's no product called “{n}” in the catalog")
        out.append(known[n.lower()])
    return list(dict.fromkeys(out))


def offerings(c: Campaign) -> list[str]:
    return [n.strip() for n in (c.offerings or "").split(",") if n.strip()]


def move(db: Session, tenant_id: int, campaign_id: int, to: str) -> Campaign:
    """Schedule / launch / pause / resume / complete / cancel. Launching sends the message to everyone targeted."""
    c = get(db, tenant_id, campaign_id)
    if to not in CAMPAIGN_STATUSES:
        raise CampaignError(f"Status must be one of: {', '.join(CAMPAIGN_STATUSES)}")
    if to not in MOVES.get(c.status, ()):
        raise CampaignError(f"A {c.status} campaign can't become {to}")
    if to in ("scheduled", "active"):
        problems = launch_problems(db, c)
        if problems:
            raise CampaignError("Not ready to launch: " + "; ".join(problems))
    c.status = to
    if to == "active":
        c.start_date = c.start_date or dt.date.today()
        send(db, tenant_id, c)
    if to == "completed":
        c.end_date = c.end_date or dt.date.today()
    db.flush()
    return c


def launch_problems(db: Session, c: Campaign) -> list[str]:
    out = []
    if not members_query(db, c).count():
        out.append("add its audience")
    if c.channel not in ("event", "web", "social") and not (c.message or "").strip():
        out.append("write the message")
    if c.channel == "email" and not (c.subject or "").strip():
        out.append("give the email a subject")
    if c.end_date and c.end_date < dt.date.today():
        out.append("its end date has passed")
    return out


def members_query(db: Session, c: Campaign):
    return db.query(CampaignMember).filter(CampaignMember.campaign_id == c.id)


def _personalise(text: str, m: CampaignMember, c: Campaign) -> str:
    first = (m.name or "").split(" ")[0]
    return (text or "").replace("{{name}}", m.name or "").replace("{{first_name}}", first).replace("{{company}}", m.company or m.name or "") \
        .replace("{{offer}}", ", ".join(offerings(c)))


def send(db: Session, tenant_id: int, c: Campaign) -> int:
    """The message to everyone still only targeted - through the marketing gateway (simulated, in the Hub's log)."""
    from app.integration import stub_systems as stub

    now = utcnow()
    sent = 0
    for m in members_query(db, c).filter(CampaignMember.status == "targeted"):
        to = m.email if c.channel == "email" else m.phone
        if c.channel in ("email", "sms", "whatsapp") and not to:
            m.status, m.note = "bounced", f"No {'email address' if c.channel == 'email' else 'mobile number'}"
            continue
        if c.channel in ("email", "sms", "whatsapp"):
            stub.exchange("stub_marketing", "POST", f"/v1/messages/{c.channel}",
                          {"campaign": c.name, "to": to, "subject": _personalise(c.subject, m, c), "body": _personalise(c.message, m, c)[:2000]},
                          lambda r: stub.marketing_message(r), db=db, tenant_id=tenant_id, source=f"Campaign {c.name}", status=202)
        m.status, m.sent_at = "sent", now
        sent += 1
    db.flush()
    return sent


# ---------------------------------------------------------------- the audience


def add_contacts(db: Session, tenant_id: int, campaign_id: int, contacts: list[dict[str, Any]], send_now: bool = True) -> dict[str, int]:
    """Contacts as {name, company?, email?, phone?} - a known party (same email or phone) is linked; the same
    person twice in a campaign is added once."""
    from app.crm_core import contact_format

    c = get(db, tenant_id, campaign_id)
    if c.status in ("completed", "cancelled"):
        raise CampaignError(f"The campaign is {c.status}")
    have = {(m.email.lower(), m.phone) for m in members_query(db, c)}
    added = skipped = 0
    for raw in contacts:
        name = str(raw.get("name") or "").strip()
        email = str(raw.get("email") or "").strip()
        phone = str(raw.get("phone") or "").strip()
        if not name or not (email or phone):
            skipped += 1
            continue
        if email and contact_format.email_problem(email):
            skipped += 1
            continue
        if (email.lower(), phone) in have:
            skipped += 1
            continue
        party = _known_party(db, tenant_id, email, phone)
        db.add(CampaignMember(tenant_id=tenant_id, campaign_id=c.id, party_id=party.id if party else None, name=name[:200],
                              company=str(raw.get("company") or "")[:200], email=email[:200], phone=phone[:50],
                              status="targeted"))
        have.add((email.lower(), phone))
        added += 1
    db.flush()
    if c.status == "active" and send_now:
        send(db, tenant_id, c)  # joined a running campaign: they get the message now
    return {"added": added, "skipped": skipped}


def _known_party(db: Session, tenant_id: int, email: str, phone: str) -> Party | None:
    q = db.query(Party).filter(Party.tenant_id == tenant_id)
    if email:
        found = q.filter(Party.email.ilike(email)).first()
        if found:
            return found
    if phone:
        return q.filter(Party.phone == phone).first()
    return None


def build_audience(db: Session, tenant_id: int, campaign_id: int, rule: dict[str, Any]) -> dict[str, int]:
    """The audience from the customer base: {segment, status: prospect|account|any, industry, region, limit}."""
    from app.crm_core import page_service

    c = get(db, tenant_id, campaign_id)
    q = db.query(Party).outerjoin(PartyProfile, PartyProfile.party_id == Party.id).filter(Party.tenant_id == tenant_id)
    segment = (rule.get("segment") or c.segment or "").upper()
    if segment in ("B2B", "B2C"):
        q = q.filter(PartyProfile.segment == segment)
    if rule.get("status") in ("prospect", "account"):
        q = q.filter(PartyProfile.account_status == rule["status"])
    if rule.get("industry"):
        q = q.filter(PartyProfile.industry.ilike(str(rule["industry"])))
    region = str(rule.get("region") or "").strip().lower()
    limit = max(1, min(int(rule.get("limit") or 500), 5000))
    contacts = []
    for p in q.order_by(Party.id).limit(limit * 3 if region else limit):
        if region:
            values = page_service.record_values(db, tenant_id, "party", p)
            if region not in " ".join(str(values.get(k) or "") for k in ("region", "state", "city")).lower():
                continue
        contacts.append({"name": p.name, "email": p.email or "", "phone": p.phone or "",
                         "company": p.name if segment == "B2B" else ""})
        if len(contacts) >= limit:
            break
    c.audience_rule = json.dumps({k: v for k, v in rule.items() if v not in (None, "")})
    return add_contacts(db, tenant_id, campaign_id, contacts)


# ---------------------------------------------------------------- responses become leads


def track(db: Session, tenant_id: int, member_id: int, event: str) -> CampaignMember:
    """An opened / clicked / opted-out / bounced signal from the channel."""
    m = _member(db, tenant_id, member_id)
    if event not in ("opened", "clicked", "opted_out", "bounced"):
        raise CampaignError("Event must be opened, clicked, opted_out or bounced")
    order = MEMBER_STATUSES.index
    if event in ("opted_out", "bounced") or order(event) > order(m.status):
        if m.status not in ("lead", "converted"):
            m.status = event
    db.flush()
    return m


def _member(db: Session, tenant_id: int, member_id: int) -> CampaignMember:
    m = db.get(CampaignMember, member_id)
    if m is None or m.tenant_id != tenant_id:
        raise CampaignError("Campaign member not found")
    return m


def _run(db: Session, tenant_id: int, code: str, entities: dict[str, Any], user_id: int | None) -> dict[str, Any]:
    """An intent's own steps (as a flow runs them) - the same rules as when a person does it, in this transaction."""
    from app import capabilities
    from app.data_intelligence import audit

    log = audit.start_execution(db, tenant_id, f"[campaign] {code}", channel="agent")
    out: dict[str, Any] = {}
    for step in capabilities.step_builder(code)(db, tenant_id, log.id, {**entities, "_actor_role": "admin", "_actor_user_id": user_id}):
        out.update(step.action() or {})
    audit.complete(log, "executed")
    return out


def respond(db: Session, tenant_id: int, campaign_id: int, data: dict[str, Any], user_id: int | None = None) -> dict[str, Any]:
    """A response to the campaign - from a member (member_id) or a new contact (name + email / phone, e.g. a web
    form) - becomes a lead: a prospect first when the contact is not a party yet (INT-15), then the lead for it
    (INT-46). An existing customer's response is a lead on that customer (upsell)."""
    c = get(db, tenant_id, campaign_id)
    if c.status not in ("active", "paused"):
        raise CampaignError(f"The campaign is {c.status} - responses are taken while it runs")
    if data.get("member_id"):
        m = _member(db, tenant_id, int(data["member_id"]))
        if m.campaign_id != c.id:
            raise CampaignError("That member is in another campaign")
    else:
        added = add_contacts(db, tenant_id, c.id, [data], send_now=False)  # they answered already - no message to send
        m = members_query(db, c).order_by(CampaignMember.id.desc()).first() if added["added"] else \
            next((x for x in members_query(db, c) if (data.get("email") and x.email.lower() == str(data["email"]).lower())
                  or (data.get("phone") and x.phone == data["phone"])), None)
        if m is None:
            raise CampaignError("A response needs a name and an email or phone")
    if m.status == "opted_out":
        raise CampaignError(f"{m.name} opted out of this campaign")
    if m.lead_id:
        return {"member": member_out(m), "lead_id": m.lead_id, "party_id": m.party_id, "prospect_created": False, "already": True}
    interest = str(data.get("interest") or "").strip() or (offerings(c)[0] if offerings(c) else "")
    created = False
    if m.party_id is None:
        name = (m.company or m.name) if c.segment == "B2B" else m.name
        details: dict[str, Any] = {}
        if c.segment == "B2B" and m.company:
            details["contact_name"] = m.name
        made = _run(db, tenant_id, "INT-15", {"name": name, "email": m.email or None, "phone": m.phone or None, "segment": c.segment,
                                              **({"details": details} if details else {})}, user_id)
        m.party_id, created = made["party_id"], True
    party = db.get(Party, m.party_id)
    region = str(data.get("region") or c.region or "").strip() or None
    lead = _run(db, tenant_id, "INT-46", {"party_id": party.id, "source": "campaign", "region": region,
                                          "products": [interest] if interest else [],
                                          "details": {"campaign": c.name, **({"requirement_summary": str(data["note"])[:2000]} if data.get("note") else {})}},
                user_id)
    m.lead_id, m.status, m.responded_at, m.interest = lead["lead_id"], "lead", utcnow(), interest[:200]
    if data.get("note"):
        m.note = str(data["note"])[:2000]
    db.flush()
    return {"member": member_out(m), "lead_id": lead["lead_id"], "party_id": party.id, "prospect_created": created, "already": False}


# ---------------------------------------------------------------- results


def results(db: Session, c: Campaign) -> dict[str, Any]:
    members = members_query(db, c).all()
    count = lambda *states: sum(1 for m in members if m.status in states)  # noqa: E731
    reached = sum(1 for m in members if m.sent_at is not None)  # the message reached them (a web-form walk-in never got one)
    lead_ids = [m.lead_id for m in members if m.lead_id]
    opps = db.query(Opportunity).filter(Opportunity.lead_id.in_(lead_ids)).all() if lead_ids else []
    # the orders the campaign's leads became - their monthly value is the campaign's revenue
    from app.models.crm import Quote
    from app.models.orders import Order

    opp_ids = [o.id for o in opps]
    orders = (db.query(Order).join(Quote, Quote.id == Order.quote_id).filter(Quote.opportunity_id.in_(opp_ids)).all()) if opp_ids else []
    revenue = sum(float(o.monthly_price or 0) for o in orders)
    leads = len(lead_ids)
    cost = c.actual_cost or 0.0
    return {"audience": len(members), "reached": reached, "opened": count("opened", "clicked", "responded", "lead", "converted"),
            "responded": count("responded", "lead", "converted"), "leads": leads, "opportunities": len(opps), "orders": len(orders),
            "won": sum(1 for o in opps if getattr(o.stage, "value", o.stage) == "won") or len({o.quote_id for o in orders}),
            "opted_out": count("opted_out"), "bounced": count("bounced"), "revenue": round(revenue, 2),
            "response_rate": round(100 * leads / reached, 1) if reached else 0.0,
            "conversion_rate": round(100 * len(opps) / leads, 1) if leads else 0.0,
            "cost_per_lead": round(cost / leads, 2) if leads and cost else None,
            "roi_pct": round(100 * (revenue * 12 - cost) / cost, 1) if cost else None,  # a year of the monthly revenue against the cost
            "target_pct": round(100 * leads / c.target_leads) if c.target_leads else None}


def campaign_out(db: Session, c: Campaign, full: bool = False) -> dict[str, Any]:
    out = {"id": c.id, "brt_id": getattr(c, "brt_id", None), "name": c.name, "objective": c.objective, "segment": c.segment, "channel": c.channel,
           "status": c.status, "start_date": c.start_date.isoformat() if c.start_date else None,
           "end_date": c.end_date.isoformat() if c.end_date else None, "budget": c.budget, "actual_cost": c.actual_cost,
           "target_leads": c.target_leads, "offerings": offerings(c), "subject": c.subject, "message": c.message, "region": c.region,
           "owner_name": c.owner_name, "moves": list(MOVES.get(c.status, ())), "results": results(db, c)}
    if full:
        out["members"] = [member_out(m) for m in members_query(db, c).order_by(CampaignMember.id)]
        out["launch_problems"] = launch_problems(db, c) if c.status in ("draft", "scheduled") else []
        out["audience_rule"] = json.loads(c.audience_rule or "{}")
    return out


def member_out(m: CampaignMember) -> dict[str, Any]:
    return {"id": m.id, "name": m.name, "company": m.company, "email": m.email, "phone": m.phone, "status": m.status, "party_id": m.party_id,
            "lead_id": m.lead_id, "interest": m.interest, "note": m.note,
            "sent_at": m.sent_at.isoformat() if m.sent_at else None, "responded_at": m.responded_at.isoformat() if m.responded_at else None}


def lead_campaign(db: Session, lead: Lead) -> dict[str, Any] | None:
    """The campaign a lead came from - shown on the lead."""
    m = db.query(CampaignMember).filter(CampaignMember.lead_id == lead.id).first()
    if m is None:
        return None
    c = db.get(Campaign, m.campaign_id)
    return {"id": c.id, "name": c.name, "channel": c.channel} if c else None
