"""The entity-relationship model the Page Designer works from - every record type (built-in and the tenant's own), how they
relate, and the related records a page can list.

  relationships  many-to-one: a built-in record's link columns (an order's party_id), a tenant type's parent, a lookup
                 field (data type "lookup") - each read from the record's page catalog, so what the designer shows is what
                 a page can hold; many-to-many: the tenant's relationships (RecordRelationship)
  er(...)        the model around one record: its parents and grandparents, its children, what it is linked to - nodes
                 (records, with their fields) and edges (cardinality N:1 / 1:N / N:N, the field that carries the link)
  relations(...) what a page of a record can list as a related-records section: the records pointing at it (an order's
                 work orders, a customer's orders, a site's surveys), records hanging off it, and many-to-many links
  related_rows   one such list for one record, with the columns the page chose - only what the user may see

Joined fields (crm_core/joined_fields.py) go the other way - up the many-to-one links.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.crm_core import joined_fields, page_records

MAX_ROWS = 50


def _label(db: Session, tenant_id: int, entity_type: str) -> str:
    from app.crm_core import page_service

    return page_service.entity_label(db, tenant_id, entity_type)


def entities(db: Session, tenant_id: int) -> list[str]:
    """Every record type a page can be designed for - built-in, then the tenant's own."""
    from app.crm_core import custom_record_service
    from app.licensing import entity_available

    out = [e for e in page_records.RECORDS if entity_available(db, tenant_id, e)]
    out += [rt.entity_type for rt in custom_record_service.list_types(db, tenant_id, active_only=True) if entity_available(db, tenant_id, rt.entity_type)]
    return out


def _many_to_one(db: Session, tenant_id: int, entity_type: str) -> list[dict[str, Any]]:
    return joined_fields.links(db, tenant_id, entity_type)


def relations(db: Session, tenant_id: int, entity_type: str) -> list[dict[str, Any]]:
    """The related-record lists a page of this record can show (one-to-many and many-to-many)."""
    from app.crm_core import custom_record_service

    out: list[dict[str, Any]] = []
    for other in entities(db, tenant_id):
        for link in _many_to_one(db, tenant_id, other):
            if link["target"] != entity_type:
                continue
            if link["kind"] == "parent":
                key, kind = f"children:{other}", "children"
                label = custom_record_service.get_type(db, tenant_id, other).plural_label if other.startswith("x_") else _label(db, tenant_id, other)
            elif link["kind"] == "lookup":
                key, kind, label = f"lookup:{other}:{link['key']}", "lookup", f"{_label(db, tenant_id, other)} ({link['label']})"
            else:
                key, kind, label = f"col:{other}:{link['key']}", "column", _label(db, tenant_id, other)
            out.append({"key": key, "kind": kind, "label": label, "entity_type": other, "entity_label": _label(db, tenant_id, other),
                        "field": link["key"], "field_label": link["label"], "cardinality": "1:N"})
    # the same other record reached by two fields: name the field too
    names = [r["label"] for r in out]
    for r in out:
        if names.count(r["label"]) > 1 and r["kind"] == "column":
            r["label"] = f"{r['label']} ({r['field_label']})"
    for rel in custom_record_service.list_relationships(db, tenant_id, entity_type):
        for forward in ([True, False] if rel.from_entity_type == rel.to_entity_type else [rel.from_entity_type == entity_type]):
            other = rel.to_entity_type if forward else rel.from_entity_type
            out.append({"key": f"link:{rel.key}:{'f' if forward else 'r'}", "kind": "link", "label": rel.label if forward else rel.reverse_label,
                        "entity_type": other, "entity_label": _label(db, tenant_id, other), "field": None, "field_label": None,
                        "cardinality": "N:N", "relationship": rel.key})
    for r in out:
        r["fields"] = [{"key": f["key"], "label": f["label"], "data_type": f["data_type"]} for f in joined_fields.source_fields(db, tenant_id, r["entity_type"])]
    return out


def relation(db: Session, tenant_id: int, entity_type: str, key: str) -> dict[str, Any]:
    found = next((r for r in relations(db, tenant_id, entity_type) if r["key"] == key), None)
    if found is None:
        raise ValueError(f"{_label(db, tenant_id, entity_type)} has no related records '{key}'")
    return found


def er(db: Session, tenant_id: int, entity_type: str, depth: int = 2) -> dict[str, Any]:
    """The model around one record type, `depth` relationships out each way."""
    from app.crm_core import custom_record_service

    all_types = entities(db, tenant_id)
    if entity_type not in all_types:
        raise ValueError(f"No record type '{entity_type}'")
    edges: list[dict[str, Any]] = []
    for e in all_types:
        for link in _many_to_one(db, tenant_id, e):
            if link["target"] in all_types:
                edges.append({"id": f"{e}.{link['key']}", "from": e, "to": link["target"], "kind": link["kind"], "field": link["key"],
                              "label": link["label"], "cardinality": "N:1"})
    for rel in custom_record_service.list_relationships(db, tenant_id):
        if rel.from_entity_type in all_types and rel.to_entity_type in all_types:
            edges.append({"id": f"rel.{rel.key}", "from": rel.from_entity_type, "to": rel.to_entity_type, "kind": "link", "field": None,
                          "label": f"{rel.label} / {rel.reverse_label}", "cardinality": "N:N", "relationship": rel.key})
    # the records within `depth` of the focal one, either direction
    level = {entity_type: 0}
    frontier = [entity_type]
    for d in range(1, max(1, min(depth, 4)) + 1):
        nxt = []
        for e in frontier:
            for edge in edges:
                for a, b in ((edge["from"], edge["to"]), (edge["to"], edge["from"])):
                    if a == e and b not in level:
                        level[b] = d
                        nxt.append(b)
        frontier = nxt
    kept = [e for e in edges if e["from"] in level and e["to"] in level]
    nodes = []
    for e, d in level.items():
        fields = joined_fields.source_fields(db, tenant_id, e)
        nodes.append({"entity_type": e, "label": _label(db, tenant_id, e), "custom": e.startswith("x_"), "level": d, "focal": e == entity_type,
                      "fields": [{"key": f["key"], "label": f["label"], "data_type": f["data_type"]} for f in fields],
                      "parents": [x["to"] for x in kept if x["from"] == e and x["cardinality"] == "N:1"],
                      "children": [x["from"] for x in kept if x["to"] == e and x["cardinality"] == "N:1"]})
    nodes.sort(key=lambda n: (n["level"], n["label"]))
    return {"entity_type": entity_type, "label": _label(db, tenant_id, entity_type), "depth": depth, "nodes": nodes, "edges": kept,
            "joins": joined_fields.explore(db, tenant_id, entity_type)["paths"], "relations": relations(db, tenant_id, entity_type)}


# ---------------------------------------------------------------- the related records of one record


def _title(db: Session, tenant_id: int, entity_type: str, obj) -> str:
    from app.crm_core import custom_record_service

    if entity_type.startswith("x_") or entity_type in ("party", "opportunity", "lead"):
        return custom_record_service.title_of(db, tenant_id, entity_type, obj)
    name = getattr(obj, "name", None) or getattr(obj, "title", None) or getattr(obj, "subject", None) or getattr(obj, "offering_name", None)
    return f"{_label(db, tenant_id, entity_type)} #{obj.id}" + (f" · {name}" if name else "")


def _ids(db: Session, tenant_id: int, rel: dict[str, Any], record_id: int, entity_type: str) -> list[int]:
    from app.models.custom_fields import CustomFieldDefinition, CustomFieldValue
    from app.models.custom_records import CustomRecord, RecordLink, RecordRelationship

    kind, other = rel["kind"], rel["entity_type"]
    if kind == "children":
        from app.crm_core import custom_record_service

        rt = custom_record_service.get_type(db, tenant_id, other)
        return [i for (i,) in db.query(CustomRecord.id).filter(CustomRecord.tenant_id == tenant_id, CustomRecord.type_id == rt.id,
                                                                CustomRecord.parent_id == record_id).order_by(CustomRecord.id.desc()).limit(500)]
    if kind == "lookup":
        d = db.query(CustomFieldDefinition).filter(CustomFieldDefinition.tenant_id == tenant_id, CustomFieldDefinition.entity_type == other,
                                                   CustomFieldDefinition.key == rel["field"]).first()
        if d is None:
            return []
        return sorted({int(e) for (e,) in db.query(CustomFieldValue.entity_id).filter(CustomFieldValue.field_id == d.id,
                                                                                       CustomFieldValue.value == str(record_id))}, reverse=True)
    if kind == "column":
        model = page_records.model_of(other)
        column = getattr(model, rel["field"], None) if model is not None else None
        if column is None:
            return []
        query = db.query(model.id).filter(column == record_id)
        if hasattr(model, "tenant_id"):
            query = query.filter(model.tenant_id == tenant_id)
        return [i for (i,) in query.order_by(model.id.desc()).limit(500)]
    if kind == "link":
        r = db.query(RecordRelationship).filter(RecordRelationship.tenant_id == tenant_id, RecordRelationship.key == rel["relationship"]).first()
        if r is None:
            return []
        forward = rel["key"].endswith(":f")
        if forward:
            return [i for (i,) in db.query(RecordLink.to_id).filter(RecordLink.relationship_id == r.id, RecordLink.from_id == record_id)]
        return [i for (i,) in db.query(RecordLink.from_id).filter(RecordLink.relationship_id == r.id, RecordLink.to_id == record_id)]
    return []


def related_rows(db: Session, access, entity_type: str, record_id: int, key: str, columns: list[str] | None = None,
                 limit: int = 10) -> dict[str, Any]:
    from app.crm_core import access_service

    rel = relation(db, access.tenant_id, entity_type, key)
    other = rel["entity_type"]
    fields = {f["key"]: f for f in rel["fields"]}
    cols = [c for c in (columns or []) if c in fields][:8] or [f["key"] for f in rel["fields"] if f["key"] not in ("brt_id", "number")][:3]
    rows, total = [], 0
    for rid in _ids(db, access.tenant_id, rel, record_id, entity_type):
        try:
            if not access_service.can_see(db, access, other, rid):
                continue
        except Exception:  # noqa: BLE001 - a record type without visibility rules: the tenant's own
            pass
        total += 1
        if len(rows) >= max(1, min(limit, MAX_ROWS)):
            continue
        obj = joined_fields._load(db, access.tenant_id, other, rid)
        if obj is None:
            continue
        rows.append({"id": rid, "title": _title(db, access.tenant_id, other, obj),
                     "values": {c: _plain(joined_fields._shown(db, access.tenant_id, other, obj, c)) for c in cols}})
    return {"relation": key, "label": rel["label"], "entity_type": other, "entity_label": rel["entity_label"], "total": total,
            "columns": [{"key": c, "label": fields[c]["label"], "data_type": fields[c]["data_type"]} for c in cols], "rows": rows}


def _plain(value: Any) -> Any:
    return page_records.plain(value)
