"""The CSR desk: a customer gets in touch (phone, chat, email, walk-in) and the CSR

  1. finds them - by name, email, phone, BRT ID, mobile number (MSISDN) or order number - business or consumer;
  2. opens an interaction (channel, reason, who is calling) and verifies the caller: an ID check through the
     identity provider (INT-13), or security questions answered (noted); account-changing actions wait for it;
  3. sees what matters for the call - open tickets and orders, balance, lines, the last interactions - and the
     actions that fit the customer's segment and services (raise a ticket, explain a bill, take a payment, change
     a plan, swap a SIM ...), each run through its own intent and logged on the interaction;
  4. wraps up with an outcome code and notes - the customer's contact history.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models.crm import Party, PartyProfile
from app.models.csr import CHANNELS, REASONS, WRAP_CODES, CsrInteraction
from app.timeutils import utcnow

# what a CSR may do for a customer - (code, label, needs a verified caller, who it fits[, preset values]).
# A service is always acted on through its asset (INT-107 on the picked asset: Modify / Suspend / Resume /
# Disconnect / Move - each a new asset-based order); an order is only tracked, and revised or followed on from there.
ACTIONS: list[tuple] = [
    ("INT-10", "Raise a ticket", False, "all"),
    ("INT-90", "Explain a bill", False, "all"),
    ("INT-71", "Track an order (revise / follow-on)", False, "all"),
    ("INT-131", "Check balance & usage", False, "mobile"),
    ("INT-85", "Take a payment", True, "all"),
    ("INT-86", "Bill adjustment", True, "all"),
    ("INT-87", "Payment arrangement", True, "all"),
    ("INT-89", "Duplicate bill", False, "all"),
    ("INT-107", "Modify the service", True, "service", {"asset_operation": "modify"}),
    ("INT-107", "Suspend the service", True, "service", {"asset_operation": "suspend"}),
    ("INT-107", "Resume the service", True, "service", {"asset_operation": "resume"}),
    ("INT-107", "Disconnect the service", True, "service", {"asset_operation": "disconnect"}),
    ("INT-107", "Move the service", True, "fixed", {"asset_operation": "relocate"}),
    ("INT-29", "Update details", True, "all"),
    ("INT-73", "Add a contact", True, "B2B"),
    ("INT-46", "New requirement (lead)", False, "B2B"),
    ("INT-104", "New order", True, "B2C"),
    ("INT-11", "Diagnose a fault", False, "fixed"),
    ("INT-12", "Book a technician", True, "fixed"),
    ("INT-113", "Service history", False, "fixed"),
    ("INT-129", "Recharge", False, "mobile"),
    ("INT-142", "Change plan", True, "mobile"),
    ("INT-137", "Swap SIM", True, "mobile"),
    ("INT-139", "Bar / unbar a line", True, "mobile"),
    ("INT-140", "Roaming on / off", True, "mobile"),
    ("INT-97", "Satisfaction survey", False, "all"),
]
SENSITIVE = {a[0] for a in ACTIONS if a[2]}
# how the desk lays the actions out: one tile each, in groups a CSR scans by what the caller wants - label -> (group, icon)
GROUPS = ("Billing & payments", "Service & plan", "Faults & tickets", "Orders", "Account")
ACTION_LOOK: dict[str, tuple[str, str]] = {
    "Raise a ticket": ("Faults & tickets", "🎫"), "Diagnose a fault": ("Faults & tickets", "🩺"), "Book a technician": ("Faults & tickets", "🧰"),
    "Service history": ("Faults & tickets", "📜"), "Explain a bill": ("Billing & payments", "🧾"), "Take a payment": ("Billing & payments", "💳"),
    "Bill adjustment": ("Billing & payments", "↩️"), "Payment arrangement": ("Billing & payments", "📅"), "Duplicate bill": ("Billing & payments", "📄"),
    "Recharge": ("Billing & payments", "⚡"), "Check balance & usage": ("Billing & payments", "📊"),
    "Modify the service": ("Service & plan", "🛠️"), "Suspend the service": ("Service & plan", "⏸️"), "Resume the service": ("Service & plan", "▶️"),
    "Disconnect the service": ("Service & plan", "⛔"), "Move the service": ("Service & plan", "🚚"), "Change plan": ("Service & plan", "🔁"),
    "Swap SIM": ("Service & plan", "📶"), "Bar / unbar a line": ("Service & plan", "🚫"), "Roaming on / off": ("Service & plan", "✈️"),
    "Track an order (revise / follow-on)": ("Orders", "📦"), "New order": ("Orders", "🛒"), "New requirement (lead)": ("Orders", "💡"),
    "Update details": ("Account", "✏️"), "Add a contact": ("Account", "👥"), "Satisfaction survey": ("Account", "⭐"),
}
# the record each action is done on - the desk puts the action on that record's card (a service, a bill, a ticket);
# the rest are for the customer as a whole
ON_OBJECT: dict[str, str] = {
    **{label: "service" for label in ("Modify the service", "Suspend the service", "Resume the service", "Disconnect the service",
                                       "Move the service", "Diagnose a fault", "Book a technician", "Service history", "Change plan",
                                       "Swap SIM", "Bar / unbar a line", "Roaming on / off", "Recharge", "Check balance & usage")},
    **{label: "bill" for label in ("Explain a bill", "Take a payment", "Bill adjustment", "Payment arrangement", "Duplicate bill")},
    "Track an order (revise / follow-on)": "order",
}


class CsrError(ValueError):
    pass


def find(db: Session, tenant_id: int, q: str, limit: int = 20) -> list[dict[str, Any]]:
    """Customers matching what the caller gave - each with what it matched on."""
    text = (q or "").strip()
    if len(text) < 2:
        return []
    found: dict[int, str] = {}
    digits = "".join(c for c in text if c.isdigit())
    like = f"%{text}%"
    base = db.query(Party).filter(Party.tenant_id == tenant_id)
    exact = base.filter(getattr(Party, "brt_id") == text.upper()).first() if hasattr(Party, "brt_id") else None
    if exact:
        found[exact.id] = "BRT ID"
    for p in base.filter(Party.email.ilike(text)).limit(limit):
        found.setdefault(p.id, "email")
    if len(digits) >= 6:
        for p in base.filter(Party.phone.ilike(f"%{digits[-10:]}%")).limit(limit):
            found.setdefault(p.id, "phone")
        from app.models.mobile import MbLine

        for line in db.query(MbLine).filter(MbLine.tenant_id == tenant_id, MbLine.msisdn.ilike(f"%{digits[-10:]}%")).limit(limit):
            found.setdefault(line.party_id, f"mobile number {line.msisdn}")
    if len(text) >= 4:
        # a fixed line / broadband / fixed wireless service by its service ID or circuit
        from app.models.accounts import ServiceAccount
        from app.models.fulfillment import Asset
        from app.models.orders import BillingAccount

        hits = (db.query(Asset.identifier, ServiceAccount.party_id, BillingAccount.party_id)
                .join(ServiceAccount, Asset.service_account_id == ServiceAccount.id)
                .join(BillingAccount, ServiceAccount.billing_account_id == BillingAccount.id)
                .filter(Asset.tenant_id == tenant_id, Asset.superseded_by_asset_id.is_(None), Asset.identifier.ilike(f"%{text}%")).limit(limit))
        for identifier, sa_party, ba_party in hits:
            if sa_party or ba_party:
                found.setdefault(sa_party or ba_party, f"service {identifier}")
    if text.upper().startswith(("ORD", "SO-", "#")) or text.isdigit():
        from app.models.order_mgmt import OmOrderDetail
        from app.models.orders import Order

        number = text.lstrip("#")
        detail = db.query(OmOrderDetail).filter(OmOrderDetail.order_number == number).first() if hasattr(OmOrderDetail, "order_number") else None
        order = db.get(Order, detail.order_id) if detail else (db.get(Order, int(number)) if number.isdigit() else None)
        if order is not None and order.tenant_id == tenant_id:
            found.setdefault(order.party_id, f"order {number}")
    for p in base.filter(or_(Party.name.ilike(like), Party.email.ilike(like))).order_by(Party.name).limit(limit):
        found.setdefault(p.id, "name")
    parties = {p.id: p for p in base.filter(Party.id.in_(list(found)[:limit]))} if found else {}
    return [{**_brief(parties[i]), "matched_on": why} for i, why in found.items() if i in parties][:limit]


def _brief(p: Party) -> dict[str, Any]:
    profile: PartyProfile | None = p.profile
    return {"id": p.id, "brt_id": getattr(p, "brt_id", None), "name": p.name, "email": p.email, "phone": p.phone,
            "segment": profile.segment if profile else None, "status": profile.account_status if profile else None}


def _party(db: Session, tenant_id: int, party_id: int) -> Party:
    p = db.get(Party, party_id)
    if p is None or p.tenant_id != tenant_id:
        raise CsrError("Customer not found")
    return p


def context(db: Session, tenant_id: int, party_id: int) -> dict[str, Any]:
    """What the CSR needs on screen for the call."""
    from app.models.assurance import TroubleTicket
    from app.models.identity import IdentityVerification
    from app.models.mobile import MbLine
    from app.models.orders import Order

    p = _party(db, tenant_id, party_id)
    brief = _brief(p)
    tickets = [{"id": t.id, "status": t.status, "priority": t.priority, "category": t.category, "description": (t.description or "")[:160]}
               for t in db.query(TroubleTicket).filter(TroubleTicket.tenant_id == tenant_id, TroubleTicket.party_id == p.id,
                                                       TroubleTicket.status.notin_(("closed", "resolved"))).order_by(TroubleTicket.id.desc()).limit(10)]
    orders = [{"id": o.id, "status": o.status.value if hasattr(o.status, "value") else str(o.status), "monthly_price": o.monthly_price,
               "at": o.created_at.isoformat(timespec="seconds") if getattr(o, "created_at", None) else None}
              for o in db.query(Order).filter(Order.tenant_id == tenant_id, Order.party_id == p.id).order_by(Order.id.desc()).limit(10)]
    for t, row in zip(tickets, db.query(TroubleTicket).filter(TroubleTicket.id.in_([t["id"] for t in tickets])).order_by(TroubleTicket.id.desc())):
        t["at"] = row.created_at.isoformat(timespec="seconds") if getattr(row, "created_at", None) else None
    lines = [{"id": m.id, "msisdn": m.msisdn, "status": m.status, "plan": m.plan or "", "asset_id": m.asset_id}
             for m in db.query(MbLine).filter(MbLine.tenant_id == tenant_id, MbLine.party_id == p.id).limit(20)]
    services = []
    try:
        from app.crm_core import fs_service

        from app.crm_core import abo_service

        on_lines = {m["asset_id"] for m in lines if m["asset_id"]}
        # every service the customer has - fixed line / broadband / fixed wireless and mobile alike, each marked,
        # with the asset-based order still in progress on it (no other change starts until it is done)
        services = [{"id": a.id, "label": fs_service.asset_label(db, a), "status": a.status.value if hasattr(a.status, "value") else str(a.status),
                     "kind": "mobile" if a.id in on_lines or fs_service.is_mobile_asset(db, tenant_id, a) else "fixed",
                     "in_progress": abo_service.in_flight(db, tenant_id, a)}
                    for a in fs_service.assets_of_party(db, tenant_id, p.id)][:20]
    except Exception:  # noqa: BLE001 - no services yet
        services = []
    last_check = (db.query(IdentityVerification).filter(IdentityVerification.party_id == p.id).order_by(IdentityVerification.id.desc()).first())
    balance, invoices, payments = None, [], []
    try:
        from app.crm_core import comm_billing

        s = comm_billing.summary(db, tenant_id, p.id)
        balance = s.get("balance")
        invoices = [{"number": i["invoice_number"], "total": i["total"], "balance_due": i["balance_due"], "status": i["status"],
                     "due_date": str(i["due_date"] or "")} for i in s.get("invoices", [])[:12]]
        payments = [{"amount": x["amount"], "method": x["method"], "at": str(x["received_at"] or "")[:10], "status": x["status"]}
                    for x in (s.get("payments") or [])[:3]]
    except Exception:  # noqa: BLE001 - no billing yet
        balance = None
    fits = ({"all", brief["segment"] or "B2B"} | ({"mobile"} if lines or any(s["kind"] == "mobile" for s in services) else set())
            | ({"fixed"} if any(s["kind"] == "fixed" for s in services) else set())
            | ({"service"} if services else set()))
    actions = [{"code": a[0], "label": a[1], "needs_verified": a[2], "preset": a[4] if len(a) > 4 else {},
                "group": ACTION_LOOK.get(a[1], ("Account", "•"))[0], "icon": ACTION_LOOK.get(a[1], ("Account", "•"))[1],
                "reason": reason_for(a[1]), "on": ON_OBJECT.get(a[1], ""), "fits": a[3]}
               for a in ACTIONS if a[3] in fits]
    history = [interaction_out(i) for i in db.query(CsrInteraction).filter(CsrInteraction.tenant_id == tenant_id, CsrInteraction.party_id == p.id)
               .order_by(CsrInteraction.id.desc()).limit(10)]
    # the network incidents and maintenance the caller is affected by - most calls during an outage are about it
    from app.crm_core import svcops_service

    outages = svcops_service.customer_outages(db, tenant_id, p.id)
    identity = ({"status": last_check.status.value, "at": last_check.created_at.isoformat(timespec="seconds"), "provider": last_check.provider_name,
                 "id_type": last_check.id_type, "last4": last_check.id_last4, "detail": last_check.detail} if last_check else None)
    out = {"customer": {**brief, "since": p.created_at.isoformat(timespec="seconds") if getattr(p, "created_at", None) else None},
           "open_tickets": tickets, "orders": orders, "lines": lines, "balance": balance, "outages": outages,
           "services": services, "invoices": invoices, "identity": identity, "actions": actions, "history": history, "groups": list(GROUPS)}
    out["payments"] = payments
    out["verify_facts"] = verify_facts(db, tenant_id, p, out)
    out["insights"] = insights(db, tenant_id, p, out)
    out["suggestions"] = suggestions(out)
    out["timeline"] = timeline(out)
    return out


# the call's reason, read from the first thing the CSR does for the caller (the CSR can still change it)
REASON_OF_GROUP = {"Billing & payments": "billing", "Service & plan": "change_service", "Faults & tickets": "technical",
                   "Orders": "order_status", "Account": "general"}
REASON_OF_LABEL = {"Take a payment": "payment", "Recharge": "payment", "Payment arrangement": "payment", "Move the service": "relocation",
                   "Disconnect the service": "cancellation", "Swap SIM": "sim_or_number", "New order": "new_service",
                   "New requirement (lead)": "new_service"}


def reason_for(label: str) -> str:
    return REASON_OF_LABEL.get(label) or REASON_OF_GROUP.get(ACTION_LOOK.get(label, ("Account", ""))[0], "general")


def verify_facts(db: Session, tenant_id: int, p: Party, ctx: dict[str, Any]) -> list[dict[str, str]]:
    """What the caller should be able to answer, with the answer on record - the CSR compares instead of looking it up.
    Only questions there is an answer for are offered."""
    try:
        from app.crm_core import custom_field_service

        extra = custom_field_service.get_values(db, tenant_id, "party", p.id) or {}
    except Exception:  # noqa: BLE001 - no custom fields
        extra = {}
    address = ", ".join(str(extra[k]) for k in ("address_line1", "address_line2", "city", "postal_code") if extra.get(k))
    bill = (ctx.get("invoices") or [None])[0]
    pay = (ctx.get("payments") or [None])[0]
    facts = [
        ("Date of birth", str(extra.get("date_of_birth") or "")),
        ("Registered address", address),
        ("Last bill amount", f"₹{round(float(bill['total'] or 0)):,} ({bill['number']})" if bill else ""),
        ("Last payment", f"₹{round(float(pay['amount'] or 0)):,} on {pay['at']}" if pay else ""),
        ("Registered e-mail", p.email or ""),
        ("Registered phone", p.phone or ""),
        ("Account / BRT ID", str(getattr(p, "brt_id", "") or "")),
        ("Contact name", str(extra.get("contact_name") or "")),
    ]
    return [{"question": q, "answer": a} for q, a in facts if a]


def insights(db: Session, tenant_id: int, p: Party, ctx: dict[str, Any]) -> dict[str, Any]:
    """The few things that change how the call is handled: how long they have been a customer, what they pay a month,
    whether they keep calling (a repeat caller is an unhappy one) and how their last contacts ended."""
    import datetime as dt

    now = utcnow()
    recent = [h for h in ctx.get("history") or [] if h.get("started_at")]

    def age(h: dict[str, Any]) -> float:
        try:
            return (now - dt.datetime.fromisoformat(h["started_at"]).replace(tzinfo=now.tzinfo)).total_seconds() / 86400
        except ValueError:
            return 999

    week = [h for h in recent if age(h) <= 7]
    month = [h for h in recent if age(h) <= 30]
    unhappy = [h for h in month if h.get("wrap_code") in ("escalated", "complaint", "callback", "follow_up") or h.get("reason") == "complaint"]
    live = [o for o in ctx.get("orders") or [] if not any(w in str(o["status"]).lower() for w in ("cancel", "terminat", "reject"))]
    created = getattr(p, "created_at", None)
    months = max(0, (now.year - created.year) * 12 + now.month - created.month) if created else None
    overdue = sum(float(i["balance_due"] or 0) for i in ctx.get("invoices") or []
                  if float(i.get("balance_due") or 0) > 0 and i.get("due_date") and i["due_date"] < now.date().isoformat())
    mood = "at_risk" if len(week) >= 2 or unhappy or overdue > 0 and len(month) >= 2 else "steady"
    flags: list[str] = []
    if len(week) >= 2:
        flags.append(f"Repeat caller - {len(week)} contacts in 7 days")
    if unhappy:
        flags.append(f"{len(unhappy)} unresolved / escalated contact{'s' if len(unhappy) > 1 else ''} this month")
    if overdue > 0:
        flags.append(f"₹{round(overdue):,} overdue")
    return {"tenure_months": months, "monthly_spend": round(sum(float(o.get("monthly_price") or 0) for o in live), 2),
            "contacts_30d": len(month), "contacts_7d": len(week), "overdue": round(overdue, 2), "mood": mood, "flags": flags,
            "last_contact": recent[0] if recent else None}


def update(db: Session, tenant_id: int, interaction_id: int, channel: str | None = None, reason: str | None = None,
           caller_name: str | None = None) -> CsrInteraction:
    """Corrects how / why / who on a call still open."""
    i = _open(db, tenant_id, interaction_id)
    if channel is not None:
        if channel not in CHANNELS:
            raise CsrError(f"Channel must be one of: {', '.join(CHANNELS)}")
        i.channel = channel
    if reason is not None:
        if reason not in REASONS:
            raise CsrError(f"Reason must be one of: {', '.join(REASONS)}")
        i.reason = reason
    if caller_name is not None:
        i.caller_name = caller_name[:200]
    db.flush()
    return i


def suggestions(ctx: dict[str, Any]) -> list[dict[str, Any]]:
    """What this caller most likely rang about - read from their own data, most telling first: an outage they are in, a
    bill that is due, an open ticket, a change still in progress on a service, a mobile line that is barred. Each names the
    action that deals with it (only those the desk offers this customer) and why it is suggested."""
    have = {(a["code"], a["label"]) for a in ctx["actions"]}
    out: list[dict[str, Any]] = []

    def add(code: str, label: str, why: str, tone: str = "sky", **extra: Any) -> None:
        if (code, label) in have and not any(s["label"] == label for s in out):
            out.append({"code": code, "label": label, "why": why, "tone": tone, **extra})

    for o in ctx.get("outages") or []:
        if o.get("kind") == "planned":
            add("INT-10", "Raise a ticket", f"Planned maintenance {o.get('number')} affects them - {o.get('starts_local', '')} to {o.get('ends_local', '')}", "sky")
        else:
            eta = f" - expected back {o['eta_local']}" if o.get("eta_local") else ""
            add("INT-10", "Raise a ticket", f"They are in network outage {o.get('number')}{eta}. Tell them, and link a ticket", "amber")
    due = [i for i in ctx.get("invoices") or [] if float(i.get("balance_due") or 0) > 0]
    if due:
        total = sum(float(i["balance_due"]) for i in due)
        add("INT-85", "Take a payment", f"₹{round(total):,} due on {len(due)} bill{'s' if len(due) > 1 else ''}"
            + (f" - the oldest due {due[-1]['due_date']}" if due[-1].get("due_date") else ""), "amber")
        add("INT-90", "Explain a bill", f"Latest bill {due[0]['number']} - ₹{round(float(due[0]['total'])):,}", "sky")
    if ctx.get("open_tickets"):
        t = ctx["open_tickets"][0]
        out.append({"code": "", "label": f"Update ticket #{t['id']}", "why": f"Open · {t.get('priority', '')} · {(t.get('description') or '')[:70]}",
                    "tone": "violet", "ticket_id": t["id"]})
    for s in ctx.get("services") or []:
        busy = s.get("in_progress")
        if busy:
            add("INT-71", "Track an order (revise / follow-on)", f"Order #{busy['order_id']} ({busy['action']}) is still in progress on {s['label']}",
                "violet", order_id=busy["order_id"])
            break
    for line in ctx.get("lines") or []:
        if str(line.get("status")) in ("barred", "suspended"):
            add("INT-139", "Bar / unbar a line", f"Line {line['msisdn']} is {line['status']}", "amber")
            break
    if not ctx.get("identity") or ctx["identity"]["status"] != "verified":
        out.append({"code": "INT-13", "label": "Verify their identity", "why": "No passed ID check on record", "tone": "slate"})
    return out[:5]


def timeline(ctx: dict[str, Any]) -> list[dict[str, Any]]:
    """Everything on the customer, newest first, in one stream: contacts, tickets, orders, bills."""
    items: list[dict[str, Any]] = []
    for h in ctx.get("history") or []:
        items.append({"at": h["started_at"], "kind": "contact", "icon": {"phone": "📞", "chat": "💬", "email": "✉️", "walk_in": "🚶"}.get(h["channel"], "🗨️"),
                      "title": f"{h['channel'].replace('_', ' ').capitalize()} · {h['reason'].replace('_', ' ')}",
                      "detail": (h["wrap_code"] or "open").replace("_", " ") + (f" · {len(h['actions'])} action(s)" if h["actions"] else "")})
    for t in ctx.get("open_tickets") or []:
        items.append({"at": t.get("at"), "kind": "ticket", "icon": "🎫", "title": f"Ticket #{t['id']} · {t.get('priority', '')}",
                      "detail": (t.get("description") or "")[:90], "ticket_id": t["id"]})
    for o in ctx.get("orders") or []:
        items.append({"at": o.get("at"), "kind": "order", "icon": "📦", "title": f"Order #{o['id']}", "detail": str(o["status"]).replace("_", " "),
                      "order_id": o["id"]})
    for i in ctx.get("invoices") or []:
        items.append({"at": i.get("due_date") or None, "kind": "bill", "icon": "🧾", "title": f"Bill {i['number']}",
                      "detail": f"₹{round(float(i['total'] or 0)):,} · " + (f"₹{round(float(i['balance_due'])):,} due" if float(i["balance_due"] or 0) > 0 else str(i["status"]))})
    return sorted(items, key=lambda x: x["at"] or "", reverse=True)[:25]


def start(db: Session, tenant_id: int, user_id: int | None, party_id: int, channel: str = "phone", reason: str = "general",
          caller_name: str = "") -> CsrInteraction:
    _party(db, tenant_id, party_id)
    if channel not in CHANNELS:
        raise CsrError(f"Channel must be one of: {', '.join(CHANNELS)}")
    if reason not in REASONS:
        raise CsrError(f"Reason must be one of: {', '.join(REASONS)}")
    i = CsrInteraction(tenant_id=tenant_id, party_id=party_id, user_id=user_id, channel=channel, reason=reason, caller_name=caller_name[:200])
    db.add(i)
    db.flush()
    return i


def open_interaction(db: Session, tenant_id: int, user_id: int | None, party_id: int) -> dict[str, Any] | None:
    """The user's interaction with this customer that is still open (today's) - None when there is none."""
    import datetime as dt

    row = (db.query(CsrInteraction).filter(CsrInteraction.tenant_id == tenant_id, CsrInteraction.party_id == party_id,
                                           CsrInteraction.user_id == user_id, CsrInteraction.status == "open",
                                           CsrInteraction.started_at >= utcnow() - dt.timedelta(hours=12))
           .order_by(CsrInteraction.id.desc()).first())
    return interaction_out(row) if row is not None else None


def get(db: Session, tenant_id: int, interaction_id: int) -> CsrInteraction:
    i = db.get(CsrInteraction, interaction_id)
    if i is None or i.tenant_id != tenant_id:
        raise CsrError("Interaction not found")
    return i


def verify(db: Session, tenant_id: int, interaction_id: int, method: str, verification_id: int | None = None, note: str = "") -> CsrInteraction:
    """The caller is who they say: an ID check that passed (INT-13's verification), or security questions answered."""
    from app.models.identity import IdentityVerification

    i = _open(db, tenant_id, interaction_id)
    if method == "id_check":
        # the check named, else the customer's latest one made during this interaction
        v = db.get(IdentityVerification, verification_id) if verification_id else (
            db.query(IdentityVerification).filter(IdentityVerification.party_id == i.party_id, IdentityVerification.created_at >= i.started_at)
            .order_by(IdentityVerification.id.desc()).first())
        if v is None or v.party_id != i.party_id:
            raise CsrError("Run the ID check for this customer first")
        if v.status.value not in ("verified", "approved", "passed"):
            raise CsrError(f"The ID check is {v.status.value} - the caller is not verified")
        i.verification_note = f"ID check {v.id} passed"
    elif method == "security_questions":
        if len(note.strip()) < 3:
            raise CsrError("Note which questions the caller answered")
        i.verification_note = f"Security questions: {note.strip()[:250]}"
    else:
        raise CsrError("Verify by id_check or security_questions")
    i.verified = True
    db.flush()
    return i


def _open(db: Session, tenant_id: int, interaction_id: int) -> CsrInteraction:
    i = get(db, tenant_id, interaction_id)
    if i.status != "open":
        raise CsrError("This interaction is wrapped up")
    return i


def record_action(db: Session, tenant_id: int, interaction_id: int, code: str, result: dict[str, Any] | None = None,
                  label: str = "") -> CsrInteraction:
    """An action the CSR ran for the caller - one that changes the account needs a verified caller."""
    i = _open(db, tenant_id, interaction_id)
    labels = [a[1] for a in ACTIONS if a[0] == code]
    label = label if label in labels else (labels[0] if labels else code)
    if code in SENSITIVE and not i.verified:
        raise CsrError(f"Verify the caller before “{label}”")
    done = json.loads(i.actions_json or "[]")
    ids = {k: v for k, v in (result or {}).items() if k.endswith("_id") and isinstance(v, int)}
    done.append({"code": code, "label": label, "at": utcnow().isoformat(timespec="seconds"), **({"result": ids} if ids else {})})
    i.actions_json = json.dumps(done)
    db.flush()
    return i


def wrap(db: Session, tenant_id: int, interaction_id: int, wrap_code: str, notes: str = "") -> CsrInteraction:
    i = _open(db, tenant_id, interaction_id)
    if wrap_code not in WRAP_CODES:
        raise CsrError(f"Outcome must be one of: {', '.join(WRAP_CODES)}")
    if wrap_code == "ticket_raised" and not any(a["code"] == "INT-10" for a in json.loads(i.actions_json or "[]")):
        raise CsrError("No ticket was raised in this interaction")
    i.wrap_code, i.status, i.ended_at = wrap_code, "closed", utcnow()
    if notes.strip():
        i.notes = (i.notes + "\n" if i.notes else "") + notes.strip()[:4000]
    db.flush()
    return i


def note(db: Session, tenant_id: int, interaction_id: int, text: str) -> CsrInteraction:
    i = _open(db, tenant_id, interaction_id)
    i.notes = (i.notes + "\n" if i.notes else "") + text.strip()[:4000]
    db.flush()
    return i


def interaction_out(i: CsrInteraction) -> dict[str, Any]:
    secs = int((i.ended_at - i.started_at).total_seconds()) if i.ended_at and i.started_at else None
    return {"id": i.id, "party_id": i.party_id, "channel": i.channel, "reason": i.reason, "caller_name": i.caller_name, "verified": i.verified,
            "verification_note": i.verification_note, "notes": i.notes, "actions": json.loads(i.actions_json or "[]"), "status": i.status,
            "wrap_code": i.wrap_code, "started_at": i.started_at.isoformat(timespec="seconds") if i.started_at else None,
            "ended_at": i.ended_at.isoformat(timespec="seconds") if i.ended_at else None, "handle_seconds": secs}
