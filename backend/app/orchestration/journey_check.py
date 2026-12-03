"""The end-to-end check for one action run on its own.

When someone runs a single action on a record (approve this order, move SS-0004 to completed, create a quote for
this opportunity) it is checked against the record's journey first:

- where the record stands (its stage in its lifecycle - built-in records and the tenant's own record types alike);
- whether the action belongs there: the stages it starts from (the record lifecycle, action_map.EXTRA_NEEDS), a move
  of a custom record its state model has no transition for, a change to a record whose stage locks it;
- the steps the journey runs before it (the goal planner's own reasoning - Presales before a quote, approval before
  an order) - what would be skipped if it ran alone;
- what it does (the stage it moves, records it makes, automations and fulfilment it starts, whether it ends or
  charges something) and what normally comes next.

An action in its place runs as before and its response carries the assessment as guidance. An action out of place
does not run: the user gets the end-to-end journey to run instead (the agent's plan). A business administrator
(tenant admin) may override for that one run, with consent and a reason - the record is placed at a stage the action
starts from and the action runs in isolation; the override is in the audit trail and the record's state history.

    assess(db, tenant_id, user, code, entities) -> dict | None   (None: no record to check against)
    override(db, tenant_id, user, assessment, reason) -> context manager for the run
"""

from __future__ import annotations

import contextlib
from collections import deque
from typing import Any, Iterator

from sqlalchemy.orm import Session

from app.models.auth import User, UserRole
from app.orchestration import action_map, autonomy, goal_planner

# changes to a record's details (built-in: Update a record; the tenant's own types: update, link, attach)
EDITS = {"INT-29", "INT-152", "INT-155", "INT-157"}
# moves of a record to a stage it names (built-in: Move to another stage; own types: Move a record)
MOVES = {"INT-31": "INT-31", "INT-153": "INT-153"}
CUSTOM_MOVE = "INT-153"
# actions that only read, assign or note - they never break a journey
NEUTRAL = {"INT-32", "INT-33", "INT-154", "INT-156", "INT-71"}
_BAD = ("rejected", "feasibility_failed", "cancelled", "lost", "terminated", "superseded")


def _label(acts: dict[str, Any], code: str) -> str:
    a = acts.get(code)
    return a.label if a is not None else code


def _nice(state: str | None) -> str:
    return (state or "").replace("_", " ")


def _record(db: Session, tenant_id: int, code: str, a: action_map.Action | None, entities: dict[str, Any]) -> tuple[str, Any, Any] | None:
    """(entity type, record id, record) the action is aimed at - or None."""
    from app.crm_core import lifecycle_service

    if code in ("INT-152", "INT-155", "INT-157", "INT-153"):
        from app.crm_core import custom_record_service as records

        etype = lifecycle_service.normalize_entity_type(entities.get("entity_type"))
        try:
            if etype and records.is_custom(etype) and entities.get("entity_id") not in (None, ""):
                rt = records.get_type(db, tenant_id, etype)
                rec = records.get_record(db, tenant_id, rt, entities["entity_id"]) if rt else None
            elif entities.get("record_ref"):
                named = records.type_named(db, tenant_id, entities["record_type"]) if entities.get("record_type") else None
                rt, rec = records.find_record(db, tenant_id, entities["record_ref"], named.entity_type if named else None)
            else:
                return None
        except Exception:  # noqa: BLE001 - not found: the action says so itself
            return None
        return (rt.entity_type, rec.id, rec) if rec is not None else None
    entity = a.entity if a is not None and code not in EDITS and code not in MOVES else None
    if entity is None:
        etype = lifecycle_service.normalize_entity_type(entities.get("entity_type"))
        if etype and entities.get("entity_id") not in (None, ""):
            obj = lifecycle_service.get_record(db, tenant_id, etype, entities["entity_id"])
            return (etype, obj.id, obj) if obj is not None else None
        return None
    rid = entities.get(f"{entity}_id")
    if rid in (None, "") and entities.get("entity_type") == entity:
        rid = entities.get("entity_id")
    if rid in (None, ""):
        return None
    obj = lifecycle_service.get_record(db, tenant_id, entity, rid)
    return (entity, obj.id, obj) if obj is not None else None


def _custom_path(model, current: str, wanted: str) -> list[str] | None:
    """The states a custom record goes through to reach the wanted one by its state model (not counting where it is)."""
    seen, queue = {current}, deque([(current, [])])
    while queue:
        state, path = queue.popleft()
        for t in model.transitions:
            nxt = t.to_state
            if (t.from_state == state or (t.from_state == "*" and nxt != state)) and nxt not in seen:
                if nxt == wanted:
                    return path + [nxt]
                seen.add(nxt)
                queue.append((nxt, path + [nxt]))
    return None


def _wanted_state(model, entities: dict[str, Any]) -> str | None:
    import re

    text = str(entities.get("record_state") or entities.get("to_state") or entities.get("action") or "").strip()
    if not text:
        return None
    code = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    if code in model.states:
        return code
    by_label = next((s.code for s in model.states.values() if s.label.lower() == text.lower()), None)
    if by_label:
        return by_label
    return next((t.to_state for t in model.transitions if t.action == code), None)


def assess(db: Session, tenant_id: int, user: User, code: str | None, entities: dict[str, Any]) -> dict[str, Any] | None:
    from app.crm_core import lifecycle_service

    if not code or code in NEUTRAL:
        return None
    acts = action_map.actions(db, tenant_id, user)
    a = acts.get(code)
    target = _record(db, tenant_id, code, a, entities)
    if target is None:
        return None
    entity, rid, obj = target
    model = lifecycle_service.resolve_state_model(db, tenant_id, entity)
    current = lifecycle_service.effective_state(db, tenant_id, entity, obj)
    label_of = lambda s: lifecycle_service.state_def(model, s).label  # noqa: E731
    custom = lifecycle_service.is_custom(entity)
    name = getattr(obj, "number", None) or f"#{rid}"
    what = f"{entity.removeprefix('x_').replace('_', ' ').capitalize()} {name}"
    if custom:
        try:
            from app.crm_core import custom_record_service as records

            what = f"{records.label_of(db, tenant_id, entity)} {name}"
        except Exception:  # noqa: BLE001
            pass
    me = _label(acts, code) if a else code
    issues: list[str] = []
    before: list[dict[str, Any]] = []
    place_at: str | None = None  # the stage an override puts the record at before the action runs
    to_states: set[str] = set(a.to_states) if a else set()

    mover = CUSTOM_MOVE if custom else "INT-31"
    state_key = "record_state" if custom else "to_state"

    def move_step(s: str, why: str) -> dict[str, Any]:
        return {"intent_type": mover, "entities": {"entity_type": entity, "entity_id": rid, state_key: s},
                "text": f"Move {name} to {label_of(s)}", "why": why, "added": True}

    if code in MOVES:
        wanted = _wanted_state(model, entities)
        if wanted and wanted != current:
            to_states = {wanted}
            direct, _ = lifecycle_service.find_transition(db, tenant_id, entity, obj, None, wanted, UserRole.admin.value)
            if direct is not None and direct.intent_type and direct.intent_type in acts and direct.intent_type != code:
                owner = direct.intent_type
                issues.append(f"{what} reaches {label_of(wanted)} through “{_label(acts, owner)}” - that action runs the business steps "
                              "this stage needs")
                before.append({"intent_type": owner, "entities": {f"{entity}_id": rid}, "text": _label(acts, owner),
                               "why": f"“{_label(acts, owner)}” is how {what} reaches {label_of(wanted)}", "added": True, "instead": True})
            elif direct is None:
                path = _custom_path(model, current, wanted)
                issues.append(f"{what} is {label_of(current)} - its process doesn't go straight to {label_of(wanted)}"
                              + (f"; it goes through {', '.join(label_of(s) for s in path[:-1])} first" if path and len(path) > 1 else ""))
                for s in (path or [])[:-1]:
                    owner = next((t.intent_type for t in model.transitions if t.to_state == s and t.intent_type), None)
                    step = move_step(s, f"{what} reaches {label_of(wanted)} through {label_of(s)}")
                    if owner and owner in acts:  # a stage an action of its own leads to: that action, so its business steps run
                        step.update(intent_type=owner, text=_label(acts, owner), entities={f"{entity}_id": rid})
                    before.append(step)
    elif code in EDITS:
        if not lifecycle_service.state_def(model, current).editable:
            issues.append(f"{what} is {label_of(current)} - its details are locked at this stage")
            reopen = [t for t in model.transitions if t.from_state in (current, "*") and not t.intent_type
                      and lifecycle_service.state_def(model, t.to_state).editable and t.to_state != current]
            if reopen:
                before.append(move_step(reopen[0].to_state, f"{label_of(reopen[0].to_state)} lets its details change"))
    elif a is not None and a.from_states and current not in a.from_states and current not in to_states \
            and not str(a.target or "").startswith("@"):  # an action for any record (an approval decision) isn't tied to one stage
        starts = ", ".join(label_of(s) for s in sorted(a.from_states))
        issues.append(f"{what} is {label_of(current)} - “{me}” is done when it is {starts}")
        # the journey's own way there, from the planner (also adds what that record still needs)
        world = goal_planner._world(db, tenant_id, {f"{entity}_id": rid}, "")
        world.setdefault("ids", {})[f"{entity}_id"] = rid
        world.setdefault("states", {})[entity] = current
        p = goal_planner._Planner(db, tenant_id, acts, world)
        step = {"intent_type": code, "entities": {k: v for k, v in entities.items() if not str(k).startswith("_")}}
        try:
            before = [{**s, "entities": s.get("entities") or {}} for s in p.fill(step)]
        except Exception:  # noqa: BLE001 - no plan: the issue still stands
            before = []
        if entity != "party":
            path = action_map.stage_path(db, tenant_id, entity, current, a.from_states, avoid=code, acts=acts)
            # an override puts the record where the action starts: the last stage the journey would reach before it
            reached = current
            for intent in path or []:
                nxt = acts[intent].to_states - set(_BAD) if intent in acts else set()
                reached = next(iter(nxt & a.from_states), next(iter(nxt), reached))
            place_at = reached if reached in a.from_states else sorted(a.from_states)[0]

    # what it does
    effects: list[str] = []
    if to_states:
        good = [s for s in to_states if s not in _BAD] or list(to_states)
        effects.append(f"{what}: {label_of(place_at or current)} → {' or '.join(label_of(s) for s in good)}")
    for key in (a.makes if a else []):
        if key != f"{entity}_id":
            effects.append(f"Creates a {goal_planner._word(key)}")
    from app import capabilities

    try:
        flows = [getattr(f, "name", None) for f in capabilities.service("flows.after_intent")(db, tenant_id, code, "after")]
        if any(flows):
            effects.append("Runs automations: " + ", ".join(f for f in flows if f))
    except Exception:  # noqa: BLE001
        pass
    try:
        if capabilities.service("fulfillment.started_by")(db, tenant_id, code):
            effects.append("Starts the fulfilment plan (work orders, provisioning, activation)")
    except Exception:  # noqa: BLE001
        pass
    level, why = autonomy.step_risk(code, entities, "", me)
    if code in autonomy.ENDS or code in autonomy.MONEY or code in autonomy.OUTSIDE:
        effects.append(f"Hard to undo: {why}")

    # what normally comes next
    after: list[str] = []
    if a is not None and not custom:
        for frm, to, intent in action_map._transitions(db, tenant_id).get(entity, []):
            if (frm in to_states or frm == "*") and intent != code and intent in acts and intent not in autonomy.ENDS and to not in _BAD:
                if _label(acts, intent) not in after and frm != "*":
                    after.append(_label(acts, intent))
    elif custom:
        nxt = set(to_states) or {current}
        after = list(dict.fromkeys(f"Move to {label_of(t.to_state)}" for t in model.transitions if t.from_state in nxt))[:4]

    skipped = [s.get("text") or _label(acts, s.get("intent_type") or "") for s in before]
    if issues and skipped:
        effects.append("Run on its own, it skips: " + ", ".join(skipped))
    this = {"intent_type": code, "entities": {k: v for k, v in entities.items() if not str(k).startswith("_")}, "text": me}
    admin = user.role in (UserRole.admin, UserRole.platform_admin)
    return {
        "intent_type": code, "action": me,
        "record": {"entity_type": entity, "entity_id": rid, "label": what, "stage": current, "stage_label": label_of(current)},
        "in_journey": not issues, "issues": issues,
        "before": [{"intent_type": s.get("intent_type"), "text": s.get("text") or _label(acts, s.get("intent_type") or ""), "why": s.get("why") or ""}
                   for s in before],
        "after": after[:4], "effects": effects,
        "journey": [s["text"] for s in before] + [me] + after[:2],
        # the end-to-end way, as agent steps (POST /api/agent/run)
        "steps": ([{**s, "added": True} for s in before] + ([] if any(s.get("instead") for s in before) else [this])) if issues else [],
        "can_override": bool(issues) and admin,
        "place_at": place_at, "place_at_label": label_of(place_at) if place_at else None,
        "waits": level == autonomy.CONFIRM,
    }


def outcome_of_try(db: Session, tenant_id: int, check: dict[str, Any]) -> str:
    """Read while a tried run is still in place - where it left the record:
    "along"  - moved by a move the tenant's process has from where it stood (an automation of theirs counts): in its journey;
    "stayed" - its stage didn't change (a check, a note, a record alongside): it runs, the journey is advice;
    "jumped" - to a stage its process has no move to from there: held back (a business administrator may override)."""
    from app.crm_core import lifecycle_service

    rec = check["record"]
    obj = lifecycle_service.get_record(db, tenant_id, rec["entity_type"], rec["entity_id"])
    if obj is None:
        return "stayed"
    now = lifecycle_service.effective_state(db, tenant_id, rec["entity_type"], obj)
    if now == rec["stage"]:
        # a change of details to a record its stage locks is the one stay that is held
        return "jumped" if check["intent_type"] in EDITS else "stayed"
    model = lifecycle_service.resolve_state_model(db, tenant_id, rec["entity_type"])
    return "along" if any(t.from_state in (rec["stage"], "*") and t.to_state == now for t in model.transitions) else "jumped"


def message(check: dict[str, Any]) -> str:
    parts = [*check["issues"]]
    if check["before"]:
        parts.append("End to end it goes: " + " → ".join(check["journey"]))
    if check["can_override"]:
        parts.append("As a business administrator you can run it on its own anyway - say why and confirm.")
    else:
        parts.append("Run the whole journey instead, or ask a business administrator to override.")
    return " ".join(p if p.endswith(".") else p + "." for p in parts)


@contextlib.contextmanager
def override(db: Session, tenant_id: int, user: User, check: dict[str, Any], reason: str, execution_id: int | None) -> Iterator[None]:
    """A business administrator's consented run of one action outside its journey: the record is placed at the stage
    the action starts from, its stage doesn't lock it, and a move its process has no transition for is allowed - for
    this run only. Recorded in the audit trail."""
    from app.crm_core import lifecycle_service
    from app.data_intelligence import event_bus

    if user.role not in (UserRole.admin, UserRole.platform_admin):
        raise PermissionError("Only a business administrator can run an action outside its journey")
    rec = check["record"]
    placed = None
    if check.get("place_at") and check["place_at"] != rec["stage"]:
        obj = lifecycle_service.get_record(db, tenant_id, rec["entity_type"], rec["entity_id"])
        if obj is not None:
            placed = lifecycle_service.set_state(db, tenant_id, rec["entity_type"], obj, check["place_at"], "journey_override")
    if execution_id:  # in the intent's own audit trail, with who consented and why
        event_bus.publish(db, execution_id, "journey.override", {
            "intent_type": check["intent_type"], "entity_type": rec["entity_type"], "entity_id": rec["entity_id"], "stage": rec["stage"],
            "issues": check["issues"], "skipped": [b["text"] for b in check["before"]], "placed_at": placed["to_state"] if placed else None,
            "by_user_id": user.id, "reason": reason})
    token = lifecycle_service.journey_override.set({"by": user.id, "reason": reason, "record": (rec["entity_type"], rec["entity_id"])})
    try:
        yield
    finally:
        lifecycle_service.journey_override.reset(token)
