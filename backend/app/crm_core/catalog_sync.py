"""Catalog synchronisation - the Product Master kept in step with the systems that use it: billing, provisioning /
service catalogs, service orchestrators and resource inventories (models/product_master.py: CatalogSystem,
CatalogXref, CatalogSyncRun; intents INT-173..175).

  systems         a connected system: what kind it is, which records it receives (products, CFS / RFS services,
                  resources), which of them (product lines, SID types, technologies, only what products use),
                  when (by hand, or with every catalog publication) and how it is reached:
                    simulated          a stand-in that answers like the real one, logged in the Integration Hub
                    hub                an Integration Hub operation - the real system, with its auth, retries,
                                       queue and log (push operation; a pull operation to reconcile)
                    builtin_inventory  BRT 360's own Inventory - resources become its item types
                  Templates start the common ones in one step.
  mapping         per record kind, rules from our canonical document to the system's fields: rename, constant,
                  value map ("telecom_services_standard" -> "GST18"), default, required, transform. Without rules the
                  canonical document goes as it is; keep_unmapped sends the fields no rule names unchanged.
  cross-reference CatalogXref - this product / service / resource IS that record over there: its id and code
                  there, the checksum of what was last sent, and how the link stands (linked, sent - waiting for
                  the system's answer, manual, failed, retired). Every document sent carries the ids the record
                  has in the other systems (externalIds), down its decomposition.
  push            sync(): only what is new (create), changed since it was last sent (update) or retired (retire);
                  a product goes only once it is ready for the layer it feeds. One record failing never stops the rest.
  reconcile       reconcile(): what the system holds against what we have - in step, changed here, only there,
                  missing there, never sent - and records that match by code or name are linked (cross-referenced)
                  instead of being created twice.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crm_core import product_master as master
from app.models.product_master import (
    DELIVERIES, ENTITY_KINDS, SYSTEM_KINDS, TRIGGERS, CatalogItem, CatalogSyncRun, CatalogSystem, CatalogXref, ServiceSpec, SidLink,
)
from app.timeutils import utcnow


class SyncError(master.ProductMasterError):
    pass


KIND_LABELS = {"billing": "Billing", "provisioning": "Provisioning / service catalog", "orchestration": "Service orchestration",
               "inventory": "Resource inventory"}
DELIVERY_LABELS = {"simulated": "Simulated - logged in the Integration Hub", "hub": "Integration Hub operation - the real system",
                   "builtin_inventory": "BRT 360 Inventory (built in)"}
ENTITY_LABELS = {"product": "Products", "service": "Services (CFS / RFS)", "resource": "Resources"}
TRIGGER_LABELS = {"manual": "When asked", "on_publish": "With every catalog publication"}
# the product document a kind of system gets, and the layer whose readiness lets a product go to it
PRODUCT_DOC = {"billing": "billing", "provisioning": "provisioning", "orchestration": "provisioning", "inventory": "provisioning"}
GATE = {"billing": "billing", "provisioning": "provisioning", "orchestration": "provisioning", "inventory": "provisioning"}
# simulated: (stub system, path, id prefix)
STUB = {"billing": ("stub_billing", "/pdc/v1/chargeOffers/sync", "CO"),
        "provisioning": ("stub_network", "/serviceCatalogManagement/v4/serviceCandidate/sync", "SC"),
        "orchestration": ("stub_network", "/serviceCatalogManagement/v4/serviceSpecification/sync", "SS"),
        "inventory": ("stub_inventory", "/resourceCatalogManagement/v4/resourceSpecification/sync", "RS")}
TRANSFORMS = ("trim", "upper", "lower", "title", "digits", "number", "integer", "boolean", "date", "string", "join")
MAX_PER_RUN = 200
HUB_KEYS = ("push_operation", "pull_operation", "reply_id_path", "pull_items_path", "pull_id_path", "pull_code_path", "pull_name_path")
_LAYER_KIND = {"cfs": "service", "rfs": "service", "resource": "resource"}

TEMPLATES: list[dict[str, Any]] = [
    {"key": "billing", "code": "BILLING", "name": "Billing - charge offers", "kind": "billing", "entities": ["product"], "delivery": "simulated",
     "description": "Charge offers (charge code, GL account, tax, revenue type, prices) for every product ready for billing.",
     "mapping": {"product": [{"target": "taxCode", "source": "taxCategory", "map": {"telecom_services_standard": "GST18", "goods_standard": "GST18-G"}},
                             {"target": "offerCode", "source": "productCode"}, {"target": "sourceSystem", "value": "BRT360"}]}},
    {"key": "service_catalog", "code": "SERVICE_CATALOG", "name": "Provisioning - service catalog (TMF633)", "kind": "provisioning",
     "entities": ["product", "service"], "delivery": "simulated",
     "description": "Each product's service catalog entry with its CFS -> RFS -> resource decomposition, and the services themselves."},
    {"key": "orchestrator", "code": "ORCHESTRATOR", "name": "Service orchestrator - service specifications", "kind": "orchestration",
     "entities": ["service", "resource"], "delivery": "simulated", "filters": {"only_used": True},
     "description": "The CFS / RFS specifications and resources the orchestrator decomposes orders into - only those products use."},
    {"key": "oss_inventory", "code": "OSS_INVENTORY", "name": "Resource inventory (TMF634)", "kind": "inventory", "entities": ["resource"],
     "delivery": "simulated", "description": "Resource specifications for the network inventory: ONT, SIM, IP address ..."},
    {"key": "brt_inventory", "code": "BRT_INVENTORY", "name": "BRT 360 Inventory", "kind": "inventory", "entities": ["resource"],
     "delivery": "builtin_inventory", "description": "Every resource of the catalog as an item type of BRT 360's own Inventory - matched to the "
                                                     "types already there, new ones added."},
]


def _j(raw: str | None, default: Any) -> Any:
    try:
        value = json.loads(raw or "")
    except (TypeError, ValueError):
        return default
    return value if isinstance(value, type(default)) else default


def _split(raw: Any) -> list[str]:
    return master._split(raw)


def _norm(text: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", re.sub(r"^(?:cfs|rfs|res|po|bpo|ps)-", "", str(text or "").strip().lower()))


# ---------------------------------------------------------------- mapping


def _dig(obj: Any, path: str) -> Any:
    if not path:
        return obj
    for part in re.findall(r"[^.\[\]]+", str(path)):
        if isinstance(obj, list) and part.isdigit():
            obj = obj[int(part)] if len(obj) > int(part) else None
        elif isinstance(obj, dict):
            obj = obj.get(part)
        else:
            return None
        if obj is None:
            return None
    return obj


def _put(out: dict[str, Any], path: str, value: Any) -> None:
    parts = [p for p in str(path).split(".") if p]
    node = out
    for p in parts[:-1]:
        if not isinstance(node.get(p), dict):
            node[p] = {}
        node = node[p]
    node[parts[-1]] = value


def _transform(name: str, value: Any) -> Any:
    if name == "join":
        return ", ".join(str(v) for v in value) if isinstance(value, list) else str(value)
    if isinstance(value, (dict, list)):
        return value
    text = str(value).strip()
    if name == "trim":
        return text
    if name in ("upper", "lower", "title"):
        return getattr(text, name)()
    if name == "digits":
        return re.sub(r"\D", "", text)
    if name in ("number", "integer"):
        number = float(re.sub(r"[^\d.\-]", "", text) or "x")
        return int(number) if name == "integer" or number.is_integer() else number
    if name == "boolean":
        return text.lower() in ("1", "true", "yes", "y", "on")
    if name == "date":
        return dt.date.fromisoformat(text[:10]).isoformat()
    return text


def _value_map(raw: Any) -> dict[str, Any]:
    """{ours: theirs} - from a dict, or text "a=b; c=d" (one pair per line or ;)."""
    if isinstance(raw, dict):
        return {str(k).strip(): v for k, v in raw.items() if str(k).strip()}
    out: dict[str, Any] = {}
    for pair in re.split(r"[;\n]", str(raw or "")):
        left, sep, right = pair.partition("=")
        if sep and left.strip():
            out[left.strip()] = right.strip()
    return out


def clean_rules(raw: Any) -> list[dict[str, Any]]:
    """The mapping rules of one record kind, or a SyncError a person can act on."""
    if raw in (None, "", []):
        return []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            raise SyncError("Mapping rules are a JSON list") from exc
    if isinstance(raw, dict):  # the simple form {source: target}
        raw = [{"source": k, "target": v} for k, v in raw.items()]
    if not isinstance(raw, list):
        raise SyncError("Mapping rules are a list of {target, source, ...}")
    rules = []
    for n, r in enumerate(raw, 1):
        if not isinstance(r, dict):
            raise SyncError(f"Mapping rule {n} is not a rule")
        target = str(r.get("target") or "").strip()
        if not target:
            if not any(str(r.get(k) or "").strip() for k in ("source", "value")):
                continue  # an empty row of the editor
            raise SyncError(f"Mapping rule {n} needs the system's field name (target)")
        if not re.fullmatch(r"[A-Za-z_@$][\w@$-]*(?:\.[A-Za-z_@$][\w@$-]*)*", target):
            raise SyncError(f"'{target}' is not a field name (letters, digits, _ - and . for a nested field)")
        transform = str(r.get("transform") or "").strip()
        if transform and transform not in TRANSFORMS:
            raise SyncError(f"Rule {target}: transform must be one of {', '.join(TRANSFORMS)}")
        rule: dict[str, Any] = {"target": target}
        if str(r.get("source") or "").strip():
            rule["source"] = str(r["source"]).strip()
        if r.get("value") not in (None, ""):
            rule["value"] = r["value"]
        if "source" not in rule and "value" not in rule:
            raise SyncError(f"Rule {target}: take it from a field of ours (source) or give a fixed value")
        if transform:
            rule["transform"] = transform
        table = _value_map(r.get("map"))
        if table:
            rule["map"] = table
        if r.get("default") not in (None, ""):
            rule["default"] = r["default"]
        if r.get("required"):
            rule["required"] = True
        rules.append(rule)
    targets = [r["target"] for r in rules]
    dupes = sorted({t for t in targets if targets.count(t) > 1})
    if dupes:
        raise SyncError(f"Two rules fill the same field: {', '.join(dupes)}")
    return rules


def clean_mapping(raw: Any) -> dict[str, list[dict[str, Any]]]:
    if raw in (None, ""):
        return {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as exc:
            raise SyncError("The mapping is JSON: {\"product\": [rules], \"service\": [...], \"resource\": [...]}") from exc
    if not isinstance(raw, dict):
        raise SyncError("The mapping is per record kind: {\"product\": [rules], ...}")
    out = {}
    for kind, rules in raw.items():
        if kind not in ENTITY_KINDS:
            raise SyncError(f"Mapping for '{kind}'? Record kinds are {', '.join(ENTITY_KINDS)}")
        cleaned = clean_rules(rules)
        if cleaned:
            out[kind] = cleaned
    return out


def map_document(doc: dict[str, Any], rules: list[dict[str, Any]], keep_unmapped: bool = True) -> dict[str, Any]:
    """Our canonical document as the system's: the rules applied (a renamed field leaves its old name), the rest
    kept as it is (keep_unmapped) or dropped."""
    if not rules:
        return dict(doc)
    values: list[tuple[str, Any]] = []
    renamed: set[str] = set()
    for rule in rules:
        target = rule["target"]
        if "value" in rule:
            value = rule["value"]
        else:
            source = rule.get("source", "")
            value = _dig(doc, source)
            if "." not in source and source != target:
                renamed.add(source)
        if value is not None and isinstance(rule.get("map"), dict):
            table = {str(k).strip().lower(): v for k, v in rule["map"].items()}
            value = table.get(str(value).strip().lower(), value) if not isinstance(value, (dict, list)) else value
        if value in (None, "", []):
            if rule.get("default") not in (None, ""):
                value = rule["default"]
            elif rule.get("required"):
                raise SyncError(f"{doc.get('name') or 'This record'} has no {rule.get('source') or target} - the system requires its {target}")
        if value not in (None, "") and rule.get("transform"):
            try:
                value = _transform(rule["transform"], value)
            except (ValueError, TypeError) as exc:
                raise SyncError(f"{target}: '{value}' is not a valid {rule['transform']}") from exc
        values.append((target, value))
    targets = {t.split(".")[0] for t, _ in values}
    out = {k: v for k, v in doc.items() if k not in renamed or k in targets} if keep_unmapped else {}
    for target, value in values:
        if value is not None:
            _put(out, target, value)
    return out


def _strip_xrefs(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _strip_xrefs(v) for k, v in obj.items() if k != "externalIds"}
    if isinstance(obj, list):
        return [_strip_xrefs(v) for v in obj]
    return obj


def digest(doc: dict[str, Any]) -> str:
    """What decides that a record changed since it was last sent - the ids it has elsewhere don't."""
    return hashlib.sha256(json.dumps(_strip_xrefs(doc), sort_keys=True, default=str).encode()).hexdigest()


def field_paths(doc: Any, prefix: str = "", depth: int = 0) -> list[str]:
    """The fields of a document a mapping can take from - for the editor's picker."""
    out: list[str] = []
    if isinstance(doc, dict) and depth < 3:
        for k, v in doc.items():
            path = f"{prefix}.{k}" if prefix else k
            if k == "externalIds":
                out.append(path)
                continue
            out.append(path)
            if isinstance(v, dict):
                out += field_paths(v, path, depth + 1)
            elif isinstance(v, list) and v and isinstance(v[0], dict):
                out += field_paths(v[0], f"{path}.0", depth + 1)
    return out


# ---------------------------------------------------------------- systems


def system_of(db: Session, tenant_id: int, ref: Any) -> CatalogSystem:
    """A system by its code or name - or by its kind ("billing") when the tenant has exactly one of that kind."""
    text = str(ref or "").strip()
    if not text:
        raise SyncError("Say which system")
    q = db.query(CatalogSystem).filter(CatalogSystem.tenant_id == tenant_id)
    row = (q.filter(func.lower(CatalogSystem.code) == text.lower()).first() or q.filter(func.lower(CatalogSystem.name) == text.lower()).first())
    if row is None:
        word = re.sub(r"\s+(?:system|layer)$", "", text.lower()).strip()
        word = {"provisioning system": "provisioning", "service catalog": "provisioning", "orchestrator": "orchestration",
                "oss": "provisioning", "brm": "billing"}.get(word, word)
        of_kind = q.filter(CatalogSystem.kind == word).all() if word in SYSTEM_KINDS else []
        if len(of_kind) == 1:
            row = of_kind[0]
        elif len(of_kind) > 1:
            raise SyncError(f"There are {len(of_kind)} {KIND_LABELS[word].lower()} systems - say which: {', '.join(s.code for s in of_kind)}")
    if row is None:
        raise SyncError(f"No connected system '{text}' - connect it first (Catalog -> Sync)")
    return row


def _code(text: str) -> str:
    return re.sub(r"[^A-Z0-9_]", "_", str(text or "").strip().upper()).strip("_")[:40]


def save_system(db: Session, tenant_id: int, data: dict[str, Any]) -> tuple[CatalogSystem, bool, list[str]]:
    """Connect a system or change one. Returns (system, created?, what changed)."""
    template = next((t for t in TEMPLATES if t["key"] == str(data.get("template") or "").strip().lower()), None)
    if data.get("template") and template is None:
        raise SyncError(f"No template '{data['template']}' - use one of {', '.join(t['key'] for t in TEMPLATES)}")
    code = _code(data.get("code") or "")
    row = None
    if code:
        row = db.query(CatalogSystem).filter(CatalogSystem.tenant_id == tenant_id, CatalogSystem.code == code).first()
    elif data.get("name"):
        row = db.query(CatalogSystem).filter(CatalogSystem.tenant_id == tenant_id, func.lower(CatalogSystem.name) == str(data["name"]).strip().lower()).first()
    created = row is None
    base: dict[str, Any] = dict(template or {}) if created else {}
    values = {**base, **{k: v for k, v in data.items() if v is not None and k != "template"}}
    if created:
        code = code or _code(values.get("code") or values.get("name") or "")
        if not code:
            raise SyncError("A system needs a code or a name (or start from a template)")
        if db.query(CatalogSystem.id).filter(CatalogSystem.tenant_id == tenant_id, CatalogSystem.code == code).first():
            n = 2
            while db.query(CatalogSystem.id).filter(CatalogSystem.tenant_id == tenant_id, CatalogSystem.code == f"{code}_{n}").first():
                n += 1
            code = f"{code}_{n}"
        row = CatalogSystem(tenant_id=tenant_id, code=code, name=str(values.get("name") or code.replace("_", " ").title())[:200],
                            kind=str(values.get("kind") or ""), delivery="simulated", entities="product", trigger="manual")
        db.add(row)
    changed: list[str] = []

    def put(attr: str, value: Any, label: str) -> None:
        if getattr(row, attr) != value:
            setattr(row, attr, value)
            changed.append(label)

    if values.get("name") and not created:
        put("name", str(values["name"]).strip()[:200], "Name")
    kind = str(values.get("kind") or row.kind or "").strip().lower()
    if kind not in SYSTEM_KINDS:
        raise SyncError(f"What kind of system is it? {', '.join(SYSTEM_KINDS)}")
    put("kind", kind, "Kind")
    delivery = str(values.get("delivery") or row.delivery or "simulated").strip().lower()
    if delivery not in DELIVERIES:
        raise SyncError(f"Delivery must be one of {', '.join(DELIVERIES)}")
    if delivery == "builtin_inventory" and kind != "inventory":
        raise SyncError("BRT 360's own Inventory is an inventory system")
    put("delivery", delivery, "Delivery")
    if "entities" in values:
        words = {"products": "product", "services": "service", "cfs": "service", "rfs": "service", "resources": "resource"}
        entities = [words.get(e.lower(), e.lower()) for e in _split(values["entities"])]
        bad = [e for e in entities if e not in ENTITY_KINDS]
        if bad or not entities:
            raise SyncError(f"It receives products, services and / or resources - not {', '.join(bad) or 'nothing'}")
        if delivery == "builtin_inventory" and entities != ["resource"]:
            raise SyncError("BRT 360's Inventory keeps resources only - its item types")
        put("entities", ",".join(e for e in ENTITY_KINDS if e in entities), "Records it receives")
    elif delivery == "builtin_inventory":
        put("entities", "resource", "Records it receives")
    trigger = str(values.get("trigger") or row.trigger or "manual").strip().lower()
    if trigger not in TRIGGERS:
        raise SyncError(f"Sync {' or '.join(TRIGGERS)}")
    put("trigger", trigger, "When it syncs")
    if "filters" in values:
        f = values["filters"] if isinstance(values["filters"], dict) else _j(str(values["filters"]), {})
        filters = {k: _split(f.get(k)) for k in ("product_lines", "sid_types", "technologies") if _split(f.get(k))}
        bad = [s for s in filters.get("sid_types", []) if s not in master.SID_TYPES]
        if bad:
            raise SyncError(f"SID types are {', '.join(master.SID_TYPES)}")
        if f.get("only_used") in (True, "true", "1", 1, "yes"):
            filters["only_used"] = True
        put("filters_json", json.dumps(filters, sort_keys=True), "Filters")
    if "mapping" in values:
        put("mapping_json", json.dumps(clean_mapping(values["mapping"]), sort_keys=True), "Mapping")
    if "keep_unmapped" in values:
        put("keep_unmapped", values["keep_unmapped"] in (True, "true", "1", 1, "yes"), "Send unmapped fields")
    hub = _j(row.hub_json, {})
    for key in HUB_KEYS:
        if key in values:
            value = str(values[key] or "").strip()
            value = value.upper() if key.endswith("_operation") else value
            if hub.get(key, "") != value:
                hub[key] = value
                changed.append(key.replace("_", " ").capitalize())
    hub = {k: v for k, v in hub.items() if v}
    row.hub_json = json.dumps(hub, sort_keys=True)
    if delivery == "hub" and not hub.get("push_operation"):
        raise SyncError("Name the Integration Hub operation that sends a record to it (push operation) - Admin -> Integration Hub -> Operations")
    if "description" in values:
        put("description", str(values["description"] or ""), "Description")
    if "is_active" in values:
        on = values["is_active"] not in (False, "false", "0", 0, "no", "off")
        put("is_active", on, "Switched on" if on else "Switched off")
    db.flush()
    return row, created, changed


def system_out(db: Session, tenant_id: int, s: CatalogSystem, with_plan: bool = True) -> dict[str, Any]:
    counts = dict(db.query(CatalogXref.status, func.count(CatalogXref.id)).filter(CatalogXref.system_id == s.id).group_by(CatalogXref.status).all())
    last = db.query(CatalogSyncRun).filter(CatalogSyncRun.system_id == s.id).order_by(CatalogSyncRun.id.desc()).first()
    out = {"id": s.id, "brt_id": s.brt_id, "code": s.code, "name": s.name, "kind": s.kind, "kind_label": KIND_LABELS[s.kind],
           "delivery": s.delivery, "delivery_label": DELIVERY_LABELS[s.delivery], "entities": _split(s.entities), "trigger": s.trigger,
           "trigger_label": TRIGGER_LABELS[s.trigger], "filters": _j(s.filters_json, {}), "mapping": _j(s.mapping_json, {}),
           "keep_unmapped": s.keep_unmapped, "hub": _j(s.hub_json, {}), "is_active": s.is_active, "description": s.description,
           "xrefs": {k: int(v) for k, v in counts.items()}, "last_run": run_out(last) if last else None, "updated_at": s.updated_at}
    if with_plan and s.is_active:
        rows = plan(db, tenant_id, s)
        out["pending"] = {a: sum(1 for r in rows if r["action"] == a) for a in ("create", "update", "retire")}
        out["blocked"] = sum(1 for r in rows if r["action"] == "blocked")
        out["in_step"] = sum(1 for r in rows if r["action"] == "none")
    return out


def overview(db: Session, tenant_id: int) -> dict[str, Any]:
    systems = db.query(CatalogSystem).filter(CatalogSystem.tenant_id == tenant_id).order_by(CatalogSystem.name).all()
    rows = [system_out(db, tenant_id, s) for s in systems]
    return {"systems": rows, "templates": [{k: v for k, v in t.items()} for t in TEMPLATES],
            "kpis": {"systems": len(rows), "active": sum(1 for r in rows if r["is_active"]),
                     "xrefs": sum(sum(r["xrefs"].values()) for r in rows),
                     "pending": sum(sum(r.get("pending", {}).values()) for r in rows),
                     "failed": sum(r["xrefs"].get("failed", 0) for r in rows)},
            "options": {"kinds": [{"key": k, "label": v} for k, v in KIND_LABELS.items()],
                        "deliveries": [{"key": k, "label": v} for k, v in DELIVERY_LABELS.items()],
                        "entities": [{"key": k, "label": v} for k, v in ENTITY_LABELS.items()],
                        "triggers": [{"key": k, "label": v} for k, v in TRIGGER_LABELS.items()], "transforms": list(TRANSFORMS),
                        "sid_types": list(master.SID_TYPES)},
            "runs": [run_out(r) for r in db.query(CatalogSyncRun).filter(CatalogSyncRun.tenant_id == tenant_id).order_by(CatalogSyncRun.id.desc()).limit(15)]}


# ---------------------------------------------------------------- what a system gets


def _xref_index(db: Session, tenant_id: int) -> dict[tuple[str, int], dict[str, str]]:
    """(record kind, id) -> {system code: its id there}."""
    out: dict[tuple[str, int], dict[str, str]] = {}
    rows = (db.query(CatalogXref.entity_kind, CatalogXref.entity_id, CatalogSystem.code, CatalogXref.external_id)
            .join(CatalogSystem, CatalogSystem.id == CatalogXref.system_id)
            .filter(CatalogXref.tenant_id == tenant_id, CatalogXref.external_id != ""))
    for kind, entity_id, code, external in rows:
        out.setdefault((kind, entity_id), {})[code] = external
    return out


def spec_document(db: Session, tenant_id: int, s: ServiceSpec) -> dict[str, Any]:
    below = master._links_from(db, tenant_id, "spec", s.id)
    return {"@type": "ResourceSpecification" if s.layer == "resource" else "ServiceSpecification", "id": s.code, "code": s.code, "name": s.name,
            "layer": s.layer, "category": {"cfs": "CustomerFacingServiceSpecification", "rfs": "ResourceFacingServiceSpecification",
                                           "resource": "ResourceSpecification"}[s.layer],
            "description": s.description, "technology": s.technology, "system": s.system, "lifecycleStatus": s.lifecycle,
            "characteristics": _j(s.characteristics_json, []),
            "realisedBy": [{"code": t.code, "name": t.name, "layer": t.layer, "cardinality": f"{link.min_qty}..{link.max_qty}", "role": link.role,
                            "condition": link.condition} for link, t in below]}


def canonical(db: Session, tenant_id: int, system: CatalogSystem, kind: str, obj: CatalogItem | ServiceSpec) -> dict[str, Any]:
    """Our document of a record for this kind of system - before its mapping, without cross-references."""
    if kind == "product":
        doc = master.payload(db, tenant_id, obj, PRODUCT_DOC[system.kind])
        doc.setdefault("productCode", obj.code)
        doc.setdefault("lifecycleStatus", master.LIFECYCLE_LABELS[obj.lifecycle])
        doc.setdefault("sidType", obj.sid_type)
        doc.setdefault("productLine", obj.product_line)
        return doc
    return spec_document(db, tenant_id, obj)


def _with_xrefs(doc: dict[str, Any], kind: str, entity_id: int, index: dict[tuple[str, int], dict[str, str]], spec_ids: dict[str, tuple[str, int]]) -> dict[str, Any]:
    """The document carrying the ids its record - and every service / resource in it - has in the other systems."""
    out = json.loads(json.dumps(doc, default=str))
    out["externalIds"] = dict(index.get((kind, entity_id), {}))

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            code = node.get("code")
            if code and node is not out and str(code).lower() in spec_ids:
                node["externalIds"] = dict(index.get(spec_ids[str(code).lower()], {}))
            for key, value in list(node.items()):
                if key != "externalIds":
                    walk(value)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(out)
    return out


def _used_spec_ids(db: Session, tenant_id: int, item_ids: list[int]) -> set[int]:
    """Every service / resource the products decompose into."""
    seen: set[int] = set()
    frontier = [t for (t,) in db.query(SidLink.target_spec_id).filter(SidLink.tenant_id == tenant_id, SidLink.source_kind == "item",
                                                                         SidLink.source_id.in_(item_ids or [-1]))]
    while frontier:
        new = [i for i in frontier if i not in seen]
        seen.update(new)
        frontier = [t for (t,) in db.query(SidLink.target_spec_id).filter(SidLink.tenant_id == tenant_id, SidLink.source_kind == "spec",
                                                                            SidLink.source_id.in_(new or [-1]))]
    return seen


def scope(db: Session, tenant_id: int, system: CatalogSystem) -> list[tuple[str, CatalogItem | ServiceSpec]]:
    """The records this system receives, by its entities and filters (retired ones too - they are retired there)."""
    kinds = _split(system.entities)
    filters = _j(system.filters_json, {})
    lines = {x.lower() for x in filters.get("product_lines") or []}
    sid_types = set(filters.get("sid_types") or [])
    techs = [x.lower() for x in filters.get("technologies") or []]
    out: list[tuple[str, Any]] = []
    master.ensure_items(db, tenant_id)
    items = (db.query(CatalogItem).filter(CatalogItem.tenant_id == tenant_id, CatalogItem.lifecycle.in_(("approved", "launched", "retired")))
             .order_by(func.lower(CatalogItem.name)).all())
    items = [i for i in items if (not lines or (i.product_line or "").lower() in lines) and (not sid_types or i.sid_type in sid_types)]
    if "product" in kinds:
        out += [("product", i) for i in items]
    layers = [layer for layer, k in _LAYER_KIND.items() if k in kinds]
    if layers:
        specs = (db.query(ServiceSpec).filter(ServiceSpec.tenant_id == tenant_id, ServiceSpec.layer.in_(layers), ServiceSpec.lifecycle.in_(("active", "retired")))
                 .order_by(ServiceSpec.layer, func.lower(ServiceSpec.name)).all())
        if techs:
            specs = [s for s in specs if any(t in (s.technology or "").lower() for t in techs)]
        if filters.get("only_used"):
            used = _used_spec_ids(db, tenant_id, [i.id for i in items if i.lifecycle != "retired"])
            specs = [s for s in specs if s.id in used or s.lifecycle == "retired"]
        out += [(_LAYER_KIND[s.layer], s) for s in specs]
    return out


def _xrefs(db: Session, system: CatalogSystem) -> dict[tuple[str, int], CatalogXref]:
    return {(x.entity_kind, x.entity_id): x for x in db.query(CatalogXref).filter(CatalogXref.system_id == system.id)}


def plan(db: Session, tenant_id: int, system: CatalogSystem, *, mapping: dict[str, Any] | None = None, keep_unmapped: bool | None = None,
         only: set[tuple[str, int]] | None = None, force: bool = False, documents: bool = False) -> list[dict[str, Any]]:
    """Per record of the system's scope: what a sync would do - create, update, retire, nothing (in step) or held
    back (not ready for the layer it feeds, or its mapping can't be applied)."""
    rules = clean_mapping(mapping) if mapping is not None else _j(system.mapping_json, {})
    keep = system.keep_unmapped if keep_unmapped is None else keep_unmapped
    xrefs = _xrefs(db, system)
    index = _xref_index(db, tenant_id) if documents else {}
    spec_ids = {s.code.lower(): (_LAYER_KIND[s.layer], s.id) for s in master.specs(db, tenant_id) if s.code} if documents else {}
    rows = []
    for kind, obj in scope(db, tenant_id, system):
        if only is not None and (kind, obj.id) not in only:
            continue
        x = xrefs.get((kind, obj.id))
        row: dict[str, Any] = {"kind": kind, "entity_id": obj.id, "name": obj.name, "code": obj.code, "external_id": x.external_id if x else "",
                               "xref_status": x.status if x else "", "layer": getattr(obj, "layer", "product"), "blockers": []}
        if obj.lifecycle == "retired":
            if x is None or x.status == "retired" or not (x.external_id or x.status == "sent"):
                continue  # never there, or retired there already
            row["action"] = "retire"
        elif kind == "product":
            ready = master.readiness(master.checks(db, tenant_id, obj))[GATE[system.kind]]
            if not ready["ready"]:
                row.update(action="blocked", blockers=ready["blockers"])
                rows.append(row)
                continue
        try:
            base = canonical(db, tenant_id, system, kind, obj)
            if row.get("action") == "retire":
                base["lifecycleStatus"] = "retired" if kind != "product" else master.LIFECYCLE_LABELS["retired"]
            mapped = map_document(base, rules.get(kind, []), keep)
        except master.ProductMasterError as exc:
            row.update(action="blocked", blockers=[str(exc)])
            rows.append(row)
            continue
        row["digest"] = digest(mapped)
        if "action" not in row:
            if x is None or (not x.external_id and x.status not in ("sent", "manual")):
                row["action"] = "create"
            elif force or x.checksum != row["digest"]:
                row["action"] = "update"
            else:
                row["action"] = "none"
        if documents:
            row["document"] = map_document(_with_xrefs(base, kind, obj.id, index, spec_ids), rules.get(kind, []), keep)
        rows.append(row)
    return rows


def preview(db: Session, tenant_id: int, system: CatalogSystem, *, mapping: Any = None, keep_unmapped: bool | None = None,
            limit: int = 25) -> dict[str, Any]:
    """What a sync would send, documents included - with an unsaved mapping too, to try it out. Nothing is saved."""
    rows = plan(db, tenant_id, system, mapping=mapping, keep_unmapped=keep_unmapped, documents=True)
    samples: dict[str, dict[str, Any]] = {}
    for kind, obj in scope(db, tenant_id, system):
        if kind not in samples and obj.lifecycle != "retired":
            samples[kind] = canonical(db, tenant_id, system, kind, obj)
            samples[kind]["externalIds"] = {}
    return {"system": system.code, "rows": [{k: v for k, v in r.items() if k != "digest"} for r in rows[:limit]], "total": len(rows),
            "counts": {a: sum(1 for r in rows if r["action"] == a) for a in ("create", "update", "retire", "none", "blocked")},
            "fields": {k: field_paths(v) for k, v in samples.items()}, "samples": samples}


# ---------------------------------------------------------------- push


def _number(db: Session, tenant_id: int) -> str:
    n = (db.query(func.count(CatalogSyncRun.id)).filter(CatalogSyncRun.tenant_id == tenant_id).scalar() or 0) + 1
    return f"SYN-{n:04d}"


def _service(name: str):
    from app.capabilities import service

    return service(name)


def _generated_id(system: CatalogSystem, kind: str, code: str) -> str:
    prefix = STUB[system.kind][2]
    return f"{prefix}-{hashlib.sha1(f'{system.code}:{kind}:{code}'.encode()).hexdigest()[:8].upper()}"


def _deliver_simulated(db: Session, tenant_id: int, system: CatalogSystem, todo: list[dict[str, Any]], number: str) -> dict[int, dict[str, Any]]:
    stub, path, _ = STUB[system.kind]
    request = {"syncId": number, "source": "BRT360 Product Master", "system": system.code,
               "items": [{"action": r["action"], "entityType": r["kind"], "externalId": r["external_id"] or None, "code": r["code"],
                          "document": r["document"]} for r in todo]}

    def respond(req: dict[str, Any]) -> dict[str, Any]:
        return {"id": number, "@type": "CatalogSyncResult", "status": "completed",
                "results": [{"code": i["code"], "externalId": i["externalId"] or _generated_id(system, i["entityType"], i["code"]),
                             "status": {"create": "created", "update": "updated", "retire": "retired"}[i["action"]]} for i in req["items"]]}

    try:
        reply = _service("stub.exchange")(stub, "POST", path, request, respond, db=db, tenant_id=tenant_id, source=f"catalog-sync:{system.code}")
    except ValueError as exc:  # the simulated system is set to fail
        _service("stub.keep_failure")(db, exc)
        return {i: {"ok": False, "error": str(exc)} for i in range(len(todo))}
    by_code = {str(r["code"]).lower(): r for r in reply.get("results", [])}
    out = {}
    for i, r in enumerate(todo):
        answer = by_code.get(str(r["code"]).lower(), {})
        out[i] = {"ok": True, "external_id": answer.get("externalId") or r["external_id"], "status": "retired" if r["action"] == "retire" else "linked"}
    return out


def _deliver_hub(db: Session, tenant_id: int, system: CatalogSystem, todo: list[dict[str, Any]], number: str) -> dict[int, dict[str, Any]]:
    hub = _j(system.hub_json, {})
    op = hub.get("push_operation")
    if not op:
        raise SyncError(f"{system.name} has no push operation - name the Integration Hub operation that sends it a record")
    call = _service("hub.call")
    out = {}
    for i, r in enumerate(todo):
        payload = {"action": r["action"], "entityType": r["kind"], "externalId": r["external_id"] or None, "code": r["code"], "name": r["name"],
                   "syncId": number, "document": r["document"]}
        try:
            answer = call(db, tenant_id, op, payload, source=f"catalog-sync:{system.code}")
        except Exception as exc:  # noqa: BLE001 - the Hub logged it; this record failed, the next ones still go
            out[i] = {"ok": False, "error": str(getattr(exc, "message", "") or exc)[:1000]}
            continue
        status = answer.get("status")
        if status in ("queued", "simulated"):
            out[i] = {"ok": True, "external_id": r["external_id"], "status": "sent",
                      "note": "queued - the id it gets there comes with the next reconciliation" if status == "queued" else answer.get("note", "")}
            continue
        external = _dig(answer.get("reply"), hub.get("reply_id_path") or "id") if answer.get("reply") is not None else None
        external = str(external) if external not in (None, "", [], {}) else r["external_id"]
        out[i] = {"ok": True, "external_id": external, "status": "retired" if r["action"] == "retire" else ("linked" if external else "sent")}
    return out


def _deliver_inventory(db: Session, tenant_id: int, system: CatalogSystem, todo: list[dict[str, Any]], number: str) -> dict[int, dict[str, Any]]:
    keep = _service("inventory.catalog_type")
    out = {}
    for i, r in enumerate(todo):
        if r["kind"] != "resource":
            out[i] = {"ok": False, "error": "BRT 360's Inventory keeps resources only"}
            continue
        try:  # it refuses before it changes anything
            answer = keep(db, tenant_id, r["document"], r["external_id"], r["action"])
        except ValueError as exc:
            out[i] = {"ok": False, "error": str(exc)}
            continue
        out[i] = {"ok": True, "external_id": answer["id"], "external_code": answer["code"], "note": answer.get("note") or answer.get("status", ""),
                  "status": "retired" if answer.get("status") == "retired" else "linked"}
    return out


DELIVER = {"simulated": _deliver_simulated, "hub": _deliver_hub, "builtin_inventory": _deliver_inventory}


def sync(db: Session, tenant_id: int, system: CatalogSystem, *, names: Any = None, only: set[tuple[str, int]] | None = None, force: bool = False,
         trigger: str = "manual", who: str = "", publication_id: int | None = None) -> dict[str, Any]:
    """Send the system what is new, changed or retired - each record's cross-reference updated with how it went."""
    if not system.is_active:
        raise SyncError(f"{system.name} is switched off")
    rows = plan(db, tenant_id, system, only=only, force=force, documents=True)
    wanted = {w.lower() for w in _split(names)}
    if wanted:
        rows = [r for r in rows if r["name"].lower() in wanted or (r["code"] or "").lower() in wanted]
        missing = wanted - {r["name"].lower() for r in rows} - {(r["code"] or "").lower() for r in rows}
        if missing:
            raise SyncError(f"{system.name} doesn't receive {', '.join(sorted(missing))} (not in its scope, or not approved yet)")
    todo_all = [r for r in rows if r["action"] in ("create", "update", "retire")]
    todo = todo_all[:MAX_PER_RUN]
    number = _number(db, tenant_id)
    outcomes = DELIVER[system.delivery](db, tenant_id, system, todo, number) if todo else {}
    xrefs = _xrefs(db, system)
    now = utcnow()
    results = []
    for i, r in enumerate(todo):
        o = outcomes.get(i, {"ok": False, "error": "no answer"})
        x = xrefs.get((r["kind"], r["entity_id"]))
        if x is None:
            x = CatalogXref(tenant_id=tenant_id, system_id=system.id, entity_kind=r["kind"], entity_id=r["entity_id"], linked_by="sync")
            db.add(x)
        x.local_code = r["code"] or ""
        x.last_action = r["action"]
        if o["ok"]:
            x.external_id = str(o.get("external_id") or x.external_id or "")[:200]
            if o.get("external_code"):
                x.external_code = str(o["external_code"])[:200]
            x.status, x.checksum, x.last_error, x.synced_at = o["status"], r["digest"], "", now
            outcome = {"linked": "created" if r["action"] == "create" else "updated", "retired": "retired", "sent": "sent"}[o["status"]]
        else:
            x.status, x.last_error = "failed", str(o.get("error") or "")[:2000]
            outcome = "failed"
        results.append({"kind": r["kind"], "name": r["name"], "code": r["code"], "action": r["action"], "outcome": outcome,
                        "external_id": x.external_id, "error": x.last_error if outcome == "failed" else "", "note": o.get("note", "")})
    results += [{"kind": r["kind"], "name": r["name"], "code": r["code"], "action": "blocked", "outcome": "blocked", "external_id": r["external_id"],
                 "error": "; ".join(r["blockers"]), "note": ""} for r in rows if r["action"] == "blocked"]
    counts = {k: sum(1 for r in results if r["outcome"] == k) for k in ("created", "updated", "retired", "sent", "failed", "blocked")}
    counts["unchanged"] = sum(1 for r in rows if r["action"] == "none")
    done = counts["created"] + counts["updated"] + counts["retired"] + counts["sent"]
    status = ("nothing" if not todo else "failed" if not done else "partial" if counts["failed"] or counts["blocked"] else "completed")
    left = len(todo_all) - len(todo)
    message = (f"{done} sent to {system.name}" + (f", {counts['failed']} failed" if counts["failed"] else "")
               + (f", {counts['blocked']} held back" if counts["blocked"] else "") + (f" - {left} more go with the next run" if left else "")
               if todo else f"Nothing new or changed for {system.name}" + (f" ({counts['blocked']} held back)" if counts["blocked"] else ""))
    run = CatalogSyncRun(tenant_id=tenant_id, system_id=system.id, number=number, kind="push", trigger=trigger, status=status,
                         publication_id=publication_id, counts_json=json.dumps(counts), results_json=json.dumps(results[:1000], default=str),
                         message=message, started_by=who[:200])
    db.add(run)
    db.flush()
    return run_out(run, system, detail=True)


def after_publish(db: Session, tenant_id: int, results: dict[str, Any], publication_id: int, who: str = "") -> list[dict[str, Any]]:
    """A catalog publication goes on to the systems that sync with it: the products published to the layer each
    one is fed from, and the services / resources they decompose into."""
    systems = db.query(CatalogSystem).filter(CatalogSystem.tenant_id == tenant_id, CatalogSystem.is_active.is_(True),
                                             CatalogSystem.trigger == "on_publish").order_by(CatalogSystem.name).all()
    out = []
    for s in systems:
        published = (results.get(GATE[s.kind]) or {}).get("published") or []
        if not published:
            continue
        items = db.query(CatalogItem).filter(CatalogItem.tenant_id == tenant_id, CatalogItem.name.in_(published)).all()
        only = {("product", i.id) for i in items}
        only |= {(_LAYER_KIND[sp.layer], sp.id) for sp in db.query(ServiceSpec).filter(
            ServiceSpec.id.in_(_used_spec_ids(db, tenant_id, [i.id for i in items]) or {-1}))}
        try:
            out.append(sync(db, tenant_id, s, only=only, trigger="on_publish", who=who, publication_id=publication_id))
        except master.ProductMasterError as exc:
            out.append({"system": s.code, "system_name": s.name, "status": "failed", "message": str(exc)})
    return out


# ---------------------------------------------------------------- reconcile and cross-reference


def _far_records(db: Session, tenant_id: int, system: CatalogSystem) -> list[dict[str, Any]]:
    """What the system holds, as [{id, code, name}]."""
    if system.delivery == "builtin_inventory":
        return [r for r in _service("inventory.catalog_types")(db, tenant_id) if r.get("kind") in ("physical", "logical")]
    if system.delivery == "hub":
        hub = _j(system.hub_json, {})
        if not hub.get("pull_operation"):
            raise SyncError(f"{system.name} has no pull operation - name the Integration Hub operation that lists what it holds")
        try:
            answer = _service("hub.call")(db, tenant_id, hub["pull_operation"], {"system": system.code}, source=f"catalog-sync:{system.code}",
                                          force_sync=True)
        except Exception as exc:  # noqa: BLE001 - the Hub logged the failed call
            raise SyncError(f"{system.name} didn't answer: {getattr(exc, 'message', '') or exc}") from exc
        items = _dig(answer.get("reply"), hub.get("pull_items_path") or "")
        if not isinstance(items, list):
            raise SyncError(f"{system.name}'s answer has no list at '{hub.get('pull_items_path') or '(the top)'}' - set the items path")
        return [{"id": str(_dig(i, hub.get("pull_id_path") or "id") or ""), "code": str(_dig(i, hub.get("pull_code_path") or "code") or ""),
                 "name": str(_dig(i, hub.get("pull_name_path") or "name") or "")} for i in items if isinstance(i, dict)]
    # simulated: it holds what it was sent
    rows = db.query(CatalogXref).filter(CatalogXref.system_id == system.id, CatalogXref.external_id != "", CatalogXref.status != "retired").all()
    return [{"id": x.external_id, "code": x.external_code or x.local_code, "name": ""} for x in rows]


def reconcile(db: Session, tenant_id: int, system: CatalogSystem, *, auto_link: bool = True, who: str = "") -> dict[str, Any]:
    """What the system holds against what we have; records that match by code or name are cross-referenced."""
    far = _far_records(db, tenant_id, system)
    local = scope(db, tenant_id, system)
    xrefs = _xrefs(db, system)
    by_external = {x.external_id: x for x in xrefs.values() if x.external_id}
    current = {(r["kind"], r["entity_id"]): r for r in plan(db, tenant_id, system)}
    lookup: dict[str, tuple[str, Any]] = {}
    for kind, obj in local:
        for key in (_norm(obj.code), _norm(obj.name)):
            if key:
                lookup.setdefault(key, (kind, obj))
    names = {(k, o.id): o for k, o in local}
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    now = utcnow()
    for rec in far:
        x = by_external.get(rec["id"]) if rec["id"] else None
        if x is not None:
            key = (x.entity_kind, x.entity_id)
            seen.add(key)
            obj = names.get(key)
            if rec.get("code") and not x.external_code:
                x.external_code = rec["code"][:200]
            planned = current.get(key, {})
            state = "in_sync" if planned.get("action") == "none" else "changed_here" if planned.get("action") in ("update", "create") else "linked"
            rows.append({"state": state, "kind": x.entity_kind, "name": obj.name if obj else "", "code": obj.code if obj else x.local_code,
                         "external_id": rec["id"], "external_code": rec.get("code", ""), "external_name": rec.get("name", "")})
            continue
        match = lookup.get(_norm(rec.get("code"))) or lookup.get(_norm(rec.get("name")))
        if match is not None and (match[0], match[1].id) not in seen:
            kind, obj = match
            key = (kind, obj.id)
            existing = xrefs.get(key)
            if existing is None or not existing.external_id:
                seen.add(key)
                state = "match_found"
                if auto_link and rec["id"]:
                    if existing is None:
                        existing = CatalogXref(tenant_id=tenant_id, system_id=system.id, entity_kind=kind, entity_id=obj.id)
                        db.add(existing)
                        xrefs[key] = existing
                    existing.external_id, existing.external_code, existing.local_code = rec["id"][:200], (rec.get("code") or "")[:200], obj.code or ""
                    existing.status, existing.linked_by, existing.checksum, existing.last_action = "manual", "reconcile", "", "link"
                    existing.last_error, existing.synced_at = "", now
                    by_external[existing.external_id] = existing
                    state = "linked_now"
                rows.append({"state": state, "kind": kind, "name": obj.name, "code": obj.code, "external_id": rec["id"],
                             "external_code": rec.get("code", ""), "external_name": rec.get("name", "")})
                continue
        rows.append({"state": "only_there", "kind": "", "name": "", "code": "", "external_id": rec["id"], "external_code": rec.get("code", ""),
                     "external_name": rec.get("name", "")})
    for kind, obj in local:
        key = (kind, obj.id)
        if key in seen or obj.lifecycle == "retired":
            continue
        x = xrefs.get(key)
        state = "missing_there" if x is not None and x.external_id else "not_there"
        rows.append({"state": state, "kind": kind, "name": obj.name, "code": obj.code, "external_id": x.external_id if x else "",
                     "external_code": x.external_code if x else "", "external_name": ""})
    states = ("in_sync", "changed_here", "linked", "linked_now", "match_found", "only_there", "missing_there", "not_there")
    counts = {s: sum(1 for r in rows if r["state"] == s) for s in states}
    issues = counts["only_there"] + counts["missing_there"] + counts["match_found"]
    message = (f"{len(far)} record(s) in {system.name}: {counts['in_sync']} in step, {counts['changed_here']} changed here"
               + (f", {counts['linked_now']} cross-referenced now" if counts["linked_now"] else "")
               + (f", {counts['match_found']} match by code / name" if counts["match_found"] else "")
               + (f", {counts['only_there']} only there" if counts["only_there"] else "")
               + (f", {counts['missing_there']} missing there" if counts["missing_there"] else "")
               + (f", {counts['not_there']} never sent" if counts["not_there"] else ""))
    run = CatalogSyncRun(tenant_id=tenant_id, system_id=system.id, number=_number(db, tenant_id), kind="reconcile", trigger="manual",
                         status="partial" if issues else "completed", counts_json=json.dumps(counts),
                         results_json=json.dumps(rows[:2000], default=str), message=message, started_by=who[:200])
    db.add(run)
    db.flush()
    return run_out(run, system, detail=True)


def _entity(db: Session, tenant_id: int, kind: str, name: Any) -> CatalogItem | ServiceSpec:
    kind = {"products": "product", "services": "service", "resources": "resource", "cfs": "service", "rfs": "service"}.get(str(kind or "").lower(), str(kind or "").lower())
    if kind == "product" or not kind:
        try:
            return master.item_of(db, tenant_id, name)
        except master.ProductMasterError:
            if kind == "product":
                raise
    layers = {"service": ("cfs", "rfs"), "resource": ("resource",)}.get(kind, ("cfs", "rfs", "resource"))
    for layer in layers:
        spec = master.spec_of(db, tenant_id, str(name or ""), layer)
        if spec is not None:
            return spec
    raise SyncError(f"No product, service or resource '{name}'")


def link(db: Session, tenant_id: int, system: CatalogSystem, kind: str, name: Any, external_id: Any, external_code: Any = "",
         external_version: Any = "") -> dict[str, Any]:
    """Cross-reference a record by hand: ours is that one over there. The next sync updates it (never creates a second one)."""
    obj = _entity(db, tenant_id, kind, name)
    entity_kind = "product" if isinstance(obj, CatalogItem) else _LAYER_KIND[obj.layer]
    if entity_kind not in _split(system.entities):
        raise SyncError(f"{system.name} doesn't receive {ENTITY_LABELS[entity_kind].lower()}")
    external = str(external_id or "").strip()
    if not external:
        raise SyncError("Give the record's id in that system")
    clash = db.query(CatalogXref).filter(CatalogXref.system_id == system.id, CatalogXref.external_id == external,
                                         ~((CatalogXref.entity_kind == entity_kind) & (CatalogXref.entity_id == obj.id))).first()
    if clash is not None:
        other = _name_of(db, clash)
        raise SyncError(f"{external} in {system.name} is already {other}'s - unlink that first")
    x = db.query(CatalogXref).filter(CatalogXref.system_id == system.id, CatalogXref.entity_kind == entity_kind, CatalogXref.entity_id == obj.id).first()
    if x is None:
        x = CatalogXref(tenant_id=tenant_id, system_id=system.id, entity_kind=entity_kind, entity_id=obj.id)
        db.add(x)
    x.external_id, x.external_code, x.external_version = external[:200], str(external_code or "")[:200], str(external_version or "")[:60]
    x.local_code, x.status, x.linked_by, x.checksum, x.last_action, x.last_error, x.synced_at = obj.code or "", "manual", "manual", "", "link", "", utcnow()
    db.flush()
    return xref_out(db, x, system)


def unlink(db: Session, tenant_id: int, system: CatalogSystem, kind: str, name: Any) -> dict[str, Any]:
    obj = _entity(db, tenant_id, kind, name)
    entity_kind = "product" if isinstance(obj, CatalogItem) else _LAYER_KIND[obj.layer]
    x = db.query(CatalogXref).filter(CatalogXref.system_id == system.id, CatalogXref.entity_kind == entity_kind, CatalogXref.entity_id == obj.id).first()
    if x is None:
        raise SyncError(f"{obj.name} has no cross-reference in {system.name}")
    out = xref_out(db, x, system)
    db.delete(x)
    db.flush()
    return {**out, "unlinked": True}


def _name_of(db: Session, x: CatalogXref) -> str:
    obj = db.get(CatalogItem, x.entity_id) if x.entity_kind == "product" else db.get(ServiceSpec, x.entity_id)
    return obj.name if obj is not None else f"{x.entity_kind} {x.entity_id}"


def xref_out(db: Session, x: CatalogXref, system: CatalogSystem | None = None, names: dict[tuple[str, int], tuple[str, str]] | None = None) -> dict[str, Any]:
    system = system or db.get(CatalogSystem, x.system_id)
    if names is not None and (x.entity_kind, x.entity_id) in names:
        name, code = names[(x.entity_kind, x.entity_id)]
    else:
        obj = db.get(CatalogItem, x.entity_id) if x.entity_kind == "product" else db.get(ServiceSpec, x.entity_id)
        name, code = (obj.name, obj.code) if obj is not None else ("(deleted)", x.local_code)
    return {"id": x.id, "brt_id": x.brt_id, "system": system.code, "system_name": system.name, "system_kind": system.kind, "kind": x.entity_kind,
            "entity_id": x.entity_id, "name": name, "code": code, "external_id": x.external_id, "external_code": x.external_code,
            "external_version": x.external_version, "status": x.status, "last_action": x.last_action, "last_error": x.last_error,
            "linked_by": x.linked_by, "synced_at": x.synced_at, "code_changed": bool(x.local_code and code and x.local_code != code)}


def xrefs(db: Session, tenant_id: int, *, system: Any = None, kind: str | None = None, status: str | None = None, q: str = "",
          entity: tuple[str, int] | None = None, limit: int = 500) -> list[dict[str, Any]]:
    query = db.query(CatalogXref).filter(CatalogXref.tenant_id == tenant_id)
    if system:
        query = query.filter(CatalogXref.system_id == system_of(db, tenant_id, system).id)
    if kind:
        query = query.filter(CatalogXref.entity_kind == kind)
    if status:
        query = query.filter(CatalogXref.status == status)
    if entity:
        query = query.filter(CatalogXref.entity_kind == entity[0], CatalogXref.entity_id == entity[1])
    rows = query.order_by(CatalogXref.updated_at.desc()).limit(max(1, min(limit, 2000))).all()
    systems = {s.id: s for s in db.query(CatalogSystem).filter(CatalogSystem.tenant_id == tenant_id)}
    names = {("product", i.id): (i.name, i.code) for i in db.query(CatalogItem).filter(CatalogItem.tenant_id == tenant_id)}
    names.update({(_LAYER_KIND[s.layer], s.id): (s.name, s.code) for s in master.specs(db, tenant_id)})
    out = [xref_out(db, x, systems[x.system_id], names) for x in rows if x.system_id in systems]
    term = str(q or "").strip().lower()
    if term:
        out = [r for r in out if term in f"{r['name']} {r['code']} {r['external_id']} {r['external_code']} {r['system']}".lower()]
    return out


def item_xrefs(db: Session, tenant_id: int, item: CatalogItem) -> list[dict[str, Any]]:
    """A product's cross-references - for its drawer."""
    return xrefs(db, tenant_id, entity=("product", item.id))


def run_out(r: CatalogSyncRun, system: CatalogSystem | None = None, detail: bool = False) -> dict[str, Any]:
    out = {"id": r.id, "brt_id": r.brt_id, "number": r.number, "kind": r.kind, "trigger": r.trigger, "status": r.status,
           "counts": _j(r.counts_json, {}), "message": r.message, "started_by": r.started_by, "created_at": r.created_at,
           "publication_id": r.publication_id, "system_id": r.system_id}
    if system is not None:
        out.update(system=system.code, system_name=system.name)
    if detail:
        out["results"] = _j(r.results_json, [])
    return out


def runs(db: Session, tenant_id: int, system: Any = None, limit: int = 50) -> list[dict[str, Any]]:
    q = db.query(CatalogSyncRun).filter(CatalogSyncRun.tenant_id == tenant_id)
    if system:
        q = q.filter(CatalogSyncRun.system_id == system_of(db, tenant_id, system).id)
    systems = {s.id: s for s in db.query(CatalogSystem).filter(CatalogSystem.tenant_id == tenant_id)}
    return [run_out(r, systems.get(r.system_id)) for r in q.order_by(CatalogSyncRun.id.desc()).limit(limit)]


def run_detail(db: Session, tenant_id: int, ref: Any) -> dict[str, Any]:
    text = str(ref or "").strip()
    q = db.query(CatalogSyncRun).filter(CatalogSyncRun.tenant_id == tenant_id)
    r = q.filter(CatalogSyncRun.id == int(text)).first() if text.isdigit() else q.filter(func.lower(CatalogSyncRun.number) == text.lower()).first()
    if r is None:
        raise SyncError(f"No sync run {text}")
    return run_out(r, db.get(CatalogSystem, r.system_id), detail=True)
