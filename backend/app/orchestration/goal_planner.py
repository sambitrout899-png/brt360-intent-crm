"""The goal planner - completes a plan from where the customer really stands.

The agent reads a request into the steps it names ("Create a quote for Acme Fibre for Fiber 800"). This planner
then works backwards through the action map (action_map.py) against the customer's records (crm.sales_world):

1. a record a step needs that the request didn't give is taken from the customer's records - "Acme Fibre's
   opportunity #12" - when there is one;
2. when there is none, the steps that make it are added in front - and the steps THEY need, down the chain
   (no opportunity: approve the lead, which opens it; no lead: generate one for the customer);
3. a record at the wrong stage for a step is moved on first, by the shortest way the record's lifecycle allows
   (an opportunity that is only configured goes to Presales and is recorded feasible before it is quoted).

Every step it adds carries added=True and a why in plain words; the user sees the whole chain and accepts it before
it runs (assistant policy "show plan, then run"), and each risky step still waits for its own click (autonomy).
It never makes a customer (that needs a name and details only the user has) and adds nothing without a record to
anchor on - a request about no customer in particular is left as it was read.

repairs() is the same thinking when a step fails while running: what would let it go ahead, offered as a fix.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.orchestration import action_map

WORDS = {"party_id": "customer", "lead_id": "lead", "opportunity_id": "opportunity", "quote_id": "quote", "order_id": "order",
         "proposal_id": "proposal", "asset_id": "service", "ticket_id": "ticket", "work_order_id": "work order", "msisdn": "number",
         "invoice": "invoice"}
MAX_ADDED = 8


def _empty(v: Any) -> bool:
    return v in (None, "", [], {})


def _word(key: str) -> str:
    return WORDS.get(key, key.removesuffix("_id").replace("_", " "))


def _ends() -> dict[str, str]:
    from app.orchestration import autonomy

    return autonomy.ENDS


def _world(db: Session, tenant_id: int, seeds: dict[str, Any], text: str) -> dict[str, Any]:
    """The sales side (crm.sales_world: lead, opportunity, quote) and the service side (telecom.service_world: orders,
    installed services, mobile lines, tickets, work orders, unpaid invoices) - one picture of the customer."""
    from app import capabilities

    out: dict[str, Any] = {"ids": {}, "states": {}, "names": {}, "values": {}, "notes": []}
    try:
        sales = capabilities.service("crm.sales_world")(db, tenant_id, seeds, text)
    except Exception:  # noqa: BLE001 - no world, no completion: the plan stays as read
        sales = {}
    for k in ("ids", "states", "names"):
        out[k].update(sales.get(k) or {})
    try:
        service = capabilities.service("telecom.service_world")(db, tenant_id, {**seeds, **out["ids"]})
    except Exception:  # noqa: BLE001
        service = {}
    for k in ("ids", "states", "values"):
        for key, value in (service.get(k) or {}).items():
            out[k].setdefault(key, value)
    out["notes"] = list(service.get("notes") or [])
    if out["ids"].get("party_id") and not out["names"].get("party") and not sales.get("ids", {}).get("party_id"):
        # found through an order, a line or a ticket - read the customer's name from the sales side
        try:
            named = capabilities.service("crm.sales_world")(db, tenant_id, {"party_id": out["ids"]["party_id"]}, "")
            out["names"].update(named.get("names") or {})
        except Exception:  # noqa: BLE001
            pass
    return out


class _Planner:
    def __init__(self, db: Session, tenant_id: int, acts: dict[str, action_map.Action], world: dict[str, Any]):
        self.db, self.tenant_id, self.acts = db, tenant_id, acts
        self.ids: dict[str, Any] = dict(world.get("ids") or {})
        self.states: dict[str, str] = dict(world.get("states") or {})
        self.names: dict[str, str] = dict(world.get("names") or {})
        self.values: dict[str, str] = dict(world.get("values") or {})
        self.made: set[str] = set()  # records an earlier step of the plan makes
        self.found: list[str] = []
        self.added = 0

    def _who(self) -> str:
        return self.names.get("party") or "the customer"

    def _step(self, code: str, entities: dict[str, Any], why: str) -> dict[str, Any]:
        a = self.acts[code]
        self.added += 1
        return {"text": a.label, "intent_type": code, "entities": {**action_map.DECISIONS.get(code, {}), **entities}, "why": why, "added": True}

    def _after(self, code: str) -> None:
        """What the plan knows once this step has run."""
        a = self.acts.get(code)
        if a is None:
            return
        self.made.update(a.makes)
        if a.entity and len(a.to_states) == 1:
            self.states[a.entity] = next(iter(a.to_states))
        elif a.entity and a.to_states:  # approve-or-reject: planned for its good outcome
            good = [s for s in a.to_states if s not in ("rejected", "feasibility_failed", "cancelled", "lost")]
            if good:
                self.states[a.entity] = good[0]
        for key in a.makes:  # a record made here starts at its first stage - unknown to the plan
            kind = key.removesuffix("_id")
            if kind in action_map.ENTITIES and not (a.entity == kind):
                self.states.pop(kind, None)
                self.ids.pop(key, None)

    def make(self, key: str, depth: int = 0) -> list[dict[str, Any]]:
        """The steps that make this record (and what they need), or [] when it can't be made here."""
        if depth > 4 or self.added >= MAX_ADDED:
            return []
        for code in action_map.producers(key, self.acts):
            a = self.acts[code]
            before: list[dict[str, Any]] = []
            entities: dict[str, Any] = {}
            ok = True
            for need in a.needs:
                if need in self.made:
                    continue
                if need in self.ids:
                    entities[need] = self.ids[need]
                    continue
                sub = self.make(need, depth + 1)
                if not sub:
                    ok = False
                    break
                before += sub
            if not ok:
                continue
            moved = self.move(code, entities, depth)
            if moved is None:
                continue
            if code == "INT-46" and self.names.get("offering_name"):
                entities.setdefault("products", [self.names["offering_name"]])
            step = self._step(code, entities, f"No {_word(key)} for {self._who()} yet - “{a.label}” makes it")
            out = before + moved + [step]
            self._after(code)
            return out
        return []

    def move(self, code: str, entities: dict[str, Any], depth: int = 0) -> list[dict[str, Any]] | None:
        """Steps that bring the step's record to a stage it can start from; [] when it is already there; None when
        no way is known (the step is then left for the run to report)."""
        a = self.acts.get(code)
        if a is None or not a.entity or not a.from_states:
            return []
        key = f"{a.entity}_id"
        if key in self.made and a.entity not in self.states:
            return []  # made earlier in this plan - its stage is what that step leaves, checked when it runs
        current = self.states.get(a.entity)
        if current is None or current in a.from_states:
            return []
        path = action_map.stage_path(self.db, self.tenant_id, a.entity, current, a.from_states, avoid=code, acts=self.acts)
        if not path:
            return None if path is None else []
        record = entities.get(key) or self.ids.get(key)
        steps = []
        for intent in path:
            if self.added >= MAX_ADDED:
                return None
            label = self.acts[intent].label
            steps.append(self._step(intent, {key: record} if record else {},
                                    f"{_word(key).capitalize()}{f' #{record}' if record else ''} is {current.replace('_', ' ')} - "
                                    f"“{label}” moves it on so “{a.label}” can go ahead"))
            self._after(intent)
            current = self.states.get(a.entity, current)
        return steps

    def fill(self, step: dict[str, Any]) -> list[dict[str, Any]]:
        """The steps to add in front of this one (and the step's own records filled in from the customer's)."""
        code = step.get("intent_type")
        a = self.acts.get(code) if code else None
        if a is None:
            return []
        entities = step.setdefault("entities", {})
        before: list[dict[str, Any]] = []
        for key in a.needs:
            if not _empty(entities.get(key)) or key in self.made:
                continue
            if key in self.ids:
                entities[key] = self.ids[key]
                self.found.append(f"{_word(key).capitalize()} #{self.ids[key]} of {self._who()}")
                step["found"] = [*step.get("found", []), f"{_word(key)} #{self.ids[key]}"]
                continue
            if a.code in action_map.ACTS_ON_EXISTING or a.code in _ends():
                continue  # revising, changing or ending a record that isn't there: ask which one, never make it first
            before += self.make(key)
        # the customer's mobile number or unpaid invoice, when the action needs it and the customer has exactly one
        for key in a.needs_values:
            if _empty(entities.get(key)) and self.values.get(key):
                entities[key] = self.values[key]
                self.found.append(f"{_word(key)} {self.values[key]}")
                step["found"] = [*step.get("found", []), f"{_word(key)} {self.values[key]}"]
        # a mobile line action that needs the line active, on the customer's line that is suspended: resume it first
        if a.code in action_map.LINE_ACTIVE and self.states.get("line") == "suspended" and entities.get("msisdn") == self.values.get("msisdn") \
                and str(entities.get("action") or "").lower() not in action_map.LINE_ACTIVE[a.code] and self.added < MAX_ADDED:
            code, extra = action_map.LINE_RESUME
            if code in self.acts:
                before.append(self._step(code, {"msisdn": entities["msisdn"], **extra},
                                         f"Line {entities['msisdn']} is suspended - “{self.acts[code].label}” resumes it so “{a.label}” can go ahead"))
                self.states["line"] = "active"
        # optional details that name the customer's own record (a bill run for them, their invoice)
        for key in ("party_id", "msisdn", "invoice"):
            if key in a.optional_ids and _empty(entities.get(key)) and (self.ids.get(key) or self.values.get(key)) and key not in self.made:
                entities[key] = self.ids.get(key) or self.values.get(key)
        if a.code in ("INT-05", "INT-37") and _empty(entities.get("offering_name")) and self.names.get("offering_name") and "offering_name" not in self.made:
            entities["offering_name"] = self.names["offering_name"]
        moved = self.move(a.code, entities)
        return before + (moved or [])


def customer_of(db: Session, tenant_id: int, goal: str) -> str | None:
    """The customer a request names, if it names one - for the shape of the request (chain_memory.shape)."""
    from app import capabilities

    try:
        return (capabilities.service("crm.sales_world")(db, tenant_id, {}, goal).get("names") or {}).get("party")
    except Exception:  # noqa: BLE001
        return None


# choices that mean the same for any customer - carried over from a similar request's plan
_GENERIC = ("decision", "action", "asset_operation", "barring", "ticket_action", "fallout_action")


def from_similar(recipe: dict[str, Any], read: list[dict[str, Any]], catalog: dict[str, dict]) -> list[dict[str, Any]] | None:
    """A similar request's proven chain, with this request's own details: each step takes what the rules read in the
    matching part of this request; generic choices (approve, suspend ...) come from the old plan; records are filled
    by complete() from this customer's own."""
    old = recipe.get("steps") or []
    if not old or any(s.get("intent_type") not in catalog for s in old):
        return None
    out = []
    for i, s in enumerate(old):
        mine = read[i] if i < len(read) and read[i].get("intent_type") == s["intent_type"] else None
        entities = {k: v for k, v in (s.get("entities") or {}).items() if k in _GENERIC}
        entities.update((mine or {}).get("entities") or {})
        out.append({"text": (mine or {}).get("text") or catalog[s["intent_type"]].get("label") or s.get("text") or "", "intent_type": s["intent_type"],
                    "entities": entities, "why": "Planned like a similar request that worked before"})
    return out


def complete(db: Session, tenant_id: int, user, steps: list[dict[str, Any]], context: dict[str, Any] | None, goal: str,
             catalog: dict[str, dict] | None = None) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """The plan with what it needs added (each added step marked), and what the planner found - (steps, info).
    info is None when there was no customer or record to plan from."""
    seeds: dict[str, Any] = {}
    if context and context.get("entity_type") and context.get("entity_id"):
        seeds[f"{context['entity_type']}_id"] = context["entity_id"]
    for s in steps:
        for k, v in (s.get("entities") or {}).items():
            if k.endswith("_id") and isinstance(v, int) and not isinstance(v, bool):
                seeds.setdefault(k, v)
            elif k == "msisdn" and v:
                seeds.setdefault("msisdn", str(v))
    world = _world(db, tenant_id, seeds, goal)
    if not world.get("ids"):
        return steps, None
    acts = action_map.actions(db, tenant_id, user, catalog)
    p = _Planner(db, tenant_id, acts, world)
    out: list[dict[str, Any]] = []
    for s in steps:
        s = {**s, "entities": dict(s.get("entities") or {})}
        out += p.fill(s)
        out.append(s)
        p._after(s.get("intent_type") or "")
    info = {"customer": world.get("names", {}).get("party"), "stages": world.get("states") or {}, "records": world.get("ids") or {},
            "added": p.added, "found": p.found, "notes": world.get("notes") or []}
    return out, info


def repairs(db: Session, tenant_id: int, user, step: dict[str, Any], memory: dict[str, Any], n: int, reason: str = "") -> list[dict[str, Any]]:
    """A step that couldn't go ahead while running: the steps that would let it, offered as one fix."""
    if not step.get("intent_type"):
        return []
    world = _world(db, tenant_id, {k: v for k, v in (memory or {}).items() if k.endswith("_id") or k == "msisdn"}, "")
    if not world.get("ids"):
        return []
    acts = action_map.actions(db, tenant_id, user)
    p = _Planner(db, tenant_id, acts, world)
    probe = {**step, "entities": {k: v for k, v in (step.get("entities") or {}).items() if not (k.endswith("_id") and _empty(v))}}
    insert = p.fill(probe)
    if not insert:
        return []
    labels = ", then ".join(f"“{s['text']}”" for s in insert)
    return [{"id": "agent", "message": f"I can get step {n} going: {labels} first. Add {'them' if len(insert) > 1 else 'it'} and carry on?",
             "at": n, "insert": [{"intent_type": s["intent_type"], "entities": s["entities"], "text": s["text"], "added": True, "why": s["why"]}
                                 for s in insert]}]
