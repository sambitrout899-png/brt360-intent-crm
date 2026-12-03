"""Where a customer stands in the sales chain - what the agent's goal planner (orchestration/goal_planner.py) reads
before it decides which steps a request still needs.

    world(db, tenant_id, known, text) -> {"ids": {"party_id": 7, "lead_id": 12, ...},
                                          "states": {"lead": "qualified", "opportunity": "configured", ...},
                                          "names": {"party": "Acme Fibre", ...}}

Starting from what is known (the record on screen, ids the request gave, a customer named in it), the chain is read
both ways: up (an order's quote, its opportunity, its lead, the customer) and down (the customer's latest lead still
in play, that lead's opportunity, its latest live quote, the latest order). Records that are finished with - a rejected
lead, a lost opportunity, a cancelled or superseded quote - are not picked to carry on from.

Reached through the capability registry (crm.sales_world) - the agent's module does not read sales records itself.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.crm import Lead, Opportunity, Party, Quote

_DONE = {"lead": {"rejected"}, "opportunity": {"lost"}, "quote": {"cancelled", "rejected", "superseded"},
         "order": {"cancelled", "terminated", "rejected"}}
# words that never start or end a customer's name in a request
_STOP = {"a", "an", "the", "for", "to", "of", "on", "and", "with", "from", "by", "in", "at", "new", "create", "make", "add", "quote", "order",
         "lead", "opportunity", "sell", "customer", "prospect", "account", "please", "then", "it", "them", "their", "his", "her", "this",
         "that", "approve", "send", "proposal", "place", "generate", "configure", "check", "feasibility", "presales", "lines", "line",
         "users", "user", "plan", "bundle", "service", "services", "me", "my", "our", "is", "are", "be", "all", "any", "some", "months",
         "month", "discount", "price", "get", "give", "set", "up", "do", "run", "close", "win", "deal", "need", "needs", "want", "wants"}


def _state(obj: Any, attr: str) -> str | None:
    value = getattr(obj, attr, None)
    return getattr(value, "value", value) if value is not None else None


def find_party(db: Session, tenant_id: int, text: str) -> Party | None:
    """A customer named in the request - "Sell Fiber 800 to Acme Fibre" - only when the name points to one customer."""
    quoted = re.findall(r"[\"“']([^\"”']{2,80})[\"”']", text or "")
    words = re.findall(r"[A-Za-z0-9&.'-]+", text or "")
    spans: list[str] = list(quoted)
    for size in (4, 3, 2, 1):
        for i in range(0, len(words) - size + 1):
            chunk = words[i: i + size]
            if chunk[0].lower() in _STOP or chunk[-1].lower() in _STOP:
                continue
            if size == 1 and (len(chunk[0]) < 3 or not chunk[0][0].isupper()):
                continue
            spans.append(" ".join(chunk))
    for span in spans[:30]:
        name = span.strip(" .'")
        if not name:
            continue
        exact = db.query(Party).filter(Party.tenant_id == tenant_id, func.lower(Party.name) == name.lower()).limit(2).all()
        if len(exact) == 1:
            return exact[0]
        hits = db.query(Party).filter(Party.tenant_id == tenant_id, func.lower(Party.name).like(f"%{name.lower()}%")).limit(3).all()
        if len(hits) == 1 and len(name) >= 4:
            return hits[0]
    return None


def world(db: Session, tenant_id: int, known: dict[str, Any] | None = None, text: str = "") -> dict[str, Any]:
    """Orders are the telecom module's - an order id the request gave is kept as it is, not read here."""
    ids: dict[str, int] = {k: int(v) for k, v in (known or {}).items() if k.endswith("_id") and str(v).isdigit()}
    states: dict[str, str] = {}
    names: dict[str, str] = {}

    def own(model, key):
        obj = db.get(model, ids[key]) if ids.get(key) else None
        return obj if obj is not None and getattr(obj, "tenant_id", tenant_id) == tenant_id else None

    # up the chain from whatever is known
    quote = own(Quote, "quote_id")
    if quote is not None:
        ids.setdefault("opportunity_id", quote.opportunity_id)
    opp = own(Opportunity, "opportunity_id")
    if opp is not None:
        ids.setdefault("lead_id", opp.lead_id)
    lead = own(Lead, "lead_id")
    if lead is not None:
        ids.setdefault("party_id", lead.party_id)
    party = own(Party, "party_id")
    if party is None and text:
        party = find_party(db, tenant_id, text)
        if party is not None:
            ids["party_id"] = party.id
    if party is not None:
        names["party"] = party.name

    # down the chain: the latest record still in play at each level
    if lead is None and party is not None:
        lead = next((x for x in db.query(Lead).filter(Lead.tenant_id == tenant_id, Lead.party_id == party.id).order_by(Lead.id.desc()).limit(10)
                     if _state(x, "status") not in _DONE["lead"]), None)
        if lead is not None:
            ids["lead_id"] = lead.id
    if opp is None and lead is not None:
        opp = next((x for x in db.query(Opportunity).filter(Opportunity.tenant_id == tenant_id, Opportunity.lead_id == lead.id)
                    .order_by(Opportunity.id.desc()).limit(10) if _state(x, "stage") not in _DONE["opportunity"]), None)
        if opp is not None:
            ids["opportunity_id"] = opp.id
    if quote is None and opp is not None:
        quote = next((x for x in db.query(Quote).filter(Quote.opportunity_id == opp.id).order_by(Quote.id.desc()).limit(10)
                      if _state(x, "status") not in _DONE["quote"]), None)
        if quote is not None:
            ids["quote_id"] = quote.id

    for kind, obj, attr in (("lead", lead, "status"), ("opportunity", opp, "stage"), ("quote", quote, "status")):
        if obj is not None and _state(obj, attr):
            states[kind] = _state(obj, attr)
    if opp is not None:
        names["opportunity"] = opp.name or ""
        if opp.offering_name:
            names["offering_name"] = opp.offering_name
    return {"ids": ids, "states": states, "names": names}
