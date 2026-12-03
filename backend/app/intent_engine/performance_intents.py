"""Performance & Incentives intents (crm_core/performance_service.py does the work, orchestration/actions_performance.py
builds the steps). A module of its own - licence "performance_incentives" (app/licensing.py PERFORMANCE_INTENTS) - so a
tenant without it never sees them. What changes money runs as an intent: permissions, flows and the audit trail apply.

  INT-187 Compute the performance index - a scheme's period: every payee's KPIs, index, rank and draft statement
  INT-188 Dispute an incentive statement - within the dispute window, by the payee or an administrator
  INT-189 Approve an incentive statement - the next step of the scheme's maker-checker chain (or reject it)
  INT-190 Close the incentive period - frozen; every statement goes to approval
  INT-191 Pay out incentives - the approved statements of a closed period get their payout reference

Recognised by phrase rules that need "performance index" / "incentive" / "scorecard" / a statement number (INC-000012).
"""
from __future__ import annotations

import re
from typing import Any

CODES = ("INT-187", "INT-188", "INT-189", "INT-190", "INT-191")

SPECS: dict[str, tuple[str, str, str, str, str | None, list[str], list[str]]] = {
    "INT-187": ("Compute the performance index",
                "Reads every payee's KPIs for the scheme's period from the work the platform records - deals, quotes, tickets, "
                "job cards, geo-fence stamps, stock movements, invoices, surveys - scores each 0-100 against its target, weights "
                "them into the index, ranks the payees and drafts their incentive statements. Run again any time while the period is open.",
                "performance", "📈", None, ["scheme", "period_id"],
                ["Compute the performance index for Sales West", "Recalculate the scorecards", "Compute this month's incentives"]),
    "INT-188": ("Dispute an incentive statement",
                "The payee (or an administrator) says what is wrong with a statement while the dispute window is open; the period "
                "can't be closed until it is settled.", "performance", "⚖️", None, ["statement", "reason"],
                ["Dispute INC-000012 - order 45 is missing", "Raise a dispute on my incentive statement"]),
    "INT-189": ("Approve an incentive statement",
                "The next step of the scheme's approval chain decides a statement of a closed period - maker-checker: never the "
                "person who closed it, and each step by a different person.", "performance", "✅", None, ["statement", "decision", "note"],
                ["Approve INC-000012", "Reject INC-000014 - clawback missing"]),
    "INT-190": ("Close the incentive period",
                "Freezes the period - the index and statements no longer change - and sends every statement to approval. Open "
                "disputes must be settled first.", "performance", "🔒", None, ["scheme", "period_id"],
                ["Close the incentive period for Sales West", "Freeze this month's incentives"]),
    "INT-191": ("Pay out incentives",
                "The approved statements of a closed period are paid: each gets its payout reference; the payroll file, the "
                "partners' GST invoices (with TDS) and the vendors' bonus or debit notes come with it.", "performance", "💸", None,
                ["scheme", "period_id"], ["Pay out the incentives for Sales West", "Release this month's incentive payouts"]),
}
LABELS: dict[str, str] = {code: spec[0] for code, spec in SPECS.items()}

LIB: dict[str, dict[str, Any]] = {
    "scheme": {"label": "Scheme", "placeholder": "Its name - e.g. Sales West", "help": "Blank: the only active scheme"},
    "period_id": {"label": "Period", "type": "number", "help": "Blank: the scheme's current period"},
    "statement": {"label": "Statement", "placeholder": "e.g. INC-000012"},
}
OVERRIDES: dict[tuple[str, str], dict[str, Any]] = {
    **{(code, key): LIB[key] for code, spec in SPECS.items() for key in spec[5] if key in LIB},
    ("INT-188", "reason"): {"label": "What is wrong", "type": "textarea"},
    ("INT-189", "decision"): {"label": "Decision", "type": "picklist", "values": ["approve", "reject"], "default": "approve"},
    ("INT-189", "note"): {"label": "Note", "type": "textarea"},
}
REQUIRED: dict[str, list[str]] = {"INT-187": [], "INT-188": ["statement", "reason"], "INT-189": ["statement"], "INT-190": [], "INT-191": []}


def missing(code: str, entities: dict[str, Any]) -> list[str]:
    return []


_INC = r"\bINC-?(\d{1,6})\b"
RULES: list[tuple[str, re.Pattern]] = [
    ("INT-188", re.compile(r"\bdispute\b[^.]{0,40}(?:" + _INC + r"|\bincentive|\bstatement|\bscorecard)", re.I)),
    ("INT-189", re.compile(r"\b(?:approve|reject|sign\s+off)\b[^.]{0,30}(?:" + _INC + r"|\bincentive\s+statement)", re.I)),
    ("INT-191", re.compile(r"\b(?:pay\s*out|payout|release|disburse|pay)\b[^.]{0,30}\bincentives?\b", re.I)),
    ("INT-190", re.compile(r"\b(?:close|freeze|lock)\b[^.]{0,30}\bincentive\s+period\b|\bfreeze\b[^.]{0,30}\bincentives?\b", re.I)),
    ("INT-187", re.compile(r"\b(?:compute|calculate|recalculate|recompute|refresh|run)\b[^.]{0,30}\b(?:performance\s+index|scorecards?|incentives?)\b", re.I)),
]


def extract(code: str, text: str, fields: dict[str, Any], loose: dict[str, Any]) -> dict[str, Any]:
    e: dict[str, Any] = {k: fields[k] for k in SPECS[code][5] if fields.get(k) not in (None, "")}
    t = " ".join(str(text or "").split())
    if code in ("INT-188", "INT-189"):
        if "statement" not in e and (m := re.search(_INC, t, re.I)):
            e["statement"] = f"INC-{int(m.group(1)):06d}"
        if code == "INT-189" and "decision" not in e:
            e["decision"] = "reject" if re.search(r"\breject", t, re.I) else "approve"
        key = "reason" if code == "INT-188" else "note"
        if key not in e and (m := re.search(r"(?:\s[-–—]\s|:\s|\bbecause\b\s*)(.+)$", t)):
            e[key] = m.group(1).strip()[:2000]
        return e
    if "scheme" not in e and (m := re.search(r"\bfor\s+(?:the\s+)?([A-Z][\w&\- ]{1,60}?)(?:\s+scheme)?\s*$", t)):
        name = m.group(1).strip()
        if not re.match(r"(?i)^(this|last|next)\b", name):
            e["scheme"] = name
    return e


NEXT: dict[str, list[tuple[str, str]]] = {
    "INT-187": [("INT-190", "Close the period"), ("INT-188", "Dispute a statement")],
    "INT-190": [("INT-189", "Approve the statements")],
    "INT-189": [("INT-191", "Pay out")],
}

TRAINING: list[tuple[str, list[tuple[str, dict[str, Any]]]]] = [
    ("INT-187", [("Compute the performance index for Sales West", {"scheme": "Sales West"})]),
    ("INT-188", [("Dispute INC-0000{id} - order {id2} is missing", {"statement": "INC-0000{id}"})]),
    ("INT-189", [("Approve INC-0000{id}", {"statement": "INC-0000{id}", "decision": "approve"})]),
    ("INT-190", [("Close the incentive period for Sales West", {"scheme": "Sales West"})]),
    ("INT-191", [("Pay out the incentives for Sales West", {"scheme": "Sales West"})]),
]
FLOW_FIELDS: dict[str, list[str]] = {code: list(spec[5]) for code, spec in SPECS.items()}
RESULTS: dict[str, dict[str, list[str]]] = {
    "INT-187": {"payees": [], "slipping": []},
    "INT-188": {"statement": [], "status": ["disputed"]},
    "INT-189": {"statement": [], "status": ["in_approval", "approved", "rejected"]},
    "INT-190": {"statements": []},
    "INT-191": {"paid": [], "total": []},
}
