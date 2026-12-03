"""Switching off, rolling back and restoring ONE use case of a committed use
case set (orchestration/use_cases.py) - without touching anything else that
runs.

    the use case's footprint      what its commit put on the map, read back from the set's analysis
                                  and the map version: hand-offs it added, delta steps it placed in
                                  a process, the pieces it built (flows, approvals, assignments,
                                  pages) and its own new actions (FLOW-n steps)
          minus what is shared    anything another use case that is on - in this set or any other
                                  committed set - also relies on, and BRT's own process steps: kept
          ──► conflicts           what taking the rest away would disturb, each with the fix it
                                  proposes (the default) and the alternatives:
                                    dead end        a step left with no next step -> bridge it
                                    replaced        a BRT hand-off the use case replaced -> put it back
                                    dependents      other flows / pages that start its flows -> keep it, or
                                                    switch them off too
                                    edited          a built flow changed in Flow Studio since -> off, or keep
                                    in flight       runs waiting in its flows -> let them finish, or cancel
                                    page data       fields it added hold data -> hide them (data kept), or keep
                                  approvals in progress and assigned records are reported (they finish
                                  as they are)
          ──► regression check    every other use case that is on, checked against the result: its
                                  hand-offs, steps and pieces must all still be there - else it is blocked
          ──► a map version       the change is a new draft version made from the one running (or the
                                  set's own draft, edited in place) - activated in one transaction by
                                  function_map.activate; undone by activating the previous version, or
                                  by restore (which puts back exactly what was taken)

Switched-off pieces are never deleted: they stay, inactive, in the version's
build ("off"), recorded under picture["switched_off"][key] so activation can
apply the page changes and cascades and restore can put everything back.
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any

from sqlalchemy.orm import Session

MODES = {"switch_off": "off", "rollback": "rolled_back"}
OFF_STATES = ("off", "rolled_back")
_GRACE_SECONDS = 120  # a built flow saved within this of its build was not edited afterwards

# what undoes a page change: (forward op -> its reverse)
_PAGE_UNDO = {"add_field": "hide", "show": "hide", "mandatory": "optional", "add_button": "remove_button", "add_text": "remove_text",
              "on_event": "clear_event"}


class RollbackError(ValueError):
    pass


# ---------------------------------------------------------------- reading the set


def state(case: dict[str, Any]) -> str:
    return (case.get("switch") or {}).get("state") or "on"


def is_on(case: dict[str, Any]) -> bool:
    return state(case) not in OFF_STATES


def _owner(rid: str) -> str:
    return rid.rsplit(".", 1)[0] if "." in rid else rid


def _cases(s) -> list[dict[str, Any]]:
    try:
        out = json.loads(s.use_cases_json or "[]")
    except ValueError:
        return []
    return out if isinstance(out, list) else []


def _analyses(s) -> list[dict[str, Any]]:
    try:
        out = json.loads(s.analysis_json or "[]")
    except ValueError:
        return []
    return [a for a in out if isinstance(a, dict)] if isinstance(out, list) else []


def _key(set_id: int, case_id: str) -> str:
    return f"{set_id}:{case_id}"


def _request(a: dict[str, Any]) -> str:
    return "\n".join(s["text"] for s in (a.get("builder") or {}).get("steps") or [])


def _build_of(pic: dict[str, Any], a: dict[str, Any]) -> dict[str, Any] | None:
    """The build an analysis was staged as - by its name and its original request."""
    req = _request(a)
    if not req:
        return None
    found = [b for b in pic.get("builds") or [] if isinstance(b, dict) and b.get("name") == a.get("name")
             and (b.get("origin_request") or b.get("request")) == req]
    return found[-1] if found else None


def _process_key(pic: dict[str, Any], a: dict[str, Any], b: dict[str, Any] | None) -> str | None:
    pl = a.get("placement") or {}
    if pl.get("mode") == "append":
        return pl.get("process_key")
    if b is not None and (b.get("placement") or {}).get("process_key"):
        return b["placement"]["process_key"]
    o = next((o for o in pic.get("processes") or [] if isinstance(o, dict) and o.get("label") == pl.get("label")), None)
    return o["key"] if o else None


def _component_of(cid: str, n: int) -> bool:
    return bool(re.match(rf"^c{n}(?!\d)", str(cid or "")))


def _items(pic: dict[str, Any], analyses: list[dict[str, Any]], case: dict[str, Any]) -> dict[str, Any]:
    """What one use case has on the map: {links, steps (every step it names), delta (steps it added),
    pieces: [{build, n, kind, text, owners, made, pending}]}."""
    cid = case["id"]
    delta_codes = {st["intent"] for st in (case.get("mapping") or {}).get("steps") or [] if st.get("intent") and st.get("status") == "delta"}
    out: dict[str, Any] = {"links": [], "steps": [], "delta": [], "pieces": []}
    for a in analyses:
        owners_of = lambda reqs: {_owner(r) for r in reqs or []}  # noqa: E731
        mine_here = any(_owner(r["id"]) == cid for r in a.get("requirements") or [] if isinstance(r, dict) and r.get("id"))
        if not mine_here:
            continue
        b = _build_of(pic, a)
        pkey = _process_key(pic, a, b)
        for link in a.get("links") or []:
            owners = owners_of(link.get("requirements")) or ({cid} if str(link.get("why") or "").startswith(f"{cid}:") else set())
            if cid in owners:
                out["links"].append({"from": link["from"], "to": link["to"], "kind": link.get("kind") or "next",
                                     "replaces_existing": bool(link.get("replaces_existing")), "owners": owners})
        for st in a.get("steps") or []:
            if cid in owners_of(st.get("requirements")) and pkey:
                out["steps"].append((pkey, st["code"]))
                if st["code"] in delta_codes or (a.get("placement") or {}).get("mode") == "new":
                    out["delta"].append((pkey, st["code"]))
        for n, piece in enumerate(a.get("pieces") or [], start=1):
            owners = owners_of(piece.get("requirements"))
            if cid not in owners:
                continue
            made = [m for m in (b.get("made") or []) if _component_of(m.get("component"), n)] if b is not None else []
            out["pieces"].append({"build": b.get("id") if b else None, "n": n, "kind": piece.get("kind") or "", "text": piece.get("text") or "",
                                  "owners": owners, "made": made, "pending": b is not None and b.get("status") != "built",
                                  "process_key": pkey, "built_at": b.get("built_at") if b else None})
    return out


def _claims(db: Session, tenant_id: int, pic: dict[str, Any], skip: tuple[int, str]) -> tuple[dict[str, set], dict[Any, list[str]]]:
    """Everything the use cases that are on (every committed set) rely on - and who relies on it."""
    from app.models.use_cases import UseCaseSet

    claims: dict[str, set] = {"links": set(), "steps": set(), "made": set()}
    who: dict[Any, list[str]] = {}
    for s in db.query(UseCaseSet).filter(UseCaseSet.tenant_id == tenant_id, UseCaseSet.status.in_(("committed", "live"))):
        analyses = _analyses(s)
        if not analyses:
            continue
        for case in _cases(s):
            if (s.id, case.get("id")) == skip or not is_on(case):
                continue
            label = f"{case['id']} “{case.get('title')}” ({s.name})"
            items = _items(pic, analyses, case)
            for link in items["links"]:
                k = ("link", link["from"], link["to"], link["kind"])
                claims["links"].add(k[1:])
                who.setdefault(k, []).append(label)
            for pkey, code in items["steps"]:
                claims["steps"].add((pkey, code))
                who.setdefault(("step", pkey, code), []).append(label)
            for p in items["pieces"]:
                for m in p["made"]:
                    claims["made"].add((m["kind"], m["id"]))
                    who.setdefault(("made", m["kind"], m["id"]), []).append(label)
                if p["pending"] and p["build"]:
                    who.setdefault(("pending", p["build"], p["n"]), []).append(label)
                    claims.setdefault("pending", set()).add((p["build"], p["n"]))
    return claims, who


# ---------------------------------------------------------------- the version to change


def _target(db: Session, tenant_id: int, s):
    """(the version the change is made from, edited in place?) - the set's own draft while it is one, else the version running."""
    from app.orchestration import function_map

    if s.version_id:
        try:
            v = function_map._get(db, tenant_id, s.version_id)
        except LookupError:
            v = None
        if v is not None and v.status == "draft":
            return v, True
    active = function_map._active(db, tenant_id)
    if active is None:
        raise RollbackError("No Functional Map version is running, so there is nothing of this use case live to switch off")
    return active, False


def _labels(db: Session, tenant_id: int) -> dict[str, str]:
    from app.intent_engine import intent_registry

    return {e["code"]: e["label"] for e in intent_registry.all_intents(db, tenant_id)}


def _undo_ops(ops: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for o in ops:
        kind = o.get("op")
        if kind in ("add_field", "show", "mandatory") and o.get("key"):
            out.append({"op": _PAGE_UNDO[kind], "key": o["key"]})
        elif kind == "readonly" and o.get("key"):
            out.append({"op": "readonly", "key": o["key"], "value": False})
        elif kind == "add_button" and o.get("label"):
            out.append({"op": "remove_button", "label": o["label"]})
        elif kind == "add_text" and o.get("text"):
            out.append({"op": "remove_text", "text": o["text"]})
        elif kind == "on_event":
            out.append({"op": "clear_event", "event": o.get("event") or "after_save"})
    return out


def _page_specs(db: Session, tenant_id: int, b: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """{component id: page spec} of a build, designed again (the ops it applied)."""
    from app.orchestration import function_map

    try:
        bp = function_map._redesign(db, tenant_id, b)
    except Exception:  # noqa: BLE001 - without the design the page is reported, not changed
        return {}
    return {c["id"]: c["spec"] for c in bp.get("components") or [] if c["kind"] == "page"}


def _remap(key: str, gone: int) -> str | None:
    """A component / answer key after builder step `gone` is taken out: later steps move up one."""
    m = re.match(r"^c(\d+)(?!\d)(.*)$", key)
    if not m:
        return key
    n = int(m.group(1))
    if n == gone:
        return None
    return f"c{n - 1}{m.group(2)}" if n > gone else key


# ---------------------------------------------------------------- working it out


def _work(db: Session, tenant_id: int, s, case_id: str, mode: str, resolutions: dict[str, str], pic: dict[str, Any],
          in_place: bool) -> dict[str, Any]:
    from app.models.approval import ApprovalChainInstance, ApprovalStatus
    from app.models.custom_fields import CustomFieldDefinition, CustomFieldValue
    from app.models.flows import FlowDefinition, FlowRun
    from app.models.pages import PageLayout
    from app.orchestration import function_map

    if mode not in MODES:
        raise RollbackError("mode must be switch_off or rollback")
    cases = _cases(s)
    case = next((c for c in cases if c.get("id") == case_id), None)
    if case is None:
        raise LookupError(f"There is no use case {case_id} in “{s.name}”")
    if not is_on(case):
        raise RollbackError(f"{case_id} is already {'switched off' if state(case) == 'off' else 'rolled back'} - restore it first")
    if s.status not in ("committed", "live"):
        raise RollbackError("Nothing of this set is on the map yet - edit or remove the use case, then commit")
    analyses = _analyses(s)
    original, pic = pic, copy.deepcopy(pic)
    names = _labels(db, tenant_id)
    nm = lambda c: names.get(c, c)  # noqa: E731
    mine = _items(pic, analyses, case)
    claims, who = _claims(db, tenant_id, pic, (s.id, case_id))
    siblings_on = {c["id"] for c in cases if c.get("id") != case_id and is_on(c)}
    key = _key(s.id, case_id)
    record: dict[str, Any] = {"key": key, "set": s.id, "set_name": s.name, "use_case": case_id, "title": case.get("title"), "mode": mode,
                              "links": [], "steps": [], "bridges": [], "processes": [], "pages": [], "also_off": [], "cancel_runs": [],
                              "pending": [], "builds_removed": []}
    removes: list[dict[str, str]] = []
    keeps: list[dict[str, str]] = []
    conflicts: list[dict[str, Any]] = []

    def decide(cid: str, kind: str, severity: str, text: str, options: list[tuple[str, str]], default: str) -> str:
        chosen = resolutions.get(cid) if resolutions.get(cid) in [v for v, _ in options] else default
        conflicts.append({"id": cid, "kind": kind, "severity": severity, "text": text, "options": [{"value": v, "label": label} for v, label in options],
                          "default": default, "chosen": chosen})
        return chosen

    def note(cid: str, kind: str, text: str) -> None:
        conflicts.append({"id": cid, "kind": kind, "severity": "info", "text": text, "options": [], "default": None, "chosen": None})

    vanilla_steps = {p["key"]: set(p["steps"]) for p in function_map.PROCESSES}
    edges = pic.setdefault("edges", [])
    overrides = pic.setdefault("processes", [])
    builds = {b.get("id"): b for b in pic.get("builds") or [] if isinstance(b, dict)}

    # 1. the hand-offs it added
    removed_links: list[tuple[str, str]] = []
    for link in mine["links"]:
        lk = (link["from"], link["to"], link["kind"])
        if lk in claims["links"] or (link["owners"] & siblings_on):
            users = who.get(("link", *lk), []) + [f"{o} ({s.name})" for o in sorted(link["owners"] & siblings_on)]
            keeps.append({"text": f"Hand-off {nm(lk[0])} → {nm(lk[1])}", "why": "also used by " + ", ".join(dict.fromkeys(users))})
            continue
        edge = next((e for e in edges if e.get("source") == lk[0] and e.get("target") == lk[1] and e.get("kind", "next") == lk[2]), None)
        if edge is None:
            continue
        edges.remove(edge)
        record["links"].append(edge)
        removed_links.append((lk[0], lk[1]))
        removes.append({"kind": "hand-off", "text": f"{nm(lk[0])} → {nm(lk[1])} is no longer offered"})
        if link["replaces_existing"]:
            original = [e for e in function_map._vanilla_edges() if e["source"] == lk[0] and e.get("kind", "next") == lk[2]]
            missing = [e for e in original if not any(x.get("source") == e["source"] and x.get("target") == e["target"] for x in edges)]
            if missing:
                chosen = decide(f"replaced:{lk[0]}:{lk[1]}", "replaced", "decision",
                                f"{case_id} replaced BRT's hand-off after “{nm(lk[0])}” ({', '.join(nm(e['target']) for e in missing)}). Taking it away "
                                "leaves that step without its original next step.",
                                [("restore", "Put BRT's original hand-off back"), ("leave", "Leave it without one")], "restore")
                if chosen == "restore":
                    for e in missing:
                        added = {"source": e["source"], "target": e["target"], "kind": e.get("kind", "next"), "why": e.get("why") or ""}
                        edges.append(added)
                        record["bridges"].append(added)

    # 2. the steps it placed in its process
    removed_steps: dict[str, set[str]] = {}
    for pkey, code in dict.fromkeys(mine["delta"]):
        if code in vanilla_steps.get(pkey, set()):
            continue  # BRT's own step - never taken out
        if (pkey, code) in claims["steps"]:
            keeps.append({"text": f"Step “{nm(code)}” in its process", "why": "also used by " + ", ".join(dict.fromkeys(who.get(("step", pkey, code), [])))})
            continue
        o = next((o for o in overrides if isinstance(o, dict) and o.get("key") == pkey), None)
        if o is None or code not in o.get("steps", []):
            continue
        record["steps"].append({"process_key": pkey, "code": code, "index": o["steps"].index(code)})
        o["steps"] = [c for c in o["steps"] if c != code]
        removed_steps.setdefault(pkey, set()).add(code)
        removes.append({"kind": "step", "text": f"“{nm(code)}” leaves the process"})

    # 3. the pieces it built (or that are staged to be built)
    off_by_build: dict[str, list[dict[str, Any]]] = {}
    pending_out: dict[str, list[int]] = {}
    flow_ids: list[int] = []
    for p in mine["pieces"]:
        shared_with = p["owners"] & siblings_on
        made_keys = [(m["kind"], m["id"]) for m in p["made"]]
        others = [x for k in made_keys if k in claims["made"] for x in who.get(("made", *k), [])]
        if p["pending"] and (p["build"], p["n"]) in claims.get("pending", set()):
            others += who.get(("pending", p["build"], p["n"]), [])
        if shared_with or others:
            keeps.append({"text": p["text"][:120], "why": "also carries " + ", ".join(dict.fromkeys([*sorted(shared_with), *others]))})
            continue
        if p["pending"]:
            pending_out.setdefault(p["build"], []).append(p["n"])
            removes.append({"kind": "staged piece", "text": f"Not built when the version goes live: {p['text'][:120]}"})
            continue
        if not p["made"]:
            continue
        keep_piece = False
        b = builds.get(p["build"]) or {}
        page_specs = None
        for m in p["made"]:
            if m["kind"] == "flow":
                flow = db.get(FlowDefinition, m["id"])
                if flow is None or flow.tenant_id != tenant_id:
                    continue
                code = f"FLOW-{flow.id}"
                deps = [f for f in db.query(FlowDefinition).filter(FlowDefinition.tenant_id == tenant_id, FlowDefinition.is_active.is_(True),
                                                                    FlowDefinition.id != flow.id)
                        if f.trigger_intent_type == code or f'"{code}"' in (f.graph_json or "")]
                deps = [f for f in deps if (("flow", f.id) not in {(x["kind"], x["id"]) for q in mine["pieces"] for x in q["made"]})]
                pages = [r.page_key for r in db.query(PageLayout).filter(PageLayout.tenant_id == tenant_id, PageLayout.is_active.is_(True))
                         if f'"{code}"' in (r.layout_json or "")]
                own_page = any(x["kind"] == "page" for q in mine["pieces"] for x in q["made"])
                if deps or (pages and not own_page):
                    chosen = decide(f"dependents:{flow.id}", "dependents", "decision",
                                    f"“{flow.name}” is started by other parts of the system: "
                                    + ", ".join([*(f"flow “{f.name}”" for f in deps), *(f"a button on page {k}" for k in pages if not own_page)])
                                    + ". Switching it off would leave them pointing at an action that is off.",
                                    [("keep", "Keep this flow running (the rest of the use case still goes)"),
                                     ("cascade", "Switch those flows off too")], "keep")
                    if chosen == "keep":
                        keep_piece = True
                        keeps.append({"text": f"Flow “{flow.name}”", "why": "other flows or pages start it - kept as you chose"})
                        break
                    for f in deps:
                        record["also_off"].append(f.id)
                        removes.append({"kind": "flow", "text": f"Flow “{f.name}” is switched off with it (cascade)"})
                built_at = p.get("built_at")
                if built_at and flow.updated_at and (flow.updated_at.isoformat(timespec="seconds") > built_at) and \
                        (flow.updated_at - _parse(built_at)).total_seconds() > _GRACE_SECONDS:
                    chosen = decide(f"edited:{flow.id}", "edited", "decision",
                                    f"“{flow.name}” was changed in Flow Studio after the use case built it (on {flow.updated_at:%d %b %Y %H:%M}).",
                                    [("off", "Switch it off with the use case"), ("keep", "Keep it running as a Flow Studio flow of its own")], "off")
                    if chosen == "keep":
                        keep_piece = True
                        keeps.append({"text": f"Flow “{flow.name}”", "why": "edited since it was built - kept as you chose"})
                        break
                waiting = db.query(FlowRun).filter(FlowRun.tenant_id == tenant_id, FlowRun.flow_id == flow.id, FlowRun.status == "waiting").count()
                if waiting:
                    chosen = decide(f"in_flight:{flow.id}", "in_flight", "decision",
                                    f"{waiting} run(s) of “{flow.name}” are waiting (a timer or an approval) on live records.",
                                    [("finish", "Let them finish as they started - new runs stop"), ("cancel", "Cancel them now")], "finish")
                    if chosen == "cancel":
                        record["cancel_runs"].append(flow.id)
                flow_ids.append(flow.id)
            elif m["kind"] == "approval":
                pending = db.query(ApprovalChainInstance).filter(ApprovalChainInstance.tenant_id == tenant_id, ApprovalChainInstance.template_id == m["id"],
                                                                 ApprovalChainInstance.status == ApprovalStatus.pending).count()
                if pending:
                    note(f"approvals:{m['id']}", "in_flight", f"{pending} approval(s) under “{m.get('name')}” are in progress - they finish under it; "
                                                               "new requests no longer go to it.")
            elif m["kind"] == "assignment":
                note(f"assignment:{m['id']}", "assignment", f"Records already assigned by “{m.get('name')}” keep their owners; new ones are "
                                                            "assigned by the rules that remain.")
            elif m["kind"] == "page":
                if page_specs is None:
                    page_specs = _page_specs(db, tenant_id, b)
                spec = copy.deepcopy(page_specs.get(m.get("component")) or {})
                for op in spec.get("ops") or []:  # a button that starts one of the build's own flows: by its flow, as built
                    if op.get("flow_component"):
                        built = next((x for x in b.get("made") or [] if x.get("component") == op["flow_component"] and x.get("kind") == "flow"), None)
                        op.pop("flow_component")
                        if built is not None:
                            op["intent"] = f"FLOW-{built['id']}"
                spec["ops"] = [op for op in spec.get("ops") or [] if op.get("op") != "add_button" or op.get("intent")]
                undo = _undo_ops(spec.get("ops") or [])
                fields = [o["key"] for o in spec.get("ops") or [] if o.get("op") == "add_field" and o.get("key")]
                held = 0
                if fields:
                    ids = [d.id for d in db.query(CustomFieldDefinition).filter(CustomFieldDefinition.tenant_id == tenant_id,
                                                                                CustomFieldDefinition.key.in_(fields))]
                    held = db.query(CustomFieldValue).filter(CustomFieldValue.field_id.in_(ids or [-1]), CustomFieldValue.value.isnot(None),
                                                             CustomFieldValue.value != "").count()
                text = (f"Page {m.get('name') or m['id']}: " + (f"the field(s) {', '.join(fields)} hold data on {held} record(s). " if held else "")
                        + "Page changes are not versioned - they are reversed on the page itself.")
                chosen = decide(f"page:{m['id']}:{m.get('component')}", "page", "decision", text,
                                [("hide", "Hide what it added (fields hidden, data kept; its buttons and texts removed)"),
                                 ("keep", "Leave the page as it is")], "hide")
                if chosen == "hide" and undo:
                    record["pages"].append({"page_key": spec.get("page_key") or m["id"], "entity_type": spec.get("entity_type"),
                                            "segment": spec.get("segment"), "undo": undo, "redo": spec.get("ops") or []})
                    removes.append({"kind": "page", "text": f"Page {m.get('name') or m['id']}: what it added is hidden (data kept)"})
        if keep_piece:
            continue
        off_by_build.setdefault(p["build"], []).append({"n": p["n"], "made": p["made"]})
        for m in p["made"]:
            if m["kind"] != "page":
                removes.append({"kind": m["kind"], "text": f"{m['kind'].capitalize()} “{m.get('name')}” is switched off (kept, to restore)"})

    # its own new actions (journey flows started by name) leave its process with their flows
    off_flows = {m["id"] for es in off_by_build.values() for e in es for m in e["made"] if m["kind"] == "flow"}
    for fid in [f for f in flow_ids if f in off_flows]:
        code = f"FLOW-{fid}"
        for o in overrides:
            if isinstance(o, dict) and code in o.get("steps", []):
                record["steps"].append({"process_key": o["key"], "code": code, "index": o["steps"].index(code)})
                o["steps"] = [c for c in o["steps"] if c != code]
                removed_steps.setdefault(o["key"], set()).add(code)

    # the built pieces move to the build's "off" list - activation switches them off; restore moves them back
    for bid, entries in off_by_build.items():
        b = builds.get(bid)
        if b is None:
            continue
        gone = {(m["kind"], m["id"]) for e in entries for m in e["made"]}
        b["made"] = [m for m in b.get("made") or [] if (m["kind"], m["id"]) not in gone]
        b.setdefault("off", []).append({"key": key, "components": sorted({m["component"] for e in entries for m in e["made"]}),
                                        "made": [m for e in entries for m in e["made"]]})

    # pieces staged but not built yet: taken out of the build (the rest is designed as before)
    for bid, ns in pending_out.items():
        b = builds.get(bid)
        if b is None:
            continue
        b.setdefault("origin_request", b.get("request"))
        steps = list(b.get("steps") or [])
        for n in sorted(ns, reverse=True):
            if 0 < n <= len(steps):
                record["pending"].append({"build": bid, "n": n, "step": steps[n - 1]})
                steps.pop(n - 1)
                b["graphs"] = {k2: v for k, v in (b.get("graphs") or {}).items() if (k2 := _remap(k, n))}
                b["answers"] = {k2: v for k, v in (b.get("answers") or {}).items() if (k2 := _remap(k, n))}
        record["pending"].sort(key=lambda x: x["n"])
        if steps:
            b["steps"] = steps
            b["request"] = "\n".join(st["text"] for st in steps)
        else:
            record["builds_removed"].append(b)
            pic["builds"] = [x for x in pic.get("builds") or [] if x is not b]

    # a process of its own left with nothing in it goes with it
    brt_keys = {p["key"] for p in function_map.PROCESSES}
    for o in list(overrides):
        if isinstance(o, dict) and o.get("key") in removed_steps and o["key"] not in brt_keys and not o.get("steps"):
            overrides.remove(o)
            record["processes"].append(o)
            removes.append({"kind": "process", "text": f"Process “{o.get('label') or o['key']}” is taken off the map (nothing left in it)"})

    # dead ends: a step whose way forward went through what was taken out
    next_edges = [(e["source"], e["target"]) for e in edges if e.get("kind", "next") == "next"]
    for pkey, codes in removed_steps.items():
        o = next((o for o in overrides if o.get("key") == pkey), None)
        remaining = set(o["steps"]) if o else vanilla_steps.get(pkey, set())
        for a_, s_ in removed_links:
            if s_ not in codes or a_ not in remaining or any(src == a_ for src, _ in next_edges):
                continue
            onward = [t for (src, t) in [*removed_links, *next_edges] if src == s_ and t in remaining and t != a_]
            for b_ in dict.fromkeys(onward):
                chosen = decide(f"bridge:{a_}:{b_}", "dead_end", "decision",
                                f"After “{nm(a_)}” the process went on through “{nm(s_)}” to “{nm(b_)}”. Without {case_id}, “{nm(a_)}” has no next step.",
                                [("bridge", f"Link “{nm(a_)}” straight to “{nm(b_)}”"), ("leave", "Leave it as the end of the process")], "bridge")
                if chosen == "bridge":
                    added = {"source": a_, "target": b_, "kind": "next", "why": f"Bridged when {case_id} of {s.name} was switched off"}
                    edges.append(added)
                    next_edges.append((a_, b_))
                    record["bridges"].append(added)

    # copies of the version in other drafts would bring it back if activated as they are
    if not in_place:
        from app.models.function_map import FunctionMapVersion

        made_ids = {(m["kind"], m["id"]) for e in off_by_build.values() for x in e for m in x["made"]}
        drafts = []
        for v in db.query(FunctionMapVersion).filter(FunctionMapVersion.tenant_id == tenant_id, FunctionMapVersion.status == "draft"):
            vb = function_map._read(v).get("builds") or []
            if made_ids & {(m.get("kind"), m.get("id")) for b in vb if isinstance(b, dict) for m in b.get("made") or []}:
                drafts.append(f"v{v.number}" + (f".{v.revision}" if v.revision else ""))
        if drafts:
            note("drafts", "drafts", f"Draft map version(s) {', '.join(drafts)} still have {case_id} in them - activating one of them as it is "
                                     "switches it back on.")
    if (json.loads(s.tests_json or "{}") or {}).get("manual"):
        note("tests", "tests", "The set's test cases still include it - they are marked out of date; generate them again.")

    # the regression check: every other use case that is on keeps everything it relies on
    regressions = _regressions(original, pic, claims, who)
    for r in regressions:
        conflicts.append({"id": f"regression:{len(conflicts)}", "kind": "regression", "severity": "blocker", "text": r, "options": [],
                          "default": None, "chosen": None})
    checked = sum(1 for k in who if k[0] in ("link", "step", "made"))
    if not removes and not record["bridges"]:
        note("nothing", "nothing", f"Nothing of {case_id} is on its own on the map - all it uses is shared or BRT's own. It is only marked "
                                   f"{'switched off' if mode == 'switch_off' else 'rolled back'} and left out of future commits.")
    return {"picture": pic, "record": record, "removes": removes, "keeps": keeps, "conflicts": conflicts,
            "regression": {"checked": checked, "use_cases": len({x for v in who.values() for x in v}), "broken": regressions},
            "case": case, "cases": cases}


def _parse(iso: str):
    import datetime as dt

    return dt.datetime.fromisoformat(iso)


def _regressions(original: dict[str, Any], pic: dict[str, Any], claims: dict[str, set], who: dict[Any, list[str]]) -> list[str]:
    """What another use case that is on relied on - and was there before - that the result no longer has."""
    from app.orchestration import function_map

    def facts(p: dict[str, Any]) -> tuple[set, dict[str, set], set]:
        edges = {(e.get("source"), e.get("target"), e.get("kind", "next")) for e in p.get("edges") or [] if isinstance(e, dict)}
        processes = {x["key"]: set(x["steps"]) for x in function_map.merged_processes(p.get("processes") or [])}
        made = {(m.get("kind"), m.get("id")) for b in p.get("builds") or [] if isinstance(b, dict) for m in b.get("made") or []}
        return edges, processes, made

    e0, p0, m0 = facts(original)
    e1, p1, m1 = facts(pic)
    out = []
    for lk in claims["links"]:
        if lk in e0 and lk not in e1:
            out.append(f"Hand-off {lk[0]} → {lk[1]} that {', '.join(who.get(('link', *lk), []))} relies on would be gone")
    for pkey, code in claims["steps"]:
        if code in p0.get(pkey, set()) and code not in p1.get(pkey, set()):
            out.append(f"Step {code} that {', '.join(who.get(('step', pkey, code), []))} relies on would leave its process")
    for k in claims["made"]:
        if k in m0 and k not in m1:
            out.append(f"{k[0].capitalize()} {k[1]} that {', '.join(who.get(('made', *k), []))} relies on would be switched off")
    return out


# ---------------------------------------------------------------- the API


def _report(db: Session, tenant_id: int, s, work: dict[str, Any], v, in_place: bool) -> dict[str, Any]:
    from app.orchestration import function_map

    blockers = [c for c in work["conflicts"] if c["severity"] == "blocker"]
    engines = None
    if not in_place:
        try:
            engines = function_map.plan(db, tenant_id, function_map._picture_of(function_map._view(db, tenant_id, work["picture"])[0]))
        except Exception as exc:  # noqa: BLE001 - shown, never fatal to the preview
            engines = {"changes": [], "problems": [{"text": f"The map couldn't be worked out: {exc}"}]}
    return {"use_case": {"id": work["case"]["id"], "title": work["case"].get("title"), "state": state(work["case"])},
            "mode": work["record"]["mode"], "version": {"id": v.id, "label": f"v{v.number}" + (f".{v.revision}" if v.revision else ""),
                                                        "name": v.name, "status": v.status},
            "in_place": in_place, "removes": work["removes"], "keeps": work["keeps"], "conflicts": work["conflicts"],
            "decisions": sum(1 for c in work["conflicts"] if c["severity"] == "decision"), "regression": work["regression"],
            "map": engines, "ready": not blockers}


def plan(db: Session, tenant_id: int, s, case_id: str, mode: str = "switch_off", resolutions: dict[str, str] | None = None) -> dict[str, Any]:
    """What switching off / rolling back this use case would do - nothing is changed."""
    v, in_place = _target(db, tenant_id, s)
    work = _work(db, tenant_id, s, case_id, mode, resolutions or {}, function_map_read(v), in_place)
    return _report(db, tenant_id, s, work, v, in_place)


def function_map_read(v) -> dict[str, Any]:
    from app.orchestration import function_map

    return function_map._read(v)


def execute(db: Session, tenant_id: int, user, s, case_id: str, mode: str, resolutions: dict[str, str] | None = None,
            activate: bool = False, workspace=None) -> dict[str, Any]:
    """Switch the use case off: a new draft map version without it (or the set's own draft, changed in place),
    activated at once when asked - one transaction with the engines, or nothing."""
    from app.orchestration import function_map
    from app.timeutils import utcnow

    v, in_place = _target(db, tenant_id, s)
    work = _work(db, tenant_id, s, case_id, mode, resolutions or {}, function_map._read(v), in_place)
    report = _report(db, tenant_id, s, work, v, in_place)
    if not report["ready"]:
        raise RollbackError("It can't be switched off without breaking another use case: "
                            + "; ".join(c["text"] for c in work["conflicts"] if c["severity"] == "blocker"))
    pic, record = work["picture"], work["record"]
    record["at"] = utcnow().isoformat(timespec="seconds")
    record["by"] = getattr(user, "name", None)
    record["resolutions"] = {c["id"]: c["chosen"] for c in work["conflicts"] if c["chosen"]}
    pic.setdefault("switched_off", {})[record["key"]] = record
    verb = "switched off" if mode == "switch_off" else "rolled back"
    if in_place:
        function_map._claim(db, tenant_id, v, getattr(user, "id", None), workspace)
        v.picture_json = json.dumps(pic)
        v.updated_at = utcnow()
        target = v
    else:
        target = function_map._new(db, tenant_id, getattr(user, "id", None), f"{s.name}: {case_id} {verb}"[:150],
                                   f"v{v.number}" + (f".{v.revision}" if v.revision else "") + f" without {case_id}", pic, workspace=workspace)
        target.notes = f"{case_id} “{work['case'].get('title')}” of the use case set “{s.name}” {verb}. Activate the previous version to undo it."[:2000]
    cases = work["cases"]
    for c in cases:
        if c.get("id") == case_id:
            c["switch"] = {"state": MODES[mode], "at": record["at"], "by": record["by"], "version_id": target.id, "key": record["key"]}
    s.use_cases_json = json.dumps(cases)
    tests = json.loads(s.tests_json or "{}")
    if tests:
        s.tests_json = json.dumps({**tests, "stale": True})
    s.updated_at = utcnow()
    _audit(db, tenant_id, user, f"[use case] {case_id} of “{s.name}” {verb} - map version v{target.number}" + (" (its draft, changed)" if in_place else ""))
    db.commit()
    activated, activation_error = False, None
    if activate and not in_place:
        try:
            function_map.activate(db, tenant_id, target.id, getattr(user, "id", None))
            activated = True
        except function_map.VersionError as exc:
            activation_error = str(exc)
    return {"done": True, "use_case": case_id, "state": MODES[mode], "activated": activated, "activation_error": activation_error,
            "in_place": in_place, "version": function_map._summary(db, function_map._get(db, tenant_id, target.id)),
            "removes": work["removes"], "keeps": work["keeps"]}


def _audit(db: Session, tenant_id: int, user, text: str) -> None:
    from app.data_intelligence import audit

    log = audit.start_execution(db, tenant_id, text[:4000], channel="agent")
    if hasattr(log, "user_id"):
        log.user_id = getattr(user, "id", None)
    audit.complete(log, "executed")


# ---------------------------------------------------------------- restore


def _restore_work(db: Session, tenant_id: int, s, case_id: str, pic: dict[str, Any]) -> dict[str, Any]:
    from app.models.approval import ApprovalChainTemplate
    from app.models.flows import FlowDefinition
    from app.orchestration import process_builder

    cases = _cases(s)
    case = next((c for c in cases if c.get("id") == case_id), None)
    if case is None:
        raise LookupError(f"There is no use case {case_id} in “{s.name}”")
    if is_on(case):
        raise RollbackError(f"{case_id} is on - there is nothing to restore")
    key = _key(s.id, case_id)
    pic = copy.deepcopy(pic)
    record = (pic.get("switched_off") or {}).get(key)
    names = _labels(db, tenant_id)
    nm = lambda c: names.get(c, c)  # noqa: E731
    puts: list[dict[str, str]] = []
    conflicts: list[dict[str, Any]] = []
    if record is None:
        return {"picture": pic, "record": None, "puts": [], "conflicts": [{"id": "gone", "kind": "gone", "severity": "info", "options": [],
                "default": None, "chosen": None, "text": f"The map version in use doesn't have {case_id} switched off (another version was activated "
                                                         "since) - it is only marked on again. Commit the set again if it needs rebuilding."}],
                "case": case, "cases": cases}
    edges = pic.setdefault("edges", [])
    for e in record.get("bridges") or []:  # what the switch-off added goes first
        edges[:] = [x for x in edges if not (x.get("source") == e["source"] and x.get("target") == e["target"] and x.get("kind", "next") == e.get("kind", "next")
                                             and x.get("why") == e.get("why"))]
    for e in record.get("links") or []:
        if not any(x.get("source") == e["source"] and x.get("target") == e["target"] and x.get("kind", "next") == e.get("kind", "next") for x in edges):
            edges.append(e)
            puts.append({"kind": "hand-off", "text": f"{nm(e['source'])} → {nm(e['target'])} is offered again"})
    overrides = pic.setdefault("processes", [])
    for o in record.get("processes") or []:
        if not any(x.get("key") == o["key"] for x in overrides):
            overrides.append({**o, "steps": []})
            puts.append({"kind": "process", "text": f"Process “{o.get('label') or o['key']}” is back on the map"})
    for st in sorted(record.get("steps") or [], key=lambda x: x["index"]):
        o = next((x for x in overrides if x.get("key") == st["process_key"]), None)
        if o is None:
            from app.orchestration import function_map

            base = next((p for p in function_map.PROCESSES if p["key"] == st["process_key"]), None)
            if base is None:
                conflicts.append({"id": f"process:{st['process_key']}", "kind": "process", "severity": "info", "options": [], "default": None,
                                  "chosen": None, "text": f"The process {st['process_key']} is gone - “{nm(st['code'])}” can't go back into it"})
                continue
            o = {"key": base["key"], "steps": list(base["steps"])}
            overrides.append(o)
        if st["code"] not in o["steps"]:
            o["steps"].insert(min(st["index"], len(o["steps"])), st["code"])
            puts.append({"kind": "step", "text": f"“{nm(st['code'])}” is back in its process"})
    models = {"flow": FlowDefinition, "approval": ApprovalChainTemplate, "assignment": process_builder.AssignmentRule}
    for b in pic.get("builds") or []:
        if not isinstance(b, dict):
            continue
        for entry in [e for e in b.get("off") or [] if e.get("key") == key]:
            for m in entry.get("made") or []:
                model = models.get(m["kind"])
                if model is not None and db.get(model, m["id"]) is None:
                    conflicts.append({"id": f"missing:{m['kind']}:{m['id']}", "kind": "missing", "severity": "info", "options": [], "default": None,
                                      "chosen": None, "text": f"{m['kind'].capitalize()} “{m.get('name')}” was deleted since - commit the set again to rebuild it"})
                    continue
                b.setdefault("made", []).append(m)
                if m["kind"] != "page":
                    puts.append({"kind": m["kind"], "text": f"{m['kind'].capitalize()} “{m.get('name')}” is switched back on"})
            b["off"] = [e for e in b.get("off") or [] if e.get("key") != key]
            if not b["off"]:
                b.pop("off")
    for p in record.get("pending") or []:
        b = next((x for x in pic.get("builds") or [] if isinstance(x, dict) and x.get("id") == p["build"]), None)
        if b is None:
            continue
        steps = list(b.get("steps") or [])
        steps.insert(min(p["n"] - 1, len(steps)), p["step"])
        b["steps"], b["request"] = steps, "\n".join(s_["text"] for s_ in steps)
        puts.append({"kind": "staged piece", "text": f"Staged again: {p['step']['text'][:120]}"})
    for b in record.get("builds_removed") or []:
        pic.setdefault("builds", []).append(b)
        puts.append({"kind": "staged piece", "text": f"“{b.get('name')}” is staged again"})
    for pg in record.get("pages") or []:
        puts.append({"kind": "page", "text": f"Page {pg['page_key']}: what the use case added is shown again"})
    for fid in record.get("also_off") or []:
        puts.append({"kind": "flow", "text": f"Flow {fid} switched off with it is switched back on"})
    pic["switched_off"].pop(key, None)
    return {"picture": pic, "record": record, "puts": puts, "conflicts": conflicts, "case": case, "cases": cases}


def restore_plan(db: Session, tenant_id: int, s, case_id: str) -> dict[str, Any]:
    v, in_place = _target_for_restore(db, tenant_id, s, case_id)
    work = _restore_work(db, tenant_id, s, case_id, function_map_read(v))
    return {"use_case": {"id": case_id, "title": work["case"].get("title"), "state": state(work["case"])}, "in_place": in_place,
            "version": {"id": v.id, "label": f"v{v.number}" + (f".{v.revision}" if v.revision else ""), "name": v.name, "status": v.status},
            "puts": work["puts"], "conflicts": work["conflicts"], "ready": True}


def _target_for_restore(db: Session, tenant_id: int, s, case_id: str):
    """The version that has it switched off: the draft it was switched off in (while it is a draft), else the one running."""
    from app.orchestration import function_map

    case = next((c for c in _cases(s) if c.get("id") == case_id), None) or {}
    vid = (case.get("switch") or {}).get("version_id")
    if vid:
        try:
            v = function_map._get(db, tenant_id, vid)
        except LookupError:
            v = None
        if v is not None and v.status == "draft":
            return v, True
    return _target(db, tenant_id, s)


def restore(db: Session, tenant_id: int, user, s, case_id: str, activate: bool = False, workspace=None) -> dict[str, Any]:
    """Put back exactly what switching it off took away - a new map version (or its draft, in place)."""
    from app.orchestration import function_map
    from app.timeutils import utcnow

    v, in_place = _target_for_restore(db, tenant_id, s, case_id)
    work = _restore_work(db, tenant_id, s, case_id, function_map._read(v))
    target = None
    if work["record"] is not None:
        if in_place:
            function_map._claim(db, tenant_id, v, getattr(user, "id", None), workspace)
            v.picture_json = json.dumps(work["picture"])
            v.updated_at = utcnow()
            target = v
        else:
            target = function_map._new(db, tenant_id, getattr(user, "id", None), f"{s.name}: {case_id} restored"[:150],
                                       f"v{v.number}" + (f".{v.revision}" if v.revision else "") + f" with {case_id} back", work["picture"],
                                       workspace=workspace)
    cases = work["cases"]
    for c in cases:
        if c.get("id") == case_id:
            c.pop("switch", None)
    s.use_cases_json = json.dumps(cases)
    s.updated_at = utcnow()
    _audit(db, tenant_id, user, f"[use case] {case_id} of “{s.name}” restored" + (f" - map version v{target.number}" if target else ""))
    db.commit()
    activated, activation_error = False, None
    if activate and target is not None and not in_place:
        try:
            function_map.activate(db, tenant_id, target.id, getattr(user, "id", None))
            activated = True
        except function_map.VersionError as exc:
            activation_error = str(exc)
    return {"done": True, "use_case": case_id, "state": "on", "activated": activated, "activation_error": activation_error, "in_place": in_place,
            "version": function_map._summary(db, function_map._get(db, tenant_id, target.id)) if target else None, "puts": work["puts"]}


# ---------------------------------------------------------------- activation (function_map.activate) and promotion


def settle(b: dict[str, Any]) -> list[dict[str, Any]]:
    """A build's switched-off components kept out of its "made" - also for pieces built just now (a version
    promoted from staging, where they were switched off). The pieces moved, to switch off."""
    moved: list[dict[str, Any]] = []
    for entry in b.get("off") or []:
        comps = set(entry.get("components") or [])
        take = [m for m in b.get("made") or [] if m.get("component") in comps]
        if take:
            b["made"] = [m for m in b.get("made") or [] if m not in take]
            known = {(m.get("kind"), m.get("id")) for m in entry.get("made") or []}
            entry["made"] = [*(entry.get("made") or []), *[m for m in take if (m.get("kind"), m.get("id")) not in known]]
            moved += take
    return moved


def on_activation(db: Session, tenant_id: int, old_pics: list[dict[str, Any]], new_pic: dict[str, Any] | None, user_id: int | None) -> list[str]:
    """What a switch-off does outside the map version, applied as the version goes live: page changes reversed,
    the flows cascaded switched off, waiting runs cancelled - and put back when a version without it goes live."""
    if new_pic is None:  # BRT's original: every build goes off anyway; pages stay as they are
        return []
    before = {k: r for p in old_pics for k, r in (p.get("switched_off") or {}).items()}
    after = new_pic.get("switched_off") or {}
    done: list[str] = []
    for k, r in after.items():
        if k not in before:
            done += _apply(db, tenant_id, r, True, user_id)
    for k, r in before.items():
        if k not in after:
            done += _apply(db, tenant_id, r, False, user_id)
    return done


def _apply(db: Session, tenant_id: int, r: dict[str, Any], off: bool, user_id: int | None) -> list[str]:
    from app.crm_core import page_service
    from app.models.flows import FlowDefinition, FlowRun
    from app.timeutils import utcnow

    done = []
    for pg in r.get("pages") or []:
        ops = pg["undo"] if off else pg["redo"]
        try:
            with db.begin_nested():
                page_service.apply_page_ops(db, tenant_id, pg.get("entity_type"), pg.get("segment"), ops, pg.get("page_key"))
            done.append(f"page {pg.get('page_key')} {'reversed' if off else 'put back'}")
        except Exception:  # noqa: BLE001 - a page changed by hand since: reported, the rest goes on
            done.append(f"page {pg.get('page_key')} couldn't be {'reversed' if off else 'put back'} - check it in Page Designer")
    for fid in r.get("also_off") or []:
        f = db.get(FlowDefinition, fid)
        if f is not None and f.tenant_id == tenant_id and bool(f.is_active) == off:
            f.is_active = not off
            done.append(f"flow “{f.name}” switched {'off' if off else 'on'}")
    if off:
        for fid in r.get("cancel_runs") or []:
            for run in db.query(FlowRun).filter(FlowRun.tenant_id == tenant_id, FlowRun.flow_id == fid, FlowRun.status == "waiting"):
                run.status = "cancelled"
                run.decided_by, run.decided_at = user_id, utcnow()
                run.outcome_json = json.dumps({"cancelled": f"its use case {r.get('use_case')} was switched off"})
    db.flush()
    return done


def portable(pic: dict[str, Any]) -> dict[str, Any]:
    """The switch-offs as another system (production) can take them: page changes and component lists travel;
    this system's own row ids (cascaded flows, runs) don't."""
    return {k: {**r, "also_off": [], "cancel_runs": []} for k, r in (pic.get("switched_off") or {}).items() if isinstance(r, dict)}


# ---------------------------------------------------------------- the set's view


def summary(s) -> list[dict[str, Any]]:
    """Each use case's switch state for the screen."""
    out = []
    for c in _cases(s):
        sw = c.get("switch") or {}
        out.append({"id": c.get("id"), "state": state(c), "at": sw.get("at"), "by": sw.get("by"), "version_id": sw.get("version_id")})
    return out
