"""Promote to production: approved customizations go from staging to production, and only that way.

On staging (app/governance.py allows customizing there) the root administrator
  1. activates a Functional Map version - it runs on staging and is tested there;
  2. approves it for production (approve);
  3. deploys: the package goes to production's /api/promotion/receive with the shared PROMOTION_TOKEN.

The package (package()) carries
  - the approved map version: its map, sub-processes, layouts and the processes staged into it - as designs, which production
    builds itself on activation (a process production already built from the same design is kept, not built twice);
  - the tenant's direct edits: Flow Studio flows, custom fields, Page Designer pages and validation rules, intent settings.
    Matched on production by name / key; "FLOW-<id>" references and role ids travel as names and are re-pointed there.
    Flows a map version builds (or the map's own automations) don't travel - production's activation makes those.

Production (receive()) applies all of it in one transaction and activates the version as its root administrator - together
or not at all. Nothing in production is deleted: what production has and staging doesn't is left as it is and reported.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from typing import Any

from sqlalchemy.orm import Session

from app import governance
from app.models.auth import User

FORMAT = 1
_FLOW_CODE = re.compile(r"^FLOW-(\d+)$")
_FLOW_NAME = "FLOW@"  # a flow reference in a package: "FLOW@<flow name>"


class PromotionError(ValueError):
    """Can't be promoted as things stand (409)."""


# ---------------------------------------------------------------- helpers


def build_uid(b: dict[str, Any]) -> str:
    """A staged process's identity across servers: its design (request, steps, answers, flow graphs)."""
    design = {k: b.get(k) for k in ("request", "steps", "answers", "graphs")}
    return hashlib.sha1(json.dumps(design, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def _walk(value: Any, fix) -> Any:
    if isinstance(value, dict):
        return {k: _walk(v, fix) for k, v in value.items()}
    if isinstance(value, list):
        return [_walk(v, fix) for v in value]
    return fix(value) if isinstance(value, str) else value


def _json(text: str | None, default: Any) -> Any:
    try:
        return json.loads(text) if text else default
    except ValueError:
        return default


def _role_names(db: Session, tenant_id: int) -> dict[int, str]:
    from app.models.org import AppRole

    return {r.id: r.name for r in db.query(AppRole).filter(AppRole.tenant_id == tenant_id)}


def _ids_to_names(raw: Any, names: dict[int, str]) -> list[str]:
    items = raw if isinstance(raw, list) else [p for p in str(raw or "").split(",") if p.strip()]
    return [names[int(i)] for i in items if str(i).strip().isdigit() and int(i) in names]


def _built_flow_ids(db: Session, tenant_id: int) -> set[int]:
    """Flows a map version's processes built, and the map's own automations - activation makes these, they don't travel."""
    from app.models.flows import FlowDefinition
    from app.models.function_map import FunctionMapVersion
    from app.orchestration import function_map

    ids = {f.id for f in db.query(FlowDefinition).filter(FlowDefinition.tenant_id == tenant_id,
                                                          FlowDefinition.description.like(f"{function_map.MARK}%"))}
    for v in db.query(FunctionMapVersion).filter(FunctionMapVersion.tenant_id == tenant_id):
        for b in function_map._read(v).get("builds") or []:
            made = [*(b.get("made") or []), *[m for e in b.get("off") or [] if isinstance(e, dict) for m in e.get("made") or []]]
            ids |= {m["id"] for m in made if isinstance(m, dict) and m.get("kind") == "flow" and isinstance(m.get("id"), int)}
    return ids


# ---------------------------------------------------------------- staging: approve, package, deploy


def _version(db: Session, tenant_id: int, version_id: int):
    from app.orchestration import function_map

    try:
        return function_map._get(db, tenant_id, version_id)
    except LookupError as exc:
        raise PromotionError(str(exc)) from exc


def _meta(v) -> dict[str, Any]:
    from app.orchestration import function_map

    return dict(function_map._read(v).get("promotion") or {})


def _set_meta(v, meta: dict[str, Any]) -> None:
    from app.orchestration import function_map

    pic = function_map._read(v)
    pic["promotion"] = meta
    v.picture_json = json.dumps(pic)


def _must_be_staging(db: Session, user: User, what: str) -> None:
    from app.orchestration import change_control

    if governance.is_production():
        raise PromotionError("This is production - changes are approved and deployed from staging.")
    change_control.require_root(db, user, what)


def approve(db: Session, tenant_id: int, user: User, version_id: int, approved: bool = True) -> dict[str, Any]:
    """Marks the version that runs on staging as approved for production (or takes the approval back)."""
    _must_be_staging(db, user, "approve changes for production")
    v = _version(db, tenant_id, version_id)
    meta = _meta(v)
    if approved:
        if v.status != "active":
            raise PromotionError(f"Version {v.number} isn't running on staging - activate it here and test it first; only what was "
                                 "tested on staging is approved for production.")
        meta.update(approved_by=user.name, approved_by_id=user.id, approved_at=_now())
    else:
        if meta.get("promoted_at"):
            raise PromotionError(f"Version {v.number} is in production already.")
        for k in ("approved_by", "approved_by_id", "approved_at"):
            meta.pop(k, None)
    _set_meta(v, meta)
    db.commit()
    return overview(db, tenant_id)


def _approved(db: Session, tenant_id: int):
    """The latest approved version not yet in production - what a deploy sends."""
    from app.models.function_map import FunctionMapVersion

    rows = db.query(FunctionMapVersion).filter(FunctionMapVersion.tenant_id == tenant_id).all()
    waiting = [v for v in rows if _meta(v).get("approved_at") and not _meta(v).get("promoted_at")]
    return max(waiting, key=lambda v: _meta(v)["approved_at"]) if waiting else None


def package(db: Session, tenant_id: int, version=None) -> dict[str, Any]:
    """Everything a deploy sends (see the module docstring)."""
    from app.models.custom_fields import CustomFieldDefinition
    from app.models.flows import FlowDefinition
    from app.models.intent_catalog import IntentSetting
    from app.models.pages import PageLayout, ValidationRule
    from app.models.tenant import Tenant
    from app.orchestration import function_map

    roles = _role_names(db, tenant_id)
    from app.models.lifecycle import Position

    positions = {p.id: p.name for p in db.query(Position).filter(Position.tenant_id == tenant_id)}
    skip = _built_flow_ids(db, tenant_id)
    flows = db.query(FlowDefinition).filter(FlowDefinition.tenant_id == tenant_id).order_by(FlowDefinition.id).all()
    names = {f.id: f.name for f in flows}

    def fix(s: str) -> str:
        m = _FLOW_CODE.match(s)
        return f"{_FLOW_NAME}{names[int(m.group(1))]}" if m and int(m.group(1)) in names else s

    out: dict[str, Any] = {"format": FORMAT, "tenant": db.get(Tenant, tenant_id).slug, "made_at": _now(), "version": None}
    if version is not None:
        pic = function_map._read(version)
        from app.orchestration import use_case_rollback

        # a use case switched off on staging goes as the components to keep off - production switches off its own pieces of them
        builds = [{"uid": build_uid(b), **{k: b.get(k) for k in ("id", "name", "request", "steps", "answers", "graphs", "placement", "pieces")},
                   "status": "pending", "made": [],
                   **({"off": [{"key": e.get("key"), "components": e.get("components") or [], "made": []} for e in b["off"] if isinstance(e, dict)]}
                      if b.get("off") else {})}
                  for b in pic.get("builds") or [] if isinstance(b, dict)]
        out["version"] = {"number": version.number, "revision": version.revision or 0, "name": version.name, "notes": version.notes or "",
                          "picture": {**{k: pic.get(k) for k in ("nodes", "edges", "processes", "layouts", "base") if k in pic}, "builds": builds,
                                      **({"switched_off": use_case_rollback.portable(pic)} if pic.get("switched_off") else {})}}
    out["flows"] = [{"name": f.name, "description": f.description or "", "entity_type": f.entity_type, "trigger_type": f.trigger_type,
                     "trigger_intent_type": fix(f.trigger_intent_type or "") or None, "timing": f.timing, "trigger_state": f.trigger_state,
                     "trigger_phrases": f.trigger_phrases, "required_fields": f.required_fields, "on_error": f.on_error,
                     "is_active": bool(f.is_active), "graph": _walk(_json(f.graph_json, {"nodes": [], "edges": []}), fix)}
                    for f in flows if f.id not in skip]
    out["fields"] = [{k: getattr(d, k) for k in ("entity_type", "key", "label", "data_type", "allowed_values", "required", "default_value",
                                                  "is_active", "is_system", "segment", "section", "position", "help_text")}
                     for d in db.query(CustomFieldDefinition).filter(CustomFieldDefinition.tenant_id == tenant_id).order_by(CustomFieldDefinition.id)]
    out["rules"] = [{"entity_type": r.entity_type, "segment": r.segment, "name": r.name, "source_text": r.source_text, "kind": r.kind,
                     "compiled": _json(r.compiled_json, {}), "flow": names.get(r.flow_id) if r.flow_id else None, "message": r.message,
                     "is_active": bool(r.is_active)}
                    for r in db.query(ValidationRule).filter(ValidationRule.tenant_id == tenant_id).order_by(ValidationRule.id)]
    pages = []
    for p in db.query(PageLayout).filter(PageLayout.tenant_id == tenant_id).order_by(PageLayout.id):
        layout = _walk(_json(p.layout_json, {"sections": []}), fix)
        if isinstance(layout, dict) and layout.get("role_ids"):
            layout["role_names"] = _ids_to_names(layout.pop("role_ids"), roles)
        pages.append({"page_key": p.page_key, "entity_type": p.entity_type, "segment": p.segment, "name": p.name,
                      "description": p.description or "", "layout": layout, "is_default": bool(p.is_default), "is_active": bool(p.is_active)})
    out["pages"] = pages
    out["intents"] = [{"code": fix(s.code), "label": s.label, "description": s.description, "category": s.category, "icon": s.icon,
                       "is_active": bool(s.is_active), "role_names": _ids_to_names(s.role_ids, roles),
                       "position_names": _ids_to_names(s.position_ids or "", positions), "phrases": s.phrases or "",
                       "defaults": _walk(_json(s.defaults_json, {}), fix), "fields": _json(s.fields_json, [])}
                      for s in db.query(IntentSetting).filter(IntentSetting.tenant_id == tenant_id).order_by(IntentSetting.id)]
    return out


def overview(db: Session, tenant_id: int) -> dict[str, Any]:
    """The Promote to production screen: where this server is, what's approved, what went before."""
    from app.models.function_map import FunctionMapVersion

    rows = (db.query(FunctionMapVersion).filter(FunctionMapVersion.tenant_id == tenant_id)
            .order_by(FunctionMapVersion.number.desc(), FunctionMapVersion.revision.desc()).all())
    versions = []
    for v in rows:
        meta = _meta(v)
        if v.status == "active" or meta:
            label = f"v{v.number}" + (f".{v.revision}" if v.revision else "")
            versions.append({"id": v.id, "label": label, "name": v.name, "status": v.status, **{k: meta.get(k) for k in (
                "approved_by", "approved_at", "promoted_by", "promoted_at", "production_version", "source")}})
    pending = _approved(db, tenant_id)
    pkg = package(db, tenant_id, pending)
    history = sorted(({"version": f"v{v.number}", "name": v.name, **h} for v in rows for h in _meta(v).get("history") or []),
                     key=lambda h: h.get("at") or "", reverse=True)[:30]
    return {**governance.status(), "versions": versions, "pending": {"id": pending.id, "label": f"v{pending.number}", "name": pending.name}
            if pending else None,
            "contents": {"processes": len((pkg["version"] or {}).get("picture", {}).get("builds") or []), "flows": len(pkg["flows"]),
                         "fields": len(pkg["fields"]), "pages": len(pkg["pages"]), "rules": len(pkg["rules"]), "intents": len(pkg["intents"])},
            "history": history}


def _send(pkg: dict[str, Any], dry_run: bool) -> dict[str, Any]:
    import httpx

    from app.config import get_settings

    s = get_settings()
    if not (s.promotion_target_url and s.promotion_token):
        raise PromotionError("Promotion isn't set up on this server - PROMOTION_TARGET_URL and PROMOTION_TOKEN (the same token as "
                             "production's) belong in backend/.env; the deploy script writes them.")
    url = s.promotion_target_url.rstrip("/") + "/api/promotion/receive"
    try:
        resp = httpx.post(url, json={"package": pkg, "dry_run": dry_run}, headers={"X-Promotion-Token": s.promotion_token}, timeout=180)
    except httpx.HTTPError as exc:
        raise PromotionError(f"Production didn't answer ({url}): {exc}") from exc
    try:
        body = resp.json()
    except ValueError:
        body = {"detail": resp.text[:300]}
    if resp.status_code >= 400:
        raise PromotionError(f"Production refused it: {body.get('detail') or resp.status_code}")
    return body


def check(db: Session, tenant_id: int, user: User) -> dict[str, Any]:
    """What deploying would do in production - production works it out and keeps nothing."""
    _must_be_staging(db, user, "deploy to production")
    return _send(package(db, tenant_id, _approved(db, tenant_id)), dry_run=True)


def deploy(db: Session, tenant_id: int, user: User) -> dict[str, Any]:
    """Sends the approved version and the direct edits to production, where they go live together."""
    from app.data_intelligence import audit

    _must_be_staging(db, user, "deploy to production")
    version = _approved(db, tenant_id)
    result = _send(package(db, tenant_id, version), dry_run=False)
    entry = {"at": _now(), "by": user.name, "result": result.get("headline") or "", "production_version": result.get("version")}
    if version is not None:
        meta = _meta(version)
        meta.update(promoted_at=entry["at"], promoted_by=user.name, production_version=result.get("version"))
        meta.setdefault("history", []).append(entry)
        _set_meta(version, meta)
    log = audit.start_execution(db, tenant_id, f"[promotion] deployed to production: {result.get('headline') or ''}"[:4000], channel="agent")
    audit.complete(log, "executed")
    db.commit()
    return {**result, "overview": overview(db, tenant_id)}


# ---------------------------------------------------------------- production: receive


def receive(db: Session, pkg: dict[str, Any], dry_run: bool = False) -> dict[str, Any]:
    """Applies a package from staging: direct edits upserted by name / key, then the version activated - all in one
    transaction (the activation commits it), or nothing. dry_run: worked out, reported, rolled back."""
    from app.models.custom_fields import CustomFieldDefinition
    from app.models.flows import FlowDefinition
    from app.models.intent_catalog import IntentSetting
    from app.models.org import AppRole
    from app.models.pages import PageLayout, ValidationRule
    from app.models.tenant import Tenant
    from app.orchestration import change_control, function_map

    if not isinstance(pkg, dict) or pkg.get("format") != FORMAT:
        raise PromotionError("This package isn't one this version of BRT 360 reads - deploy the same release to staging and production")
    tenant = db.query(Tenant).filter(Tenant.slug == str(pkg.get("tenant") or "")).first()
    if tenant is None:
        raise PromotionError(f"Production has no organization '{pkg.get('tenant')}'")
    tid = tenant.id
    root = change_control.root_admin_id(db, tid)
    report: dict[str, list[str]] = {"created": [], "updated": [], "kept": [], "skipped": []}
    roles = {r.name.lower(): r.id for r in db.query(AppRole).filter(AppRole.tenant_id == tid)}
    from app.models.lifecycle import Position

    positions = {p.name.lower(): p.id for p in db.query(Position).filter(Position.tenant_id == tid)}

    def position_ids(names: list[str]) -> list[int]:
        missing = [n for n in names if n.lower() not in positions]
        if missing:
            report["skipped"].append(f"position(s) not in production: {', '.join(missing)} - left out of the intents' access")
        return [positions[n.lower()] for n in names if n.lower() in positions]

    def role_ids(names: list[str]) -> list[int]:
        missing = [n for n in names if n.lower() not in roles]
        if missing:
            report["skipped"].append(f"role(s) not in production: {', '.join(missing)} - left out of the access lists")
        return [roles[n.lower()] for n in names if n.lower() in roles]

    def note(created: bool, changed: bool, what: str) -> None:
        report["created" if created else "updated" if changed else "kept"].append(what)

    # custom fields
    for f in pkg.get("fields") or []:
        row = db.query(CustomFieldDefinition).filter(CustomFieldDefinition.tenant_id == tid, CustomFieldDefinition.entity_type == f["entity_type"],
                                                     CustomFieldDefinition.key == f["key"]).first()
        created = row is None
        if created:
            row = CustomFieldDefinition(tenant_id=tid, entity_type=f["entity_type"], key=f["key"])
            db.add(row)
        changed = any(getattr(row, k, None) != f.get(k) for k in f if k not in ("entity_type", "key"))
        for k, v in f.items():
            setattr(row, k, v)
        note(created, changed, f"field {f['entity_type']}.{f['key']}")
    db.flush()

    # flows (by name) - production's own built ones are never overwritten
    built_here = _built_flow_ids(db, tid)
    flows: list[tuple[Any, dict[str, Any], bool, bool]] = []  # (row, incoming, created, changed so far)
    for f in pkg.get("flows") or []:
        row = db.query(FlowDefinition).filter(FlowDefinition.tenant_id == tid, FlowDefinition.name == f["name"]).first()
        if row is not None and row.id in built_here:
            report["skipped"].append(f"flow “{f['name']}” - production has a flow of that name built by a map version")
            continue
        created = row is None
        if created:
            row = FlowDefinition(tenant_id=tid, name=f["name"], graph_json='{"nodes": [], "edges": []}')
            db.add(row)
        changed = False
        for k in ("description", "entity_type", "trigger_type", "timing", "trigger_state", "trigger_phrases", "required_fields", "on_error", "is_active"):
            if getattr(row, k) != f.get(k):
                setattr(row, k, f.get(k))
                changed = True
        flows.append((row, f, created, changed))
    db.flush()
    flow_ids = {f.name: f.id for f in db.query(FlowDefinition).filter(FlowDefinition.tenant_id == tid)}

    def fix(s: str) -> str:
        if s.startswith(_FLOW_NAME):
            name = s[len(_FLOW_NAME):]
            if name in flow_ids:
                return f"FLOW-{flow_ids[name]}"
            report["skipped"].append(f"a reference to the flow “{name}”, which production doesn't have")
        return s

    # graphs and action references, now that every flow has its production id
    for row, f, created, changed in flows:
        graph = json.dumps(_walk(f.get("graph") or {"nodes": [], "edges": []}, fix))
        trigger = fix(f.get("trigger_intent_type") or "") or None
        if row.graph_json != graph and not created:
            row.version = (row.version or 1) + 1
            changed = True
        changed = changed or row.trigger_intent_type != trigger
        row.graph_json, row.trigger_intent_type = graph, trigger
        note(created, changed, f"flow “{f['name']}”")

    # validation rules (entity type, segment, name)
    for r in pkg.get("rules") or []:
        row = db.query(ValidationRule).filter(ValidationRule.tenant_id == tid, ValidationRule.entity_type == r["entity_type"],
                                              ValidationRule.segment == r.get("segment"), ValidationRule.name == r["name"]).first()
        created = row is None
        if created:
            row = ValidationRule(tenant_id=tid, entity_type=r["entity_type"], segment=r.get("segment"), name=r["name"])
            db.add(row)
        values = {"source_text": r.get("source_text") or "", "kind": r.get("kind") or "simple", "compiled_json": json.dumps(r.get("compiled") or {}),
                  "flow_id": flow_ids.get(r.get("flow")) if r.get("flow") else None, "message": r.get("message") or "",
                  "is_active": bool(r.get("is_active", True))}
        changed = any(getattr(row, k) != v for k, v in values.items())
        for k, v in values.items():
            setattr(row, k, v)
        note(created, changed, f"rule “{r['name']}”")

    # pages (page key)
    for p in pkg.get("pages") or []:
        layout = _walk(p.get("layout") or {"sections": []}, fix)
        if isinstance(layout, dict) and "role_names" in layout:
            layout["role_ids"] = role_ids(layout.pop("role_names") or [])
        row = db.query(PageLayout).filter(PageLayout.tenant_id == tid, PageLayout.page_key == p["page_key"]).first()
        created = row is None
        if created:
            row = PageLayout(tenant_id=tid, page_key=p["page_key"])
            db.add(row)
        values = {"entity_type": p["entity_type"], "segment": p.get("segment"), "name": p["name"], "description": p.get("description") or "",
                  "layout_json": json.dumps(layout), "is_default": bool(p.get("is_default", True)), "is_active": bool(p.get("is_active", True))}
        changed = any(getattr(row, k) != v for k, v in values.items())
        for k, v in values.items():
            setattr(row, k, v)
        note(created, changed, f"page “{p['name']}”")

    # intent settings (code)
    for s in pkg.get("intents") or []:
        code = fix(s["code"])
        if code.startswith(_FLOW_NAME):
            continue  # its flow isn't in production - reported above
        row = db.query(IntentSetting).filter(IntentSetting.tenant_id == tid, IntentSetting.code == code).first()
        created = row is None
        if created:
            row = IntentSetting(tenant_id=tid, code=code)
            db.add(row)
        values = {"label": s.get("label"), "description": s.get("description"), "category": s.get("category"), "icon": s.get("icon"),
                  "is_active": bool(s.get("is_active", True)), "role_ids": ",".join(str(i) for i in role_ids(s.get("role_names") or [])),
                  "position_ids": ",".join(str(i) for i in position_ids(s.get("position_names") or [])),
                  "phrases": s.get("phrases") or "", "defaults_json": json.dumps(_walk(s.get("defaults") or {}, fix)),
                  "fields_json": json.dumps(s.get("fields") or [])}
        changed = any(getattr(row, k) != v for k, v in values.items())
        for k, v in values.items():
            setattr(row, k, v)
        note(created, changed, f"action settings {code}")
    db.flush()

    # the map version: built here from its designs (what production already built from the same design is kept)
    version_out = None
    incoming = pkg.get("version")
    plan = None
    if incoming:
        src = f"staging v{incoming['number']}" + (f".{incoming['revision']}" if incoming.get("revision") else "")
        active = function_map._active(db, tid)
        if active is not None and _meta(active).get("source") == src:
            report["kept"].append(f"map version from {src} - already running in production")
        else:
            built: dict[str, dict[str, Any]] = {}
            from app.models.function_map import FunctionMapVersion

            for v in db.query(FunctionMapVersion).filter(FunctionMapVersion.tenant_id == tid):
                for b in function_map._read(v).get("builds") or []:
                    if isinstance(b, dict) and b.get("status") == "built":
                        built[b.get("uid") or build_uid(b)] = b
            picture = dict(incoming["picture"])
            def matched(b: dict[str, Any]) -> dict[str, Any]:
                """Production's own build of the same design - with what staging switched off (activation settles it)."""
                mine = json.loads(json.dumps(built[b["uid"]]))
                made = [*(mine.get("made") or []), *[m for e in mine.get("off") or [] for m in e.get("made") or []]]
                return {**mine, "uid": b["uid"], "made": made, "off": [{**e, "made": []} for e in b.get("off") or []]}

            picture["builds"] = [(matched(b) if b.get("uid") in built else b) for b in picture.get("builds") or []]
            picture["promotion"] = {"source": src, "received_at": _now()}
            v = function_map._new(db, tid, root, f"{incoming['name']} (from {src})"[:150], f"promoted from {src}", picture)
            v.notes = (incoming.get("notes") or "")[:2000]
            db.flush()
            plan = function_map.plan_activation(db, tid, v.id)
            version_out = f"v{v.number}"
            if plan.get("problems") and not dry_run:
                raise PromotionError("Production can't take this version as it stands: " + "; ".join(p["text"] for p in plan["problems"]))
            if not dry_run:
                function_map.activate(db, tid, v.id, root)  # commits the direct edits with it - or rolls all of it back
                report["created"].append(f"map version {version_out} (from {src}), activated")

    headline = (f"{len(report['created'])} new, {len(report['updated'])} changed, {len(report['kept'])} unchanged"
                + (f", {len(report['skipped'])} left out" if report["skipped"] else ""))
    if dry_run:
        db.rollback()
    else:
        from app.data_intelligence import audit

        log = audit.start_execution(db, tid, f"[promotion] received from staging: {headline}"[:4000], channel="agent")
        audit.complete(log, "executed")
        db.commit()
    return {"dry_run": dry_run, "headline": headline, "version": version_out, **report,
            "plan": {"changes": [c["text"] for c in (plan or {}).get("changes", [])], "problems": [p["text"] for p in (plan or {}).get("problems", [])]}
            if plan is not None else None}
