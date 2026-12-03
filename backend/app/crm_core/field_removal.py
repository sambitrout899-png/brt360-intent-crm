"""Deleting a custom field - what it takes with it, shown first, then done in one go.

A custom field is shared by every page of its record, so deleting it touches more than one page:
- every page that places it (the live page and the page's draft) - the field is taken off;
- the related-record lists that show it as a column - the column is taken off;
- a link field ("lookup") that a related list on another record's page is built on - that list is taken off;
- the joined fields that go through it or show it - they are deleted too (and taken off their pages);
- the values typed in on records - deleted;
- validation rules that read it - switched off (kept, so they can be fixed);
- flows that mention it - listed as a warning (a flow is code-like; it is not changed behind the admin's back).

`impact` says all this in words without changing anything; `remove` does it - the caller commits. Live page changes are
recorded as a page version (page_versions.record_live) so the history shows why the page changed. Earlier (retired)
versions are left as they were: a page put back from one simply drops the field (page_service.reconcile).
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app.models.custom_fields import CustomFieldDefinition, CustomFieldValue
from app.models.pages import PageLayout, PageVersion, ValidationRule


def _blocked(defn: CustomFieldDefinition) -> str | None:
    from app import system_fields

    if defn.is_system:
        return f"'{defn.label}' is a standard field BRT 360 ships - hide it on the page instead of deleting it"
    if defn.key in system_fields.NAMES:
        return f"'{defn.label}' is a system field the platform keeps - it can't be deleted"
    return None


def _related_entity(db: Session, tenant_id: int, page_entity: str, relation: str) -> tuple[str | None, str | None]:
    """The record a related list on a page shows, and the link field it is built on - from its key."""
    parts = str(relation or "").split(":")
    if parts[0] in ("col", "lookup") and len(parts) >= 3:
        return parts[1], parts[2]
    if parts[0] == "children" and len(parts) >= 2:
        return parts[1], "parent_id"
    if parts[0] == "link":
        from app.crm_core import page_er

        try:
            return page_er.relation(db, tenant_id, page_entity, relation)["entity_type"], None
        except Exception:  # noqa: BLE001 - a relationship since removed shows nothing anyway
            return None, None
    return None, None


def _scrub(db: Session, tenant_id: int, page_entity: str, layout: dict[str, Any], gone: set[tuple[str, str]]) -> tuple[dict[str, Any], list[str]]:
    """The layout without the fields in `gone` ({(entity_type, key)}) - and what was taken off, in words."""
    out = json.loads(json.dumps(layout or {}))
    removed: list[str] = []
    for section in out.get("sections") or []:
        kept = []
        for item in section.get("fields") or []:
            kind = item.get("kind")
            if kind == "related":
                entity, via = _related_entity(db, tenant_id, page_entity, item.get("relation") or "")
                if entity and via and (entity, via) in gone:
                    removed.append(f"the list '{item.get('title') or 'Related records'}' (built on that link)")
                    continue
                cols = [c for c in item.get("columns") or [] if (entity, c) not in gone]
                if entity and len(cols) != len(item.get("columns") or []):
                    removed.append(f"a column of the list '{item.get('title') or 'Related records'}'")
                    item["columns"] = cols
            elif kind not in ("button", "text") and (page_entity, str(item.get("key") or "")) in gone:
                removed.append(f"the field in '{section.get('title') or 'Details'}'")
                continue
            kept.append(item)
        section["fields"] = kept
    if out.get("excluded"):
        out["excluded"] = [k for k in out["excluded"] if (page_entity, k) not in gone]
    return out, removed


def _rule_fields(node: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(node, dict):
        if isinstance(node.get("field"), str):
            found.add(node["field"])
        for k, v in node.items():
            if k == "require" and isinstance(v, list):
                found |= {str(x) for x in v if isinstance(x, str)}
            else:
                found |= _rule_fields(v)
    elif isinstance(node, list):
        for v in node:
            found |= _rule_fields(v)
    return found


def _affected(db: Session, tenant_id: int, defn: CustomFieldDefinition) -> list[CustomFieldDefinition]:
    from app.crm_core import joined_fields

    return [defn] + [d for d in joined_fields.dependents(db, tenant_id, defn.entity_type, defn.key) if d.id != defn.id]


def _layout_of(raw: str | None) -> dict[str, Any]:
    try:
        out = json.loads(raw or "{}")
    except (TypeError, ValueError):
        out = {}
    return out if isinstance(out, dict) else {}


def _plan(db: Session, tenant_id: int, defn: CustomFieldDefinition, flow_rows: list | None = None) -> dict[str, Any]:
    """flow_rows: the tenant's flows as objects with id, name, entity_type, graph_json (read by the caller - Flow Studio
    is another module)."""
    from app.crm_core import page_service

    fields = _affected(db, tenant_id, defn)
    gone = {(d.entity_type, d.key) for d in fields}
    pages, layouts = [], []
    rows = [(r, "live") for r in db.query(PageLayout).filter(PageLayout.tenant_id == tenant_id)]
    rows += [(r, "draft") for r in db.query(PageVersion).filter(PageVersion.tenant_id == tenant_id, PageVersion.status == "draft")]
    for row, where in rows:
        layout = _layout_of(row.layout_json)
        clean, removed = _scrub(db, tenant_id, row.entity_type, layout, gone)
        if removed:
            pages.append({"page_key": row.page_key, "name": row.name, "where": where, "removed": removed})
            layouts.append((row, clean, where))
    rules = []
    for r in db.query(ValidationRule).filter(ValidationRule.tenant_id == tenant_id, ValidationRule.is_active.is_(True)):
        if r.kind != "simple":
            continue
        try:
            used = _rule_fields(page_service.compiled_rule(r)["compiled"])
        except Exception:  # noqa: BLE001 - an unreadable rule is not this field's business
            continue
        if any((r.entity_type, k) in gone for k in used):
            rules.append(r)
    flows = []
    for f in flow_rows or []:
        text = f.graph_json or ""
        if any(f.entity_type in (None, e) and (f"record.{k}" in text or f'"{k}"' in text) for e, k in gone):
            flows.append(f)
    values = db.query(CustomFieldValue).filter(CustomFieldValue.field_id.in_([d.id for d in fields])).count()
    return {"fields": fields, "pages": pages, "layouts": layouts, "rules": rules, "flows": flows, "values": values}


def impact(db: Session, tenant_id: int, defn: CustomFieldDefinition, flow_rows: list | None = None) -> dict[str, Any]:
    """What deleting the field does - nothing is changed."""
    from app.crm_core import page_service

    blocked = _blocked(defn)
    plan = _plan(db, tenant_id, defn, flow_rows)
    label = page_service.entity_label(db, tenant_id, defn.entity_type)
    warnings = []
    if plan["values"]:
        warnings.append(f"{plan['values']} value{'s' if plan['values'] != 1 else ''} typed in on {label.lower()} records will be deleted - this can't be undone")
    joined = [d for d in plan["fields"] if d.id != defn.id]
    if joined:
        warnings.append("Fields shown from it are deleted too: " + ", ".join(f"{d.label} ({page_service.entity_label(db, tenant_id, d.entity_type)})" for d in joined))
    if plan["pages"]:
        warnings.append(f"It is taken off {len(plan['pages'])} page{'s' if len(plan['pages']) != 1 else ''} straight away - live pages change for users now")
    if plan["rules"]:
        warnings.append("Validation rules that read it are switched off: " + ", ".join(r.name for r in plan["rules"]))
    if plan["flows"]:
        warnings.append("Flows that mention it are NOT changed - check them: " + ", ".join(f.name for f in plan["flows"]))
    return {
        "field": {"id": defn.id, "key": defn.key, "label": defn.label, "entity_type": defn.entity_type, "entity_label": label},
        "blocked": blocked,
        "values": plan["values"],
        "joined": [{"id": d.id, "key": d.key, "label": d.label, "entity_type": d.entity_type} for d in joined],
        "pages": plan["pages"],
        "rules": [{"id": r.id, "name": r.name} for r in plan["rules"]],
        "flows": [{"id": f.id, "name": f.name} for f in plan["flows"]],
        "warnings": warnings,
    }


def remove(db: Session, tenant_id: int, defn: CustomFieldDefinition, user_id: int | None = None, flow_rows: list | None = None) -> dict[str, Any]:
    """Deletes the field and everything `impact` listed. The caller commits."""
    from app.crm_core import page_versions

    blocked = _blocked(defn)
    if blocked:
        raise ValueError(blocked)
    out = impact(db, tenant_id, defn, flow_rows)
    plan = _plan(db, tenant_id, defn)
    live_keys = []
    for row, clean, where in plan["layouts"]:
        row.layout_json = json.dumps(clean)
        if where == "live":
            live_keys.append(row.page_key)
    for r in plan["rules"]:
        r.is_active = False
    ids = [d.id for d in plan["fields"]]
    db.query(CustomFieldValue).filter(CustomFieldValue.field_id.in_(ids)).delete(synchronize_session=False)
    for d in plan["fields"]:
        db.delete(d)
    db.flush()
    for key in live_keys:
        try:
            page_versions.record_live(db, tenant_id, key, f"Field '{defn.label}' deleted - taken off the page", source="field_removal", user_id=user_id)
        except Exception:  # noqa: BLE001 - the history note is a courtesy; the delete stands
            pass
    return {**out, "deleted": True}
