"""Look-up actions explained in plain words - what an agent reads out to the customer.

An action that only reads (a line's balance and usage, an order's progress) returns its data; on its own the
result panel said no more than "done". Here the tenant's AI model writes a headline and a few points from that
data - told never to invent a figure - and when no model answers, the points are written from the data by rules.
The bill explanation (INT-90) does the same in crm_core/comm_billing.bill_story.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

# what each look-up is about - the AI is told this; the rules writer is picked by code
TOPICS = {
    "INT-131": "a mobile line's balance, credit limit, remaining allowances (voice minutes, SMS, data in MB), packs, "
               "barrings, roaming and recent usage",
    "INT-71": "where a customer's order is: its status, the steps done and still to do, and anything holding it up",
}
_DROP = {"state_entries", "plan_profile", "history", "iccid", "imsi", "group_head_id", "partner_id", "order_item_id", "asset_id", "line_id"}


def _money(x: Any) -> str:
    return f"₹{float(x or 0):,.2f}"


def _qty(kind: str, n: float) -> str:
    if kind == "data":
        return f"{n / 1024:,.1f} GB" if n >= 1024 else f"{n:,.0f} MB"
    return f"{n:,.0f} {'min' if kind == 'voice' else 'SMS'}"


def _line_story(r: dict[str, Any]) -> dict[str, Any]:
    status = r.get("status") or "unknown"
    head = f"{r.get('msisdn')} on {r.get('plan') or 'its plan'} ({r.get('payment_type') or '-'}) is {status}"
    if r.get("payment_type") == "postpaid":
        limit = float(r.get("credit_limit") or 0)
        head += f" - {_money(r.get('cycle_spend'))} spent this cycle" + (f" of a {_money(limit)} limit." if limit else ".")
    else:
        head += f" - balance {_money(r.get('balance'))}" + (f", valid until {str(r['valid_until'])[:10]}." if r.get("valid_until") else ".")
    points = []
    left = r.get("remaining") or {}
    granted: dict[str, float] = {}
    for p in r.get("packs") or []:
        for k, v in (p.get("granted") or {}).items():
            granted[k] = granted.get(k, 0) + float(v or 0)
    have = [f"{_qty(k, float(left[k]))} of {_qty(k, granted[k])}" if granted.get(k) else _qty(k, float(left[k]))
            for k in ("data", "voice", "sms") if k in left]
    if have:
        points.append("Left to use: " + ", ".join(have) + ".")
    renew = next((p for p in r.get("packs") or [] if p.get("kind") == "plan" and p.get("valid_to")), None)
    if renew:
        points.append(f"The plan's allowances {'renew' if renew.get('auto_renew') else 'end'} on {str(renew['valid_to'])[:10]}.")
    extra = [p["name"] for p in r.get("packs") or [] if p.get("kind") != "plan" and p.get("status") == "active"]
    if extra:
        points.append("Active packs: " + ", ".join(extra) + ".")
    usage = r.get("usage") or []
    if usage:
        by: dict[str, float] = {}
        for u in usage:
            by[u["event_type"]] = by.get(u["event_type"], 0) + float(u.get("quantity") or 0)
        charged = sum(float(u.get("amount") or 0) for u in usage)
        points.append("Recent usage: " + ", ".join(_qty(k, v) for k, v in by.items())
                      + (f" - {_money(charged)} charged beyond the plan." if charged >= 0.01 else " - all within the plan, nothing charged extra."))
        if any(u.get("international") for u in usage):
            points.append("Some of it was international.")
    else:
        points.append("No usage recorded yet this cycle.")
    if r.get("payment_type") == "postpaid" and r.get("credit_limit"):
        pct = float(r.get("cycle_spend") or 0) / float(r["credit_limit"]) * 100
        if pct >= float(r.get("spend_alert_pct") or 80):
            points.append(f"Spend is at {pct:.0f}% of the credit limit - the customer may be barred when it is reached.")
    if r.get("barrings"):
        points.append("Barred: " + ", ".join(str(b).replace("_", " ") for b in r["barrings"]) + ".")
    if status != "active" and r.get("status_reason"):
        points.append(f"Reason it is {status}: {r['status_reason']}.")
    points.append("Roaming is on." if r.get("roaming") else "Roaming is off.")
    if float(r.get("advance_owed") or 0) > 0:
        points.append(f"{_money(r['advance_owed'])} of emergency credit is still owed.")
    return {"headline": head, "points": points, "by": "rules"}


_RULES = {"INT-131": _line_story}


def _compact(value: Any, depth: int = 0) -> Any:
    """The result without the bulky / internal parts - what the model is given."""
    if isinstance(value, dict):
        return {k: _compact(v, depth + 1) for k, v in value.items() if k not in _DROP and not k.endswith("_json")}
    if isinstance(value, list):
        return [_compact(v, depth + 1) for v in value[:25]]
    return value


def story(db: Session, tenant_id: int, code: str | None, label: str, result: dict[str, Any]) -> dict[str, Any] | None:
    """{headline, points, by} for a look-up action's result, or None for an action that isn't one."""
    if code not in TOPICS or not isinstance(result, dict):
        return None
    rules = _RULES.get(code)
    fallback = rules(result) if rules else (
        {"headline": str(result["summary"]), "points": [], "by": "rules"} if isinstance(result.get("summary"), str) and result["summary"] else None)
    from app.crm_core import llm

    target = llm.resolve(db, tenant_id)
    if target is None:
        return fallback
    system = (f"You explain the result of '{label}' to a contact-centre agent, who reads it out to the customer. It is about "
              f"{TOPICS[code]}. Use ONLY the data given - never invent numbers, dates, plans or services. Currency is Indian "
              "rupees (₹); data quantities are in MB (say GB above 1024 MB). Plain words, no internal codes or ids. Lead with what "
              "the customer most likely called about, then anything they should know or act on. "
              'Answer as JSON: {"headline": "<one sentence>", "points": ["<short sentence>", ... at most 6]}')
    try:
        with llm.budget(20):
            answer = llm.chat_json(target, system, json.dumps(_compact(result), default=str)[:12000], max_tokens=600)
    except llm.LlmUnavailable:
        return fallback
    headline = str(answer.get("headline") or "").strip()
    points = [str(p).strip() for p in answer.get("points") or [] if str(p).strip()][:6]
    return {"headline": headline, "points": points, "by": "ai"} if headline and points else fallback
