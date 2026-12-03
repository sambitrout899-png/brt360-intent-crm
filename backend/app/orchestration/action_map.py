"""The action map - for every intent: what it needs, what it makes, which stage of which record it starts from and
leads to, and how risky it is. The goal planner (goal_planner.py) works backwards through it.

Built from what the platform already knows, so every intent is on it without hand-written entries:
- the intent registry: each intent's fields and which of them are required (a required "..._id" is a record it needs);
- what an intent creates (agent._produces: its own record, plus records it opens - approving a lead opens its
  opportunity);
- the record lifecycles (lifecycle_service): which intent moves which record from which stage to which;
- the autonomy policy: may it run alone, or does it wait for a click.

    actions(db, tenant_id, user) -> {"INT-05": Action(...), ...}   (cached for the request)
    producers("quote_id", actions)  -> the intents that make a quote, the usual one first
    stage_path(db, tenant_id, "opportunity", "configured", {"feasible", "qualified"}) -> ["INT-38", "INT-18"]
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

ENTITIES = ("party", "lead", "opportunity", "quote", "order")
# the usual way to make a record when several intents make it
PREFERRED = {"lead_id": "INT-46", "opportunity_id": "INT-17", "quote_id": "INT-05", "proposal_id": "INT-22", "order_id": "INT-24",
             "work_order_id": "INT-25"}
# records the planner never makes on its own: a customer, a complaint or an installed service need details only the
# user knows or come out of fulfilment - when there is none, the plan asks
NEVER_MADE = {"party_id", "contact_id", "site_id", "address_id", "ticket_id", "parent_ticket_id", "asset_id", "agreement_id",
              # an order is made only when the user asks for it ("create the order") - never as a way to act on one
              "order_id"}
# intents that make a record only as a side effect - never the way the planner gets one (a technician visit makes a
# work order for a ticket, not the installation's)
NOT_PRODUCERS = {"INT-12"}
# actions on a record that must already exist - revising, overriding, tracking, changing, resuming or ending it. The
# planner never makes that record first (a quote made just to cancel it, an order to suspend it): it asks which one.
ACTS_ON_EXISTING = {"INT-08", "INT-19", "INT-21", "INT-30", "INT-50", "INT-62", "INT-63", "INT-66", "INT-70", "INT-71", "INT-98", "INT-110",
                    "INT-111", "INT-113", "INT-116", "INT-118", "INT-180", "INT-181"}
# intents aimed at a record that do NOT make one (they act on the customer's agreement, asset, fraud alert ...)
NOT_MAKING = {"INT-100", "INT-101", "INT-80", "INT-88", "INT-94", "INT-95", "INT-23"}
# details other than record ids the customer's records can give (their mobile number, their unpaid invoice)
WORLD_VALUES = ("msisdn", "invoice")
# what an approve-or-decide step means when the planner adds it to move a record on
DECISIONS = {"INT-17": {"decision": "approve"}, "INT-06": {"decision": "approve"}, "INT-18": {"decision": "feasible"},
             "INT-23": {"decision": "approve"}, "INT-36": {"decision": "approve"}, "INT-25": {"decision": "approve"}}
# mobile line actions that refuse a line that isn't active (comm_mobile: "<number> is suspended") - with the action
# words that DON'T need it (removing a pack, turning roaming off work on any line). A suspended line is resumed first.
LINE_ACTIVE: dict[str, set[str]] = {"INT-130": {"remove", "cancel", "unsubscribe", "stop", "deactivate"}, "INT-142": set(), "INT-134": set(),
                                    "INT-140": {"off", "disable", "turn off", "deactivate"}, "INT-132": set()}
LINE_RESUME = ("INT-143", {"action": "resume"})
# stages an intent needs that the lifecycles don't say (the intent checks them itself)
EXTRA_NEEDS = {"INT-24": ("quote", {"approved"}), "INT-07": ("quote", {"approved"}), "INT-40": ("quote", {"approved"}),
               "INT-70": ("order", {"suspended"})}


@dataclass
class Action:
    code: str
    label: str
    target: str | None
    needs: list[str] = field(default_factory=list)  # record ids it can't run without
    needs_values: list[str] = field(default_factory=list)  # other details it can't run without that records can give (msisdn)
    optional_ids: list[str] = field(default_factory=list)
    makes: list[str] = field(default_factory=list)
    entity: str | None = None  # the record whose stage it moves
    from_states: set[str] = field(default_factory=set)  # empty = any stage
    to_states: set[str] = field(default_factory=set)
    segment: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "label": self.label, "target": self.target, "needs": self.needs, "needs_values": self.needs_values, "makes": self.makes,
                "entity": self.entity, "from_states": sorted(self.from_states), "to_states": sorted(self.to_states), "segment": self.segment}


def _transitions(db: Session, tenant_id: int) -> dict[str, list[tuple[str, str, str]]]:
    """entity -> [(from, to, intent)] - only the moves an intent makes. Read once per session (the planner asks for
    every step it considers; the catalog for every action and customer situation) until a lifecycle changes."""
    from app.db import cached
    from app.models.lifecycle import StateModel, StateModelState, StateModelTransition

    return cached(db, ("action_map_transitions", tenant_id), (StateModel, StateModelState, StateModelTransition),
                  lambda: _load_transitions(db, tenant_id))


def _load_transitions(db: Session, tenant_id: int) -> dict[str, list[tuple[str, str, str]]]:
    from app.crm_core import lifecycle_service

    out: dict[str, list[tuple[str, str, str]]] = {}
    for entity in ENTITIES:
        if entity not in lifecycle_service.ENTITY_MODELS:
            continue
        try:
            model = lifecycle_service.resolve_state_model(db, tenant_id, entity)
        except Exception:  # noqa: BLE001 - a record without a lifecycle simply has no stages to plan through
            continue
        out[entity] = [(t.from_state, t.to_state, t.intent_type) for t in model.transitions if t.intent_type]
    return out


def actions(db: Session, tenant_id: int, user, catalog: dict[str, dict] | None = None) -> dict[str, Action]:
    from app.intent_engine import intent_registry
    from app.orchestration import agent

    catalog = catalog if catalog is not None else agent._catalog(db, tenant_id, user)
    moves = _transitions(db, tenant_id)
    out: dict[str, Action] = {}
    for code, entry in catalog.items():
        try:
            required = intent_registry.requirements(db, tenant_id, code)[0]
        except Exception:  # noqa: BLE001
            required = []
        fields = [f["key"] for f in entry.get("fields", [])]
        # "quote_id or order_id": either will do - the first is what the planner aims for
        needs = list(dict.fromkeys(r.split(" or ")[0].strip() for r in required if r.split(" or ")[0].strip().endswith("_id")))
        makes = agent._produces(entry)
        if code in NOT_MAKING:
            makes = [k for k in makes if k != f"{entry.get('target')}_id"]
        a = Action(code=code, label=entry.get("label") or code, target=entry.get("target"), needs=needs,
                   needs_values=[r for r in (x.split(" or ")[0].strip() for x in required) if r in WORLD_VALUES],
                   optional_ids=[f for f in fields if (f.endswith("_id") or f in WORLD_VALUES) and f not in needs], makes=makes,
                   segment=entry.get("segment"))
        for entity, edges in moves.items():
            mine = [(f, t) for f, t, i in edges if i == code]
            if mine:
                a.entity = entity
                froms = {f for f, _ in mine}
                a.from_states = set() if "*" in froms else froms
                a.to_states = {t for _, t in mine}
                break
        if code in EXTRA_NEEDS and a.entity is None:
            a.entity, a.from_states = EXTRA_NEEDS[code][0], set(EXTRA_NEEDS[code][1])
        out[code] = a
    return out


def producers(key: str, acts: dict[str, Action]) -> list[str]:
    """The intents that make this record, the usual one first."""
    if key in NEVER_MADE:
        return []
    found = [c for c, a in acts.items() if key in a.makes and c not in NOT_PRODUCERS]
    preferred = PREFERRED.get(key)
    return sorted(found, key=lambda c: (c != preferred, len(acts[c].needs), c))


def stage_path(db: Session, tenant_id: int, entity: str, current: str, wanted: set[str], avoid: str | None = None,
               acts: dict[str, Action] | None = None, max_steps: int = 4) -> list[str] | None:
    """The intents that bring a record from its stage to one of the wanted stages - the shortest way. [] when it is
    already there; None when no way is known."""
    if not wanted or current in wanted:
        return []
    from app.orchestration import autonomy

    # never a step that ends or stops something on the way (suspending a live service to then resume it)
    edges = [e for e in _transitions(db, tenant_id).get(entity, []) if e[2] not in autonomy.ENDS]
    seen = {current}
    queue: deque[tuple[str, list[str]]] = deque([(current, [])])
    while queue:
        state, path = queue.popleft()
        if len(path) >= max_steps:
            continue
        for frm, to, intent in edges:
            if frm != state or to in seen or intent == avoid or (acts is not None and intent not in acts):
                continue
            # an approve-or-decide intent also leads to "rejected" / "failed" - only its good outcome is a way forward
            if to in ("rejected", "feasibility_failed", "cancelled", "lost", "terminated", "superseded"):
                continue
            # the same intent twice in a row (submit, then approve, both "Approve a quote") is one step - it goes as far as it can
            step = path if path and path[-1] == intent else path + [intent]
            if to in wanted:
                return step
            seen.add(to)
            queue.append((to, step))
    return None


def coverage(db: Session, tenant_id: int, user) -> dict[str, Any]:
    """How much the map knows about each intent - for the scorecard and the admin."""
    acts = actions(db, tenant_id, user)
    rows = [a.as_dict() for a in acts.values()]
    return {"intents": len(rows), "with_needs": sum(1 for r in rows if r["needs"]), "making_records": sum(1 for r in rows if r["makes"]),
            "moving_stages": sum(1 for r in rows if r["entity"]), "actions": rows}
