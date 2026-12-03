"""How far the assistant may go on its own - the autonomy policy.

Safe steps run straight away: reading, checking, recording (a lead, a ticket, a note, a contact), drafting (a quote,
a configuration) and internal hand-overs - things a colleague can see and undo. A step waits for ONE click (shown
with a rehearsal of what it would do) when it:

- changes what a customer pays, or what is billed (orders, prices, payments, adjustments, packs, plans);
- ends, stops or removes something (cancel, suspend, terminate, disconnect, port out, delete, release);
- is a decision someone is accountable for (approve, reject, feasibility, stage moves) - unless the request itself
  says to make it automatically ("auto approve the lead");
- reaches outside (a proposal to the customer, a technician, collections, fulfilment, publishing the catalog);
- sets the system up (products, pages, processes, catalog sync);
- or touches more records at once than AUTO_LIMIT, even when each step is safe.

Anything not known to be safe - a tenant's own action, an intent added later - waits for the click too.
Approvals, roles and the intents' own checks still apply to every step that runs; this policy only decides whether
the user is asked first.
"""
from __future__ import annotations

import re
from typing import Any

AUTO_LIMIT = 25  # records one request may change without a click

AUTO = "auto"
CONFIRM = "confirm"

# known to be safe to run alone
SAFE = {
    "INT-04", "INT-05", "INT-10", "INT-11", "INT-13", "INT-15", "INT-16", "INT-19", "INT-29", "INT-30", "INT-32", "INT-35", "INT-37",
    "INT-38", "INT-39", "INT-40", "INT-41", "INT-45", "INT-46", "INT-47", "INT-49", "INT-53", "INT-54", "INT-55", "INT-56", "INT-58",
    "INT-66", "INT-68", "INT-71", "INT-72", "INT-73", "INT-77", "INT-78", "INT-81", "INT-82", "INT-83", "INT-89", "INT-90", "INT-93",
    "INT-95", "INT-97", "INT-98", "INT-99", "INT-105", "INT-109", "INT-113", "INT-114", "INT-120", "INT-121", "INT-123", "INT-126",
    "INT-131", "INT-150", "INT-151", "INT-152", "INT-154", "INT-155", "INT-156", "INT-160", "INT-161", "INT-162", "INT-172",
    "INT-182",  # setting an order's materials aside - given back on release, nothing leaves the store
    "INT-176",  # reporting an alarm / outage: the incident, its tickets and messages follow the tenant's own Service Management policy
    "INT-187",  # computing the performance index: scorecards and draft statements, recomputed any time while the period is open
    "INT-188",  # raising a dispute on an incentive statement
}
# decisions: safe only when the request says to make them automatically
DECISIONS = {
    "INT-06": "approves or rejects a quote", "INT-17": "approves or rejects a lead", "INT-18": "decides feasibility",
    "INT-23": "records the customer's yes or no", "INT-25": "approves an order", "INT-26": "signs off an installation",
    "INT-27": "signs off a connectivity test", "INT-28": "attaches the acceptance letter", "INT-31": "moves a record to another stage",
    "INT-36": "approves or rejects a record", "INT-59": "submits the order", "INT-88": "records the customer's decision",
    "INT-96": "resolves and closes a ticket", "INT-108": "confirms fulfilment", "INT-153": "moves a record to another stage",
    "INT-159": "decides the Presales check", "INT-92": "works a credit alert", "INT-94": "works a fraud alert",
    "INT-178": "changes an incident's status - resolving it closes tickets and tells customers",
    "INT-180": "changes an order in flight - its price, work orders and provisioning",
    "INT-181": "withdraws a revision - the order goes on as ordered",
    "INT-189": "approves or rejects an incentive statement",
}
MONEY = {
    "INT-02": "changes a product's price", "INT-07": "activates an order", "INT-08": "changes a live service's price",
    "INT-21": "revises an order's price", "INT-24": "creates an order", "INT-44": "applies a price list", "INT-50": "changes a live service",
    "INT-51": "adds priced line items", "INT-52": "discounts a line", "INT-57": "takes a payment", "INT-62": "revises a submitted order",
    "INT-63": "creates a follow-on order", "INT-65": "creates an agreement", "INT-69": "applies a promotion", "INT-70": "resumes a billed service",
    "INT-74": "sets up how the customer pays", "INT-75": "changes an account profile", "INT-79": "changes discounted numbers",
    "INT-80": "records an asset transaction", "INT-84": "runs a bill", "INT-85": "takes a bill payment", "INT-86": "adjusts a bill",
    "INT-87": "sets up a payment arrangement", "INT-100": "revises an agreement", "INT-101": "issues the agreement document",
    "INT-104": "places an order", "INT-106": "places an order", "INT-107": "changes an installed service", "INT-111": "revises an asset change",
    "INT-116": "overrides a price", "INT-129": "recharges a line", "INT-130": "adds or removes a pack", "INT-132": "transfers balance",
    "INT-133": "gives credit", "INT-134": "switches prepaid / postpaid", "INT-135": "sets a spend limit", "INT-136": "activates mobile lines",
    "INT-140": "turns roaming on or off", "INT-141": "shares a plan", "INT-142": "changes a plan", "INT-144": "charges usage",
    "INT-145": "generates vouchers", "INT-147": "settles with a partner", "INT-148": "takes or refunds a deposit", "INT-163": "takes a payment",
    "INT-164": "activates the service",
    "INT-191": "pays out incentives",
}
ENDS = {
    "INT-03": "retires a product", "INT-09": "suspends or cancels a service", "INT-20": "cancels a quote", "INT-60": "holds or releases an order",
    "INT-61": "cancels an order", "INT-67": "returns items", "INT-110": "cancels an asset change", "INT-112": "changes many assets at once",
    "INT-118": "resolves a fulfilment fallout", "INT-124": "releases inventory", "INT-125": "changes an inventory item's status",
    "INT-137": "swaps a SIM", "INT-138": "changes the number", "INT-139": "bars a line", "INT-143": "suspends or terminates a line",
    "INT-157": "deletes a record",
    "INT-190": "freezes an incentive period",
}
OUTSIDE = {
    "INT-12": "sends a technician", "INT-14": "provisions a site", "INT-22": "sends the proposal to the customer", "INT-64": "ships the order",
    "INT-91": "runs collections on the customer", "INT-102": "sends the order to providers", "INT-117": "sends the order to fulfilment",
    "INT-165": "ships the SIM", "INT-171": "publishes the catalog", "INT-174": "syncs the catalog with another system",
    "INT-122": "receives equipment into stock",
    "INT-177": "schedules maintenance customers are told about", "INT-179": "messages the affected customers",
}
SETUP_WORDS = "sets up the system"
_ENDING_OPERATIONS = {"disconnect", "terminate", "suspend", "port_out", "customer_transfer"}
_AUTO_SAID = re.compile(r"\bauto(?:matic(?:ally)?)?[\s-]*(?:approv|pass|qualif|accept|confirm|submit|resolv|complet|decid|move|sign)"
                        r"|\b(?:approve|pass|qualify|accept|confirm|submit|resolve|complete)\w*\s+(?:it\s+|them\s+)?automatically\b", re.I)


def step_risk(code: str | None, entities: dict[str, Any] | None = None, text: str = "", label: str = "") -> tuple[str, str]:
    """(AUTO | CONFIRM, why) for one step."""
    if not code:
        return CONFIRM, "isn't an action I recognise"
    entities = entities or {}
    if code == "INT-107" and str(entities.get("asset_operation") or "") in _ENDING_OPERATIONS:
        return CONFIRM, f"{str(entities['asset_operation']).replace('_', ' ')}s a customer's service"
    if code == "INT-107" and str(entities.get("asset_operation") or "") in ("", "modify", "product_change", "promotion_change", "relocate",
                                                                          "number_portability", "resume"):
        return CONFIRM, MONEY["INT-107"]
    if code in SAFE:
        return AUTO, "records, checks or drafts - safe to do straight away"
    if code in DECISIONS:
        if _AUTO_SAID.search(text or ""):
            return AUTO, f"{DECISIONS[code]} - you asked for it to be done automatically"
        return CONFIRM, DECISIONS[code]
    for group in (MONEY, ENDS, OUTSIDE):
        if code in group:
            return CONFIRM, group[code]
    if code in {"INT-01", "INT-33", "INT-34", "INT-42", "INT-43", "INT-48", "INT-76", "INT-103", "INT-119", "INT-127", "INT-128", "INT-146",
                "INT-149", "INT-158"} or code.startswith("INT-16") or code.startswith("INT-17"):
        return CONFIRM, SETUP_WORDS
    return CONFIRM, f"“{label or code}” isn't on the list of steps I may take alone"


def annotate(steps: list[dict[str, Any]], targets: int = 1) -> dict[str, Any]:
    """Marks each step with risk / risk_reason and says whether the whole plan may run without a click."""
    reasons: list[str] = []
    for s in steps:
        level, why = step_risk(s.get("intent_type"), s.get("entities"), s.get("text") or "", s.get("label") or "")
        s["risk"], s["risk_reason"] = level, why
        if level == CONFIRM:
            reasons.append(f"Step {s.get('n') or steps.index(s) + 1} ({s.get('label') or s.get('intent_type') or 'unclear'}) {why}")
    if targets > AUTO_LIMIT:
        reasons.append(f"It changes {targets} records at once - more than {AUTO_LIMIT}")
    return {"level": CONFIRM if reasons else AUTO, "reasons": reasons, "auto_limit": AUTO_LIMIT}
