"""Joined fields: a record shows a field of a related record - its parent or its grandparent - as one of its own.

An order shows its quote's "Valid until" and the opportunity behind that quote's "Expected close"; a site survey
(a tenant record type hanging off a Site, which hangs off a customer) shows the site's "Address" and the
customer's "Segment". Siebel calls these joined fields; here they are a custom field of data type "joined".

The way up is the record's entity relationships, the same ones its page already shows:
- a built-in record's link columns (an order's quote_id, a lead's party_id, a ticket's order_id ...);
- a tenant record type's parent (what the type hangs off);
- lookup fields (data type "lookup") the tenant added to either.

A joined field stores nothing: its value is read through the links each time the record is read
(custom_field_service.get_values), so it is never out of date and never typed in - pages show it read-only, flows
can read it (record.<key>) but not set it. The path is kept on the definition (allowed_values, JSON):
    {"via": ["quote_id", "opportunity_id"], "field": "expected_close_date", "type": "date", "values": [],
     "targets": ["quote", "opportunity"], "label": "Opportunity: Expected close"}
A joined field never reads another joined field, so there are no loops; at most MAX_HOPS links are followed.
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from app.models.custom_fields import JOINED, CustomFieldDefinition, CustomFieldValue

MAX_HOPS = 3  # the parent, the grandparent and the great-grandparent (an order's quote -> opportunity -> lead)
LEVEL_WORDS = {1: "parent", 2: "grandparent", 3: "great-grandparent"}
# a path typed as text: "quote_id > opportunity_id > expected_close_date"
PATH_SEPARATOR = ">"


def is_joined(defn: CustomFieldDefinition | None) -> bool:
    return defn is not None and defn.data_type == JOINED


def spec_of(defn: CustomFieldDefinition) -> dict[str, Any]:
    try:
        spec = json.loads(defn.allowed_values or "{}")
    except (TypeError, ValueError):
        return {}
    return spec if isinstance(spec, dict) else {}


def shown_type(defn: CustomFieldDefinition) -> tuple[str, list[str]]:
    """What the field looks like on a page and in a flow: the type of the field it shows."""
    spec = spec_of(defn)
    return str(spec.get("type") or "text"), [str(v) for v in spec.get("values") or []]


def describe(defn: CustomFieldDefinition) -> str:
    spec = spec_of(defn)
    return f"From {spec.get('path_label') or 'a related record'}: {spec.get('source_label') or spec.get('field') or '?'}"


# ---------------------------------------------------------------- the relationships a record has


def _label(db: Session, tenant_id: int, entity_type: str) -> str:
    from app.crm_core import page_service

    return page_service.entity_label(db, tenant_id, entity_type)


def _loadable(entity_type: str) -> bool:
    from app.crm_core import page_records

    return entity_type.startswith("x_") or entity_type in page_records.RECORDS


def links(db: Session, tenant_id: int, entity_type: str) -> list[dict[str, Any]]:
    """The records one step up from a record of this type: its link columns, its parent (a tenant type) and its
    lookup fields - [{"key": "quote_id", "label": "Quote", "target": "quote", "target_label": "Quote", "kind": ...}]."""
    from app.crm_core import page_service

    out, seen = [], set()
    try:
        fields = page_service.catalog(db, tenant_id, entity_type)
    except Exception:  # noqa: BLE001 - an entity without pages has no links to offer
        return []
    for f in fields:
        if f["data_type"] != "lookup" or "." in f["key"] or not f["values"] or f["key"] in seen:
            continue
        target = str(f["values"][0])
        if not _loadable(target):
            continue
        seen.add(f["key"])
        kind = "parent" if f["key"] == "parent_id" and entity_type.startswith("x_") else ("column" if f["core"] else "lookup")
        out.append({"key": f["key"], "label": f["label"], "target": target, "target_label": _label(db, tenant_id, target), "kind": kind})
    return out


def source_fields(db: Session, tenant_id: int, entity_type: str) -> list[dict[str, Any]]:
    """The fields of a record a joined field can show: every field of its page except other joined fields."""
    from app.crm_core import page_service

    try:
        fields = page_service.catalog(db, tenant_id, entity_type)
    except Exception:  # noqa: BLE001
        return []
    out = []
    for f in fields:
        if f.get("joined"):
            continue
        data_type = "text" if f["data_type"] == "lookup" else f["data_type"]  # a linked record shows as its name
        out.append({"key": f["key"], "label": f["label"], "data_type": data_type, "values": list(f["values"]) if data_type == "picklist" else [],
                    "section": f.get("section") or ""})
    if not entity_type.startswith("x_") and not any(f["key"] == "brt_id" for f in out):
        out.append({"key": "brt_id", "label": "BRT ID", "data_type": "text", "values": [], "section": "Record"})
    if entity_type.startswith("x_") and not any(f["key"] == "number" for f in out):
        out.insert(0, {"key": "number", "label": "Number", "data_type": "text", "values": [], "section": "Basics"})
    return out


def explore(db: Session, tenant_id: int, entity_type: str) -> dict[str, Any]:
    """Everything a record of this type can join, for the Page Designer: each related record up to the
    grandparent with its fields - {"paths": [{"via": [...], "path_label": "Quote → Opportunity", "level": 2,
    "target": "opportunity", "fields": [...]}]}."""
    paths: list[dict[str, Any]] = []

    def walk(current: str, via: list[str], names: list[str], targets: list[str], kinds: list[str]) -> None:
        if len(via) >= MAX_HOPS:
            return
        for link in links(db, tenant_id, current):
            if link["target"] in targets or link["target"] == entity_type and not via:
                continue  # never back down to a record already on the way up
            step_via, step_names, step_targets = via + [link["key"]], names + [link["label"]], targets + [link["target"]]
            step_kinds = kinds + [link["kind"]]
            # a step through a link field users fill in ("lookup") is empty until someone picks the record - the built-in
            # links (columns, a custom type's parent) are always there
            filled_by_users = [n for n, k in zip(step_names, step_kinds) if k == "lookup"]
            paths.append({"via": step_via, "targets": step_targets, "target": link["target"], "target_label": link["target_label"],
                          "path_label": " → ".join(step_names), "level": len(step_via), "kinds": step_kinds,
                          "level_word": LEVEL_WORDS.get(len(step_via), f"{len(step_via)} levels up"),
                          "filled_by_users": filled_by_users,
                          "note": (f"Empty until {', '.join(filled_by_users)} is filled in on the record" if filled_by_users else ""),
                          "fields": source_fields(db, tenant_id, link["target"])})
            walk(link["target"], step_via, step_names, step_targets, step_kinds)

    walk(entity_type, [], [], [entity_type], [])
    # the always-filled built-in paths first, then shortest
    paths.sort(key=lambda p: (len(p["filled_by_users"]) > 0, p["level"]))
    return {"entity_type": entity_type, "label": _label(db, tenant_id, entity_type), "max_hops": MAX_HOPS, "paths": paths}


def parse_path(text: str) -> tuple[list[str], str]:
    """"quote_id > opportunity_id > name" -> (["quote_id", "opportunity_id"], "name")."""
    parts = [p.strip() for p in str(text or "").split(PATH_SEPARATOR) if p.strip()]
    if len(parts) < 2:
        raise ValueError(f"Say the link(s) up and the field, e.g. quote_id {PATH_SEPARATOR} opportunity_id {PATH_SEPARATOR} name")
    return parts[:-1], parts[-1]


def make_spec(db: Session, tenant_id: int, entity_type: str, via: list[str], field: str) -> dict[str, Any]:
    """Checks a path up the record's relationships and returns what the definition keeps. Refused with what can be
    chosen at the step that does not fit."""
    via = [str(v).strip() for v in via or [] if str(v).strip()]
    field = str(field or "").strip()
    if not via:
        raise ValueError("Choose the related record the field comes from")
    if len(via) > MAX_HOPS:
        raise ValueError(f"A joined field reaches at most {MAX_HOPS} records up (parent, grandparent, great-grandparent)")
    current, names, targets = entity_type, [], []
    for key in via:
        options = links(db, tenant_id, current)
        link = next((l for l in options if l["key"] == key or l["label"].lower() == key.lower()), None)
        if link is None:
            raise ValueError(f"{_label(db, tenant_id, current)} has no link '{key}'. Its links: "
                             f"{', '.join(l['key'] for l in options) or 'none'}")
        if link["target"] in targets or link["target"] == entity_type:
            raise ValueError(f"{link['label']} leads back to a record already on the way")
        names.append(link["label"])
        targets.append(link["target"])
        current = link["target"]
    fields = source_fields(db, tenant_id, current)
    source = next((f for f in fields if f["key"] == field or f["label"].lower() == field.lower()), None)
    if source is None:
        raise ValueError(f"{_label(db, tenant_id, current)} has no field '{field}'")
    target_label = _label(db, tenant_id, current)
    return {"via": _keys(db, tenant_id, entity_type, via), "field": source["key"], "type": source["data_type"],
            "values": source["values"], "targets": targets, "path_label": " → ".join(names), "source_label": source["label"],
            "label": f"{target_label}: {source['label']}"}


def _keys(db: Session, tenant_id: int, entity_type: str, via: list[str]) -> list[str]:
    """The link keys of a path given by key or label."""
    out, current = [], entity_type
    for key in via:
        link = next(l for l in links(db, tenant_id, current) if l["key"] == key or l["label"].lower() == key.lower())
        out.append(link["key"])
        current = link["target"]
    return out


def dependents(db: Session, tenant_id: int, entity_type: str, key: str) -> list[CustomFieldDefinition]:
    """The joined fields that go through - or show - the field `key` of `entity_type`."""
    out = []
    for d in db.query(CustomFieldDefinition).filter(CustomFieldDefinition.tenant_id == tenant_id, CustomFieldDefinition.data_type == JOINED):
        spec = spec_of(d)
        chain = [d.entity_type] + list(spec.get("targets") or [])
        hops = list(spec.get("via") or [])
        if any(chain[i] == entity_type and hops[i] == key for i in range(len(hops))) or (chain[-1] == entity_type and spec.get("field") == key):
            out.append(d)
    return out


# ---------------------------------------------------------------- reading the value


def _load(db: Session, tenant_id: int, entity_type: str, record_id: Any):
    if record_id in (None, ""):
        return None
    try:
        record_id = int(record_id)
    except (TypeError, ValueError):
        return None
    from app.crm_core import lifecycle_service, page_records

    if entity_type.startswith("x_"):
        return lifecycle_service.get_record(db, tenant_id, entity_type, record_id)
    return page_records.get_record(db, tenant_id, entity_type, record_id)


def _stored(db: Session, tenant_id: int, entity_type: str, record_id: int, key: str) -> tuple[bool, Any]:
    """A plain custom field's value on a record (typed, its default when not set) - (is a field of it, value)."""
    from app.crm_core import custom_field_service

    defn = next((d for d in custom_field_service.list_definitions(db, tenant_id, entity_type) if d.key == key), None)
    if defn is None or is_joined(defn):
        return False, None
    row = db.query(CustomFieldValue.value).filter(CustomFieldValue.field_id == defn.id, CustomFieldValue.entity_id == record_id).first()
    return True, custom_field_service.typed(defn, row[0] if row is not None else defn.default_value)


def _value_on(db: Session, tenant_id: int, entity_type: str, obj, key: str) -> Any:
    """A field's value on a loaded record - a column, a side-table column, the party profile, or a custom field."""
    from app.crm_core import page_records

    found, value = _stored(db, tenant_id, entity_type, obj.id, key)
    if found:
        return value
    if entity_type == "party" and key in ("segment", "industry"):
        profile = getattr(obj, "profile", None)
        return getattr(profile, key, None) if profile is not None else None
    if "." in key and not entity_type.startswith("x_"):
        return page_records.column_value(db, entity_type, obj, key)
    return page_records.plain(getattr(obj, key, None))


def _shown(db: Session, tenant_id: int, entity_type: str, obj, key: str) -> Any:
    """The value a joined field shows: a linked record as its name, anything else as it is."""
    from app.crm_core import custom_record_service

    value = _value_on(db, tenant_id, entity_type, obj, key)
    link = next((l for l in links(db, tenant_id, entity_type) if l["key"] == key), None)
    if link is not None and value not in (None, ""):
        ref = custom_record_service.ref_out(db, tenant_id, link["target"], value)
        return ref["title"] if ref else value
    return value


def built_in_paths(db: Session, tenant_id: int, entity_type: str, target: str, memo: dict | None = None) -> list[tuple[list[str], list[str]]]:
    """The always-filled ways up from a record to a record of type `target` - only link columns and a custom type's
    parent, never a lookup users fill in - shortest first: [(via, targets)]."""
    memo = memo if memo is not None else {}
    cache_key = ("__built_in__", entity_type, target)
    if cache_key in memo:
        return memo[cache_key]
    found: list[tuple[list[str], list[str]]] = []

    def walk(current: str, via: list[str], targets: list[str]) -> None:
        if len(via) >= MAX_HOPS:
            return
        for link in links(db, tenant_id, current):
            if link["kind"] == "lookup" or link["target"] in targets or link["target"] == entity_type:
                continue
            step_via, step_targets = via + [link["key"]], targets + [link["target"]]
            if link["target"] == target:
                found.append((step_via, step_targets))
            walk(link["target"], step_via, step_targets)

    walk(entity_type, [], [])
    found.sort(key=lambda p: len(p[0]))
    memo[cache_key] = found
    return found


def _through_lookup(db: Session, tenant_id: int, entity_type: str, via: list[str], targets: list[str]) -> bool:
    current = entity_type
    for key, target in zip(via, targets):
        link = next((l for l in links(db, tenant_id, current) if l["key"] == key), None)
        if link is not None and link["kind"] == "lookup":
            return True
        current = target
    return False


def value(db: Session, tenant_id: int, entity_type: str, obj, defn: CustomFieldDefinition, memo: dict | None = None) -> Any:
    """Follows the definition's links up from `obj` and reads its field. A path through a link users fill in (a lookup)
    that is empty on this record falls back to the record's built-in way up to the same kind of record (an opportunity's
    "Customer Id" not picked -> Opportunity -> Lead -> Customer), so the field shows its value without anyone re-mapping
    it. None when no way up is filled."""
    spec = spec_of(defn)
    via, targets = list(spec.get("via") or []), list(spec.get("targets") or [])
    if not via or len(targets) != len(via) or not spec.get("field"):
        return None
    memo = memo if memo is not None else {}
    found = _follow(db, tenant_id, entity_type, obj, via, targets, spec["field"], memo)
    if found not in (None, "") or obj is None:
        return found
    if not _through_lookup(db, tenant_id, entity_type, via, targets):
        return found
    for alt_via, alt_targets in built_in_paths(db, tenant_id, entity_type, targets[-1], memo):
        if alt_via == via:
            continue
        alt = _follow(db, tenant_id, entity_type, obj, alt_via, alt_targets, spec["field"], memo)
        if alt not in (None, ""):
            return alt
    return found


def _follow(db: Session, tenant_id: int, entity_type: str, obj, via: list[str], targets: list[str], field: str, memo: dict) -> Any:
    current_type, current = entity_type, obj
    for key, target in zip(via, targets):
        if current is None:
            return None
        link_id = _value_on(db, tenant_id, current_type, current, key)
        if link_id in (None, ""):
            return None
        cache_key = (target, str(link_id))
        if cache_key not in memo:
            memo[cache_key] = _load(db, tenant_id, target, link_id)
        current_type, current = target, memo[cache_key]
    if current is None:
        return None
    return _shown(db, tenant_id, current_type, current, field)


def values_of(db: Session, tenant_id: int, entity_type: str, record_id: int, defs: list[CustomFieldDefinition]) -> dict[str, Any]:
    """Every joined field's value on one record (custom_field_service.get_values)."""
    obj = _load(db, tenant_id, entity_type, record_id)
    memo: dict = {}
    out: dict[str, Any] = {}
    for d in defs:
        try:
            out[d.key] = value(db, tenant_id, entity_type, obj, d, memo) if obj is not None else None
        except Exception:  # noqa: BLE001 - a path whose link or field was since removed shows empty, never breaks the record
            out[d.key] = None
    return out
