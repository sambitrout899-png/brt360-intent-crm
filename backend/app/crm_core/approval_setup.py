"""Approvals check-up and the standard approval setup (Admin -> Approvals).

check()     reads the tenant's approval rules as the engine applies them (approval_service) and says, journey by
            journey, what a B2B and a B2C deal really go through - and what is wrong: discounts no rule covers (the
            record can't be approved), bands that overlap, steps nobody holds or that name no person, stage
            approvals that hold consumers' records as well as businesses', B2C limits that disagree, "who decides"
            settings that let anyone approve, approvals stuck right now.
plan()      the standard setup, with the tenant's positions and limits filled in - what it creates, switches off
            and keeps - for the admin to review (and change the limits / positions) before apply().
apply()     switches off (never deletes) the rules the standard replaces, creates the standard ones, makes sure
            each approver position exists, and sets "who decides" to: a step nobody holds goes to administrators,
            nobody approves their own request. Approvals already under way finish under the rule they started with.

The standard (telecom B2B / B2C, limits editable):
  B2B   lead -> opportunity        Sales Director signs off the lead (qualification)
        quote discount              up to 10% the seller's own authority (automatic) | to 20% Sales Manager |
                                    to 30% Sales Manager -> Sales Director | above: Sales Manager -> Sales Director -> CFO
        order -> fulfilment         CPMO approves the order (order control)
  B2C   consumer order / quote      up to 10% automatic | to 25% Retail Sales Manager | above: Retail Sales Manager ->
        discount                    Sales Director - the same limits for a direct order, a lead-path quote and an
                                    Order Management line discount; no order-control gate (Presales checks fixed line)
  Both  bill adjustments            Billing Supervisor;  payment arrangements: Collections Supervisor
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.crm_core import approval_service as svc
from app.models.approval import ApprovalChainTemplate
from app.models.lifecycle import Position

AUTO = "Auto-Approved"
STANDARD_PREFIX = "Standard · "
ROLES = {"sales_manager": "Sales Manager", "sales_director": "Sales Director", "cfo": "CFO", "cpmo": "CPMO",
         "retail_manager": "Retail Sales Manager", "billing": "Billing Supervisor", "collections": "Collections Supervisor"}
DEFAULT_LIMITS = {"b2b_auto": 10.0, "b2b_manager": 20.0, "b2b_director": 30.0, "b2c_auto": 10.0, "b2c_manager": 25.0}
# what the standard governs - rules here are replaced; any other approval (a stage approval of the tenant's own) is kept
COVERED_MONETARY = ("quote", "order", "om_order", "adjustment", "arrangement")
COVERED_RECORD = {("lead", "qualified"), ("order", "activating")}
_ENTITY_WORDS = {"quote": "Quote discount", "order": "Consumer order discount", "om_order": "Order Management line discount",
                 "adjustment": "Bill adjustments", "arrangement": "Payment arrangements"}


# ---------------------------------------------------------------- the standard


def _limits(raw: dict[str, Any] | None) -> dict[str, float]:
    out = dict(DEFAULT_LIMITS)
    for k, v in (raw or {}).items():
        if k in out and v not in (None, ""):
            out[k] = float(v)
    if not 0 <= out["b2b_auto"] < out["b2b_manager"] < out["b2b_director"] < 100:
        raise ValueError("B2B limits must rise: automatic < Sales Manager < Sales Director < 100%")
    if not 0 <= out["b2c_auto"] < out["b2c_manager"] < 100:
        raise ValueError("B2C limits must rise: automatic < Retail Sales Manager < 100%")
    return out


def standard_rules(limits: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """The standard rules: name, journey, kind, entity, stage / band, segment and steps (role keys, or AUTO)."""
    lim = _limits(limits)
    a, m, d, ca, cm = lim["b2b_auto"], lim["b2b_manager"], lim["b2b_director"], lim["b2c_auto"], lim["b2c_manager"]
    rules: list[dict[str, Any]] = [
        {"journey": "b2b", "name": "B2B lead qualification", "kind": svc.RECORD, "entity_type": "lead", "trigger_state": "qualified",
         "segment": "B2B", "steps": ["sales_director"], "what": "A business lead becomes an opportunity once the Sales Director approves it"},
        {"journey": "b2b", "name": f"B2B quote up to {a:g}%", "kind": svc.MONETARY, "entity_type": "quote", "segment": None,
         "band": (0.0, a), "steps": [AUTO], "what": f"Up to {a:g}% discount is the seller's own authority - approved automatically"},
        {"journey": "b2b", "name": f"B2B quote {a:g}-{m:g}%", "kind": svc.MONETARY, "entity_type": "quote", "segment": None,
         "band": (a, m), "steps": ["sales_manager"], "what": f"Above {a:g}% and up to {m:g}%: the Sales Manager"},
        {"journey": "b2b", "name": f"B2B quote {m:g}-{d:g}%", "kind": svc.MONETARY, "entity_type": "quote", "segment": None,
         "band": (m, d), "steps": ["sales_manager", "sales_director"], "what": f"Above {m:g}% and up to {d:g}%: Sales Manager, then Sales Director"},
        {"journey": "b2b", "name": f"B2B quote above {d:g}%", "kind": svc.MONETARY, "entity_type": "quote", "segment": None,
         "band": (d, 100.0), "steps": ["sales_manager", "sales_director", "cfo"], "what": f"Above {d:g}%: Sales Manager, Sales Director, then CFO"},
        {"journey": "b2b", "name": "B2B order control", "kind": svc.RECORD, "entity_type": "order", "trigger_state": "activating",
         "segment": "B2B", "steps": ["cpmo"], "what": "A business order goes to fulfilment once CPMO approves it"},
    ]
    for entity, label, segment in (("quote", "B2C quote (lead path)", "B2C"), ("order", "B2C order", "B2C"),
                                   ("om_order", "Order line discount", None)):
        rules += [
            {"journey": "b2c", "name": f"{label} up to {ca:g}%", "kind": svc.MONETARY, "entity_type": entity, "segment": segment,
             "band": (0.0, ca), "steps": [AUTO], "what": f"Up to {ca:g}%: approved automatically"},
            {"journey": "b2c", "name": f"{label} {ca:g}-{cm:g}%", "kind": svc.MONETARY, "entity_type": entity, "segment": segment,
             "band": (ca, cm), "steps": ["retail_manager"], "what": f"Above {ca:g}% and up to {cm:g}%: the Retail Sales Manager"},
            {"journey": "b2c", "name": f"{label} above {cm:g}%", "kind": svc.MONETARY, "entity_type": entity, "segment": segment,
             "band": (cm, 100.0), "steps": ["retail_manager", "sales_director"], "what": f"Above {cm:g}%: Retail Sales Manager, then Sales Director"},
        ]
    rules += [
        {"journey": "both", "name": "Bill adjustments", "kind": svc.MONETARY, "entity_type": "adjustment", "segment": None,
         "band": (0.0, 100.0), "steps": ["billing"], "what": "Credits over the agent's limit and write-offs: the Billing Supervisor"},
        {"journey": "both", "name": "Payment arrangements", "kind": svc.MONETARY, "entity_type": "arrangement", "segment": None,
         "band": (0.0, 100.0), "steps": ["collections"], "what": "Arrangements over the automatic limit: the Collections Supervisor"},
    ]
    return rules


def _positions(db: Session, tenant_id: int, chosen: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """Each approver role -> the tenant's position for it: the one picked, else the one with the role's name (made
    empty on apply when missing)."""
    out = {}
    for key, name in ROLES.items():
        pid = (chosen or {}).get(key)
        position = db.get(Position, int(pid)) if pid else None
        if position is not None and position.tenant_id != tenant_id:
            raise ValueError(f"{name}: pick a position of this organization")
        position = position or db.query(Position).filter(Position.tenant_id == tenant_id, Position.name == name).first()
        out[key] = {"role": name, "position_id": position.id if position else None, "position": position.name if position else name,
                    "holders": len(svc.position_holder_ids(db, position.id)) if position else 0, "exists": position is not None}
    return out


def _covered(rule: ApprovalChainTemplate) -> bool:
    if svc.kind_of(rule) == svc.MONETARY:
        return rule.entity_type in COVERED_MONETARY
    return (rule.entity_type, svc.gate_state_of(rule)) in COVERED_RECORD


def _rule_words(rule: ApprovalChainTemplate) -> str:
    where = (f"{_ENTITY_WORDS.get(rule.entity_type, rule.entity_type)} {rule.min_discount_pct:g}-{rule.max_discount_pct:g}%"
             if svc.kind_of(rule) == svc.MONETARY else f"{rule.entity_type} -> {svc.gate_state_of(rule)}")
    return f"{rule.name} ({where}{', ' + rule.segment if rule.segment else ''}: {' -> '.join(t.approver_tier for t in rule.tiers) or 'no steps'})"


def plan(db: Session, tenant_id: int, limits: dict[str, Any] | None = None, positions: dict[str, Any] | None = None) -> dict[str, Any]:
    roles = _positions(db, tenant_id, positions)
    rules = standard_rules(limits)
    for r in rules:
        r["step_names"] = [AUTO if s == AUTO else roles[s]["position"] for s in r["steps"]]
        if "band" in r:
            r["band_text"] = f"{r['band'][0]:g}-{r['band'][1]:g}%"
    active = db.query(ApprovalChainTemplate).filter(ApprovalChainTemplate.tenant_id == tenant_id,
                                                    ApprovalChainTemplate.is_active.is_(True)).order_by(ApprovalChainTemplate.id).all()
    return {"limits": _limits(limits), "roles": roles, "rules": rules,
            "switch_off": [{"id": r.id, "text": _rule_words(r)} for r in active if _covered(r)],
            "keep": [{"id": r.id, "text": _rule_words(r)} for r in active if not _covered(r)],
            "policy": {"unstaffed": "admins", "self_approval": False,
                       "text": "A step nobody holds goes to administrators; nobody approves their own request"},
            "empty_positions": [v["position"] for v in roles.values() if not v["holders"]]}


def apply(db: Session, tenant_id: int, limits: dict[str, Any] | None = None, positions: dict[str, Any] | None = None) -> dict[str, Any]:
    proposed = plan(db, tenant_id, limits, positions)
    for row in proposed["switch_off"]:
        db.get(ApprovalChainTemplate, row["id"]).is_active = False
    db.flush()
    ids = {key: (v["position_id"] or svc.position_by_name(db, tenant_id, v["role"]).id) for key, v in proposed["roles"].items()}
    made = []
    for r in proposed["rules"]:
        tiers = [(AUTO, None) if s == AUTO else (db.get(Position, ids[s]).name, ids[s]) for s in r["steps"]]
        low, high = r.get("band", (0.0, 100.0))
        rule = svc.add_rule(db, tenant_id, name=STANDARD_PREFIX + r["name"], kind=r["kind"], entity_type=r["entity_type"],
                            tiers=tiers, trigger_state=r.get("trigger_state"), segment=r.get("segment"),
                            min_discount_pct=low, max_discount_pct=high)
        made.append(rule.id)
    svc.save_policy(db, tenant_id, {"unstaffed": "admins", "self_approval": False, "fallback_position_id": None})
    db.flush()
    return {"created": len(made), "switched_off": len(proposed["switch_off"]), "kept": len(proposed["keep"]),
            "empty_positions": [v["position"] for v in _positions(db, tenant_id, None).values() if not v["holders"]],
            "check": check(db, tenant_id)}


# ---------------------------------------------------------------- the check-up


def _gaps(db: Session, tenant_id: int, entity_type: str, segment: str | None) -> list[tuple[float, float]]:
    """Discount ranges no active rule covers (0-100%, in half points)."""
    out: list[list[float]] = []
    for i in range(0, 201):
        pct = i / 2
        if svc.resolve_monetary(db, tenant_id, entity_type, pct, segment) is None:
            if out and out[-1][1] == pct - 0.5:
                out[-1][1] = pct
            else:
                out.append([pct, pct])
    return [(a, b) for a, b in out]


def _flow(db: Session, tenant_id: int, entity_type: str, segment: str | None) -> list[str]:
    """What a discount goes through, band by band, as the engine resolves it."""
    seen: list[str] = []
    last = None
    for i in range(0, 201):
        pct = i / 2
        rule = svc.resolve_monetary(db, tenant_id, entity_type, pct, segment)
        key = rule.id if rule else None
        if key != last:
            who = ("approved automatically" if svc.is_auto(rule) else " -> ".join(t.approver_tier for t in rule.tiers)) if rule else "NO RULE"
            seen.append(f"from {pct:g}%: {who}" + (f" ({rule.name})" if rule else ""))
            last = key
    return seen


def check(db: Session, tenant_id: int) -> dict[str, Any]:
    findings: list[dict[str, str]] = []

    def add(level: str, journey: str, text: str) -> None:
        findings.append({"level": level, "journey": journey, "text": text})

    rules = db.query(ApprovalChainTemplate).filter(ApprovalChainTemplate.tenant_id == tenant_id,
                                                   ApprovalChainTemplate.is_active.is_(True)).order_by(ApprovalChainTemplate.id).all()
    p = svc.policy(db, tenant_id)
    # discounts nobody can approve
    # (a quote needs a rule for every discount; a consumer order with no rule simply needs no approval)
    for journey, segment, what in (("b2b", "B2B", "A B2B quote"), ("b2c", "B2C", "A B2C quote (lead path)")):
        gaps = _gaps(db, tenant_id, "quote", segment)
        if gaps:
            # bands are "above low, up to high": a gap found from 40.5% is "40-100%"
            add("error", journey, f"{what} with {', '.join(f'{(a - 0.5 if a > 0 else 0):g}-{b:g}%' for a, b in gaps)} discount matches no rule - "
                                  "it can't be approved (\"No approval chain is configured\")")
    # overlapping bands (same record type, same segment)
    monetary = [r for r in rules if svc.kind_of(r) == svc.MONETARY]
    for i, r in enumerate(monetary):
        for o in monetary[i + 1:]:
            if (r.entity_type, r.segment) == (o.entity_type, o.segment) and r.min_amount == o.min_amount and r.max_amount == o.max_amount \
                    and max(r.min_discount_pct, o.min_discount_pct) < min(r.max_discount_pct, o.max_discount_pct):
                add("warning", "b2c" if (r.segment == "B2C" or r.entity_type in ("order", "om_order")) else "b2b",
                    f"\"{r.name}\" ({r.min_discount_pct:g}-{r.max_discount_pct:g}%) and \"{o.name}\" ({o.min_discount_pct:g}-"
                    f"{o.max_discount_pct:g}%) overlap - for a discount in both, the narrower one decides")
    # record gates for every segment
    for r in rules:
        if svc.kind_of(r) == svc.RECORD and r.segment is None and (r.entity_type, svc.gate_state_of(r)) in COVERED_RECORD:
            add("warning", "b2c", f"\"{r.name}\" ({r.entity_type} -> {svc.gate_state_of(r)}) holds consumers' records as well as "
                                  "businesses' - give it a segment (B2B) unless B2C should wait for it too")
    # the steps
    for r in rules:
        journey = "b2c" if r.segment == "B2C" or r.entity_type in ("order", "om_order") and svc.kind_of(r) == svc.MONETARY else "b2b"
        if not r.tiers:
            add("error", journey, f"\"{r.name}\" has no steps - it approves nothing")
        for t in r.tiers:
            label = str(t.approver_tier or "").strip()
            if label.lower() in svc.AUTO_TIERS and t.position_id is None:
                if len(r.tiers) > 1:
                    add("warning", journey, f"\"{r.name}\" mixes an automatic step with people's steps - make it all automatic or all people")
                continue
            if label.lower() in svc.CONSENT_WORDS:
                add("error", journey, f"\"{r.name}\": step {t.sequence} is called \"{label}\" - that is not an approver")
            elif t.position_id is None:
                add("warning", journey, f"\"{r.name}\": step {t.sequence} ({label}) names no position - "
                                        + ("anyone allowed to approve decides it" if p["unstaffed"] == "anyone" else "it goes to administrators"))
            elif not svc.position_holder_ids(db, t.position_id):
                add("warning", journey, f"\"{r.name}\": nobody holds {label} - put people in the position (Org Structure)")
    # B2C limits that disagree
    firsts = {}
    for entity, segment, label in (("order", "B2C", "consumer orders"), ("quote", "B2C", "B2C quotes"), ("om_order", None, "order line discounts")):
        first = next((i / 2 for i in range(1, 201) if svc.needs_approval(svc.resolve_monetary(db, tenant_id, entity, i / 2, segment))), None)
        firsts[label] = first
    known = {k: v for k, v in firsts.items() if v is not None}
    if not any(r.entity_type == "om_order" for r in monetary):
        add("info", "b2c", "Order Management line discounts have no rule - BRT's built-in limit applies "
                           f"(above 20% an administrator approves)")
    if len(set(known.values())) > 1:
        add("warning", "b2c", "B2C discounts need approval from different limits - " +
            ", ".join(f"{k} above {v - 0.5:g}%" for k, v in known.items()) + " - one limit for every B2C channel is the standard")
    # who decides
    if p["unstaffed"] == "anyone":
        add("warning", "both", "Who decides: a step nobody holds can be decided by anyone allowed to approve - send it to administrators")
    if p["self_approval"]:
        add("warning", "both", "Who decides: people may approve their own requests")
    for row in svc.stuck(db, tenant_id):
        add("error", "both", f"Approval #{row['id']} ({row['rule']}, {row['entity_type']} #{row['entity_id']}) is stuck: {row['stuck']}")

    lead_b2b = svc.resolve_lead_qualification_template(db, tenant_id, "B2B")
    lead_b2c = svc.resolve_lead_qualification_template(db, tenant_id, "B2C")
    oc_b2b = svc.resolve_order_control_template(db, tenant_id, "B2B")
    oc_b2c = svc.resolve_order_control_template(db, tenant_id, "B2C")

    def gate(t):
        return "no approval" if t is None else ("automatic" if svc.is_auto(t) else " -> ".join(x.approver_tier for x in t.tiers)) + f" ({t.name})"

    journeys = {
        "b2b": {"label": "B2B - lead to order", "steps": [
            {"what": "Lead -> opportunity", "flow": [gate(lead_b2b)]},
            {"what": "Quote discount", "flow": _flow(db, tenant_id, "quote", "B2B")},
            {"what": "Order -> fulfilment", "flow": [gate(oc_b2b)]}]},
        "b2c": {"label": "B2C - consumer orders", "steps": [
            {"what": "Consumer order discount", "flow": _flow(db, tenant_id, "order", "B2C")},
            {"what": "Order line discount (Order Management)", "flow": _flow(db, tenant_id, "om_order", None)},
            {"what": "Quote discount (lead path)", "flow": _flow(db, tenant_id, "quote", "B2C")},
            {"what": "Lead -> opportunity (lead path)", "flow": [gate(lead_b2c)]},
            {"what": "Order -> fulfilment", "flow": [gate(oc_b2c)]}]},
    }
    order = {"error": 0, "warning": 1, "info": 2}
    findings.sort(key=lambda f: order[f["level"]])
    return {"journeys": journeys, "findings": findings,
            "counts": {k: sum(f["level"] == k for f in findings) for k in order},
            "standard_applied": any(r.name.startswith(STANDARD_PREFIX) for r in rules)}
