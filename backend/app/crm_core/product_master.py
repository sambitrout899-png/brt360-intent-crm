"""The Product Master (models/product_master.py) - the governed, SID-based record of every product, the
service / resource catalog that realises it, and its publication to the layers that use it.

  master data     CatalogItem: code, SID type, classification, descriptions, channels, owner, billing
                  data and provisioning data. Every product in the sales catalog has one (ensure_items
                  makes them on first sight), and a product can start here - with a list price the
                  sales catalog gets its draft offering.
  decomposition   product -> Customer Facing Service -> Resource Facing Service -> Resource (SidLink),
                  from the tenant's service catalog (ServiceSpec); starter_library() loads a TM Forum
                  style reference set for fibre, 5G FWA, mobile, voice, TV and business VPN.
  lifecycle       concept -> design -> review -> approved -> launched -> retired (transition), each
                  move kept with who and why; a launched product can be revised and republished.
  readiness       checks() per layer: what CRM, Billing and Provisioning each need before the product
                  may reach them - blockers stop that layer only; quality() scores the whole record.
  publication     publish(): one numbered catalog release; each layer gets its own document - TMF620
                  product offerings to CRM (the sales catalog goes live), PDC-style charge offers to
                  Billing, a TMF633 service catalog to Provisioning (both through the Integration Hub,
                  logged like every outside call). sync_state() shows what changed since.
  AI enrichment   propose(): the tenant's model reads the product and proposes descriptions,
                  classification, tags, billing and provisioning data and the CFS / RFS / resource
                  decomposition, each with its reason, plus a review of what looks wrong. Without a
                  model, the standard rules propose what they can (and say so). apply() writes only
                  what was accepted and records where every value came from (provenance).

Every change runs as an intent (INT-166..172, orchestration/actions_product_master.py).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.crm_core import product_config_service as pc
from app.crm_core import product_model_service as pm
from app.models.catalog import BundleEligibilityRule, OfferingStatus, ProductOffering, ProductSpecification
from app.models.product_master import LAYERS, LIFECYCLE, SID_TYPES, TARGETS, CatalogItem, CatalogPublication, CatalogSync, ServiceSpec, SidLink
from app.timeutils import utcnow

SID_LABELS = {"product_offering": "Product Offering", "bundled_offering": "Bundled Product Offering",
              "product_specification": "Product Specification"}
LAYER_LABELS = {"cfs": "Customer Facing Service", "rfs": "Resource Facing Service", "resource": "Resource"}
TARGET_LABELS = {"crm": "CRM - sales catalog", "billing": "Billing - charge offers", "provisioning": "Provisioning - service catalog"}
LIFECYCLE_LABELS = {"concept": "Concept", "design": "Design", "review": "In review", "approved": "Approved", "launched": "Launched",
                    "retired": "Retired"}
# action -> (from states, to state, label)
ACTIONS: dict[str, tuple[tuple[str, ...], str, str]] = {
    "design": (("concept",), "design", "Start design"),
    "submit": (("concept", "design"), "review", "Submit for review"),
    "approve": (("review",), "approved", "Approve for launch"),
    "reject": (("review",), "design", "Send back to design"),
    "launch": (("approved",), "launched", "Launch"),
    "revise": (("approved", "launched"), "design", "Revise"),
    "retire": (("approved", "launched", "design", "concept"), "retired", "Retire"),
}
BILLING_FIELDS = ("charge_code", "gl_code", "tax_category", "revenue_type", "billing_frequency", "proration", "charge_type", "currency")
PROVISIONING_FIELDS = ("fulfilment_pattern", "service_type", "activation_system", "lead_time_days")
TEXT_FIELDS = ("code", "sid_type", "product_line", "family", "category", "short_description", "long_description", "marketing_copy",
               "tags", "channels", "brand", "owner_name")
FIELD_LABELS = {
    "code": "Product code", "sid_type": "SID type", "product_line": "Product line", "family": "Family", "category": "Category",
    "short_description": "Short description", "long_description": "Description", "marketing_copy": "Marketing copy", "tags": "Tags",
    "channels": "Sales channels", "brand": "Brand", "owner_name": "Product manager", "charge_code": "Charge code", "gl_code": "GL account",
    "tax_category": "Tax category", "revenue_type": "Revenue type", "billing_frequency": "Billing frequency", "proration": "Proration",
    "charge_type": "Charge type", "currency": "Currency", "fulfilment_pattern": "Fulfilment pattern", "service_type": "Service type",
    "activation_system": "Activation system", "lead_time_days": "Lead time (days)", "launch_date": "Launch date", "end_of_sale": "End of sale",
}
CHANNELS = ("retail_store", "online", "app", "call_center", "b2b_direct", "partner", "wholesale")
REVENUE_TYPES = ("recurring_service", "usage", "one_time", "equipment", "installation", "value_added")
FREQUENCIES = ("monthly", "quarterly", "annual", "one_time", "per_use", "prepaid_validity")


class ProductMasterError(ValueError):
    pass


def _j(raw: str | None, default: Any) -> Any:
    try:
        value = json.loads(raw or "")
    except (TypeError, ValueError):
        return default
    return value if isinstance(value, type(default)) else default


def _split(raw: Any) -> list[str]:
    if isinstance(raw, (list, tuple)):
        items = [str(x) for x in raw]
    else:
        items = str(raw or "").split(",")
    out: list[str] = []
    for x in (i.strip() for i in items):
        if x and x.lower() not in {o.lower() for o in out}:
            out.append(x)
    return out


def _slug(text: str, n: int = 4) -> str:
    words = re.findall(r"[A-Za-z]+|\d+", text or "")
    return "-".join(w.upper()[:6] for w in words[:n]) or "ITEM"


def _now() -> str:
    return utcnow().isoformat(timespec="seconds")


# ---------------------------------------------------------------- the master records


def _kind_of_line(line: str, name: str = "") -> str:
    text = f"{line} {name}".lower()
    if re.search(r"mobile|prepaid|postpaid|sim\b|5g\s*plan|data\s+pack|roaming", text):
        return "mobile"
    if re.search(r"router|cpe|ont\b|device|handset|set-?top|equipment|modem", text):
        return "equipment"
    return "fixed"


def code_for(db: Session, tenant_id: int, name: str, sid_type: str) -> str:
    prefix = {"product_offering": "PO", "bundled_offering": "BPO", "product_specification": "PS"}.get(sid_type, "PO")
    base = f"{prefix}-{_slug(name)}"[:56]
    code, n = base, 2
    while db.query(CatalogItem.id).filter(CatalogItem.tenant_id == tenant_id, func.lower(CatalogItem.code) == code.lower()).first():
        code, n = f"{base}-{n}", n + 1
    return code


def ensure_items(db: Session, tenant_id: int) -> int:
    """Every product of the sales catalog (offerings and atomic specifications) has its master record."""
    have = {n.lower() for (n,) in db.query(CatalogItem.name).filter(CatalogItem.tenant_id == tenant_id)}
    offerings = db.query(ProductOffering).filter(ProductOffering.tenant_id == tenant_id).order_by(ProductOffering.name, ProductOffering.version.desc()).all()
    specs = {s.name.lower(): s for s in db.query(ProductSpecification).filter(ProductSpecification.tenant_id == tenant_id)}
    made = 0
    latest: dict[str, ProductOffering] = {}
    for o in offerings:
        latest.setdefault(o.name.lower(), o)
    for key, o in latest.items():
        if key in have:
            continue
        parts = _split(o.composition)
        first = specs.get(parts[0].lower()) if parts else None
        sid_type = "bundled_offering" if len(parts) > 1 else "product_offering"
        state = {"active": "launched", "superseded": "launched", "retired": "retired"}.get(o.status.value, "design")
        db.add(CatalogItem(tenant_id=tenant_id, name=o.name, code=code_for(db, tenant_id, o.name, sid_type), sid_type=sid_type,
                           product_line=first.product_line if first else "", lifecycle=state,
                           channels="b2b_direct" if str(o.segment).upper().startswith("B2B") else "retail_store,online",
                           provenance_json=json.dumps({"lifecycle": {"by": "catalog", "at": _now(), "reason": f"sales catalog status {o.status.value}"}}),
                           lifecycle_history_json=json.dumps([{"at": _now(), "from": None, "to": state, "action": "registered",
                                                               "by": "Product Master", "note": "taken over from the sales catalog"}])))
        db.flush()
        have.add(key)
        made += 1
    for key, s in specs.items():
        if key in have:
            continue
        db.add(CatalogItem(tenant_id=tenant_id, name=s.name, code=code_for(db, tenant_id, s.name, "product_specification"),
                           sid_type="product_specification", product_line=s.product_line, lifecycle="launched",
                           lifecycle_history_json=json.dumps([{"at": _now(), "from": None, "to": "launched", "action": "registered",
                                                               "by": "Product Master", "note": "atomic product of the sales catalog"}])))
        db.flush()
        have.add(key)
        made += 1
    return made


def item_of(db: Session, tenant_id: int, name: str | None) -> CatalogItem:
    text = str(name or "").strip()
    if not text:
        raise ProductMasterError("Say which product")
    row = (db.query(CatalogItem).filter(CatalogItem.tenant_id == tenant_id, func.lower(CatalogItem.name) == text.lower()).first()
           or db.query(CatalogItem).filter(CatalogItem.tenant_id == tenant_id, func.lower(CatalogItem.code) == text.lower()).first())
    if row is None:
        ensure_items(db, tenant_id)
        row = db.query(CatalogItem).filter(CatalogItem.tenant_id == tenant_id, func.lower(CatalogItem.name) == text.lower()).first()
    if row is None:
        raise ProductMasterError(f"No product '{text}' in the Product Master")
    return row


def offering_for(db: Session, tenant_id: int, item: CatalogItem) -> ProductOffering | None:
    if item.sid_type == "product_specification":
        return None
    return pm.offering_of(db, tenant_id, item.name)


def billing_of(item: CatalogItem) -> dict[str, Any]:
    return _j(item.billing_json, {})


def provisioning_of(item: CatalogItem) -> dict[str, Any]:
    return _j(item.provisioning_json, {})


def _date(value: Any) -> dt.date | None:
    if value in (None, ""):
        return None
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError as exc:
        raise ProductMasterError(f"'{value}' is not a date (YYYY-MM-DD)") from exc


def upsert_item(db: Session, tenant_id: int, name: str, values: dict[str, Any], by: str = "user", who: str = "",
                reason: str = "", model: str = "") -> tuple[CatalogItem, list[str], bool]:
    """Create a product master record or change it. Returns (item, changed field labels, created?)."""
    name = str(name or "").strip()
    if not name:
        raise ProductMasterError("A product needs a name")
    if len(name) > 200:
        raise ProductMasterError("A product name is at most 200 characters")
    try:
        item, created = item_of(db, tenant_id, name), False
    except ProductMasterError:
        sid_type = str(values.get("sid_type") or "product_offering")
        if sid_type not in SID_TYPES:
            raise ProductMasterError(f"SID type must be one of {', '.join(SID_TYPES)}")
        item = CatalogItem(tenant_id=tenant_id, name=name, sid_type=sid_type, lifecycle="concept",
                           code=code_for(db, tenant_id, name, sid_type),
                           lifecycle_history_json=json.dumps([{"at": _now(), "from": None, "to": "concept", "action": "created",
                                                               "by": who or "Product Master", "note": reason}]))
        db.add(item)
        db.flush()
        created = True
    if item.lifecycle == "retired" and not created and by == "user":
        raise ProductMasterError(f"{item.name} is retired - its record is kept as it was")
    provenance = _j(item.provenance_json, {})
    billing, provisioning = billing_of(item), provisioning_of(item)
    changed: list[str] = []

    def mark(field: str) -> None:
        changed.append(FIELD_LABELS.get(field, field))
        provenance[field] = {"by": by, "at": _now(), **({"who": who} if who else {}), **({"reason": reason[:300]} if reason else {}),
                             **({"model": model} if model else {})}

    for field in TEXT_FIELDS:
        if field not in values or values[field] is None:
            continue
        raw = values[field]
        value = ",".join(_split(raw)) if field in ("tags", "channels") else str(raw).strip()
        if field == "sid_type" and value not in SID_TYPES:
            raise ProductMasterError(f"SID type must be one of {', '.join(SID_TYPES)}")
        if field == "code":
            value = value.upper()[:60]
            if not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]*", value or "-"):
                raise ProductMasterError("A product code uses letters, digits, dot, dash or underscore")
            clash = db.query(CatalogItem).filter(CatalogItem.tenant_id == tenant_id, func.lower(CatalogItem.code) == value.lower(),
                                                 CatalogItem.id != item.id).first()
            if clash is not None:
                raise ProductMasterError(f"Code {value} is already {clash.name}'s")
        if field == "short_description" and len(value) > 300:
            value = value[:300]
        if str(getattr(item, field) or "") != value:
            setattr(item, field, value)
            mark(field)
    for group, fields, store in (("billing", BILLING_FIELDS, billing), ("provisioning", PROVISIONING_FIELDS, provisioning)):
        for field in fields:
            if field not in values or values[field] is None:
                continue
            value: Any = str(values[field]).strip()
            if field == "lead_time_days" and value != "":
                try:
                    value = max(0, int(float(value)))
                except ValueError as exc:
                    raise ProductMasterError("Lead time is a number of days") from exc
            if store.get(field) != value:
                store[field] = value
                mark(field)
    for field in ("launch_date", "end_of_sale"):
        if field in values and values[field] is not None:
            value = _date(values[field])
            if getattr(item, field) != value:
                setattr(item, field, value)
                mark(field)
    if item.launch_date and item.end_of_sale and item.end_of_sale < item.launch_date:
        raise ProductMasterError("End of sale can't be before the launch date")
    item.billing_json = json.dumps(billing)
    item.provisioning_json = json.dumps(provisioning)
    item.provenance_json = json.dumps(provenance)
    # a new sellable product: the sales catalog gets its draft offering (priced, not on sale until published to CRM)
    price = values.get("list_price")
    if price not in (None, "") and item.sid_type != "product_specification" and offering_for(db, tenant_id, item) is None:
        from app.integration import tmf620_adapter

        try:
            amount = float(price)
        except (TypeError, ValueError) as exc:
            raise ProductMasterError("List price is an amount") from exc
        if amount <= 0:
            raise ProductMasterError("List price must be more than 0")
        if not db.query(ProductSpecification.id).filter(ProductSpecification.tenant_id == tenant_id, ProductSpecification.name == item.name).first():
            db.add(ProductSpecification(tenant_id=tenant_id, name=item.name, product_line=item.product_line or "connectivity"))
        offering = tmf620_adapter.create_offering_version(
            db, tenant_id=tenant_id, name=item.name, segment=str(values.get("segment") or "B2C"), composition=item.name,
            list_price=amount, price_floor=round(amount * 0.5, 2), discount_ceiling_pct=20.0)
        segment = offering.segment
        db.add(BundleEligibilityRule(product_offering_id=offering.id, segment=segment, channel="B2B" if segment.upper().startswith("B2B") else "B2C",
                                     region=str(values.get("region") or "ALL")))
        changed.append("Sales catalog offering (draft)")
    db.flush()
    return item, changed, created


# ---------------------------------------------------------------- the service catalog (CFS / RFS / resource)


def specs(db: Session, tenant_id: int, layer: str | None = None) -> list[ServiceSpec]:
    q = db.query(ServiceSpec).filter(ServiceSpec.tenant_id == tenant_id)
    if layer:
        q = q.filter(ServiceSpec.layer == layer)
    return q.order_by(ServiceSpec.layer, ServiceSpec.name).all()


def spec_of(db: Session, tenant_id: int, name: str, layer: str | None = None) -> ServiceSpec | None:
    q = db.query(ServiceSpec).filter(ServiceSpec.tenant_id == tenant_id,
                                     (func.lower(ServiceSpec.name) == str(name).strip().lower()) | (func.lower(ServiceSpec.code) == str(name).strip().lower()))
    if layer:
        q = q.filter(ServiceSpec.layer == layer)
    return q.order_by(ServiceSpec.id).first()


def _characteristics(raw: Any) -> list[dict[str, Any]]:
    """[{name, value_type, values, required}] from a list, or text "Speed: 100 Mbps|300 Mbps; VLAN"."""
    if raw in (None, ""):
        return []
    items: list[dict[str, Any]] = []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = [p for p in re.split(r"[;\n]", raw) if p.strip()]
    for entry in raw if isinstance(raw, list) else []:
        if isinstance(entry, dict) and str(entry.get("name") or "").strip():
            values = _split(entry.get("values") or [])
            items.append({"name": str(entry["name"]).strip()[:100], "value_type": str(entry.get("value_type") or ("enum" if values else "string")),
                          "values": values[:40], "required": bool(entry.get("required"))})
        elif isinstance(entry, str):
            name, _, rest = entry.partition(":")
            values = [v.strip() for v in rest.split("|") if v.strip()]
            if name.strip():
                items.append({"name": name.strip()[:100], "value_type": "enum" if values else "string", "values": values, "required": False})
    return items


def upsert_spec(db: Session, tenant_id: int, layer: str, name: str, *, code: str | None = None, description: str | None = None,
                technology: str | None = None, system: str | None = None, characteristics: Any = None,
                lifecycle: str | None = None) -> tuple[ServiceSpec, bool]:
    layer = str(layer or "").strip().lower()
    layer = {"customer_facing": "cfs", "customer facing": "cfs", "resource_facing": "rfs", "resource facing": "rfs", "resources": "resource"}.get(layer, layer)
    if layer not in LAYERS:
        raise ProductMasterError("Layer must be cfs (customer facing service), rfs (resource facing service) or resource")
    name = str(name or "").strip()
    if not name:
        raise ProductMasterError("A specification needs a name")
    row = spec_of(db, tenant_id, name, layer)
    created = row is None
    if row is None:
        prefix = {"cfs": "CFS", "rfs": "RFS", "resource": "RES"}[layer]
        row = ServiceSpec(tenant_id=tenant_id, layer=layer, name=name[:200], code=f"{prefix}-{_slug(name, 3)}"[:60])
        db.add(row)
    if code:
        row.code = str(code).strip().upper()[:60]
    if description is not None:
        row.description = str(description)
    if technology is not None:
        row.technology = str(technology)[:100]
    if system is not None:
        row.system = str(system)[:100]
    if characteristics not in (None, ""):
        row.characteristics_json = json.dumps(_characteristics(characteristics))
    if lifecycle:
        if lifecycle not in ("draft", "active", "retired"):
            raise ProductMasterError("A specification is draft, active or retired")
        row.lifecycle = lifecycle
    db.flush()
    return row, created


_REALISES = {"cfs": "rfs", "rfs": "resource"}


def link(db: Session, tenant_id: int, source: CatalogItem | ServiceSpec, target: ServiceSpec, *, min_qty: int = 1, max_qty: int = 1,
         role: str = "", condition: str = "") -> tuple[SidLink, bool]:
    """Product -> CFS, CFS -> RFS, RFS -> resource - nothing else (the SID layers)."""
    if isinstance(source, CatalogItem):
        kind, needs = "item", "cfs"
    else:
        kind, needs = "spec", _REALISES.get(source.layer, "")
    if target.layer != needs:
        what = "a product" if kind == "item" else LAYER_LABELS[source.layer].lower()
        raise ProductMasterError(f"{target.name} is a {LAYER_LABELS[target.layer].lower()} - {what} is realised by a "
                                 f"{LAYER_LABELS.get(needs, 'nothing below a resource').lower()}")
    if target.lifecycle == "retired":
        raise ProductMasterError(f"{target.name} is retired")
    if min_qty < 0 or max_qty < max(1, min_qty):
        raise ProductMasterError("Cardinality: at least 0, at most 1 or more, and at most >= at least")
    row = db.query(SidLink).filter(SidLink.tenant_id == tenant_id, SidLink.source_kind == kind, SidLink.source_id == source.id,
                                   SidLink.target_spec_id == target.id).first()
    created = row is None
    if row is None:
        row = SidLink(tenant_id=tenant_id, source_kind=kind, source_id=source.id, target_spec_id=target.id)
        db.add(row)
    row.min_qty, row.max_qty, row.role, row.condition = min_qty, max_qty, str(role or "")[:100], str(condition or "")[:300]
    db.flush()
    return row, created


def unlink(db: Session, tenant_id: int, source: CatalogItem | ServiceSpec, target: ServiceSpec) -> bool:
    kind = "item" if isinstance(source, CatalogItem) else "spec"
    row = db.query(SidLink).filter(SidLink.tenant_id == tenant_id, SidLink.source_kind == kind, SidLink.source_id == source.id,
                                   SidLink.target_spec_id == target.id).first()
    if row is None:
        return False
    db.delete(row)
    db.flush()
    return True


def _links_from(db: Session, tenant_id: int, kind: str, source_id: int) -> list[tuple[SidLink, ServiceSpec]]:
    return (db.query(SidLink, ServiceSpec).join(ServiceSpec, ServiceSpec.id == SidLink.target_spec_id)
            .filter(SidLink.tenant_id == tenant_id, SidLink.source_kind == kind, SidLink.source_id == source_id)
            .order_by(ServiceSpec.name).all())


def spec_out(s: ServiceSpec) -> dict[str, Any]:
    return {"id": s.id, "brt_id": s.brt_id, "layer": s.layer, "layer_label": LAYER_LABELS[s.layer], "name": s.name, "code": s.code,
            "description": s.description, "technology": s.technology, "system": s.system, "lifecycle": s.lifecycle,
            "characteristics": _j(s.characteristics_json, [])}


def tree(db: Session, tenant_id: int, item: CatalogItem) -> list[dict[str, Any]]:
    """The product's decomposition, CFS -> RFS -> resource."""

    def node(link_row: SidLink, s: ServiceSpec, depth: int, seen: frozenset[int]) -> dict[str, Any]:
        children = [] if depth >= 3 or s.id in seen else [node(lr, cs, depth + 1, seen | {s.id}) for lr, cs in _links_from(db, tenant_id, "spec", s.id)]
        return {**spec_out(s), "link_id": link_row.id, "min_qty": link_row.min_qty, "max_qty": link_row.max_qty, "role": link_row.role,
                "condition": link_row.condition, "children": children}

    return [node(lr, s, 1, frozenset()) for lr, s in _links_from(db, tenant_id, "item", item.id)]


def service_catalog(db: Session, tenant_id: int) -> dict[str, Any]:
    rows = specs(db, tenant_id)
    links = db.query(SidLink).filter(SidLink.tenant_id == tenant_id).all()
    by_id = {s.id: s for s in rows}
    items = {i.id: i.name for i in db.query(CatalogItem).filter(CatalogItem.tenant_id == tenant_id)}
    out = []
    for s in rows:
        realises = [by_id[l.target_spec_id].name for l in links if l.source_kind == "spec" and l.source_id == s.id and l.target_spec_id in by_id]
        used_by = ([by_id[l.source_id].name for l in links if l.source_kind == "spec" and l.target_spec_id == s.id and l.source_id in by_id]
                   + [items[l.source_id] for l in links if l.source_kind == "item" and l.target_spec_id == s.id and l.source_id in items])
        out.append({**spec_out(s), "realised_by": realises, "used_by": used_by})
    return {"specs": out, "counts": {layer: sum(1 for s in rows if s.layer == layer) for layer in LAYERS}}


# The reference service / resource catalog (TM Forum SID style) - a starting point the tenant shapes to its network.
STARTER: dict[str, list[tuple[str, str, str, str, list[str]]]] = {
    # name, technology, system, description, realised by
    "cfs": [
        ("Internet Access", "Fibre / FWA / DSL", "", "Always-on internet access at the customer's premises", ["GPON Access", "IP Connectivity"]),
        ("Fixed Wireless Access", "5G / LTE FWA", "", "Home or office internet over the mobile network", ["5G FWA Access", "IP Connectivity"]),
        ("Voice Service", "VoIP / IMS", "", "Fixed telephony with a geographic number", ["IMS Voice"]),
        ("Mobile Connectivity", "4G / 5G", "", "A mobile line - voice, SMS and data on the mobile network",
         ["Mobile Subscription", "Packet Data", "Policy & Charging"]),
        ("IPTV", "Multicast IPTV", "", "Live and on-demand TV over the broadband line", ["Multicast TV"]),
        ("Managed Wi-Fi", "Wi-Fi 6", "", "Whole-home or office Wi-Fi run by the operator", ["Wi-Fi Management"]),
        ("Business VPN", "MPLS L3VPN", "", "Private network between a business's sites", ["MPLS L3VPN", "IP Connectivity"]),
        ("SIP Trunking", "SIP", "", "Voice channels into a business's PBX", ["SIP Trunk"]),
    ],
    "rfs": [
        ("GPON Access", "GPON", "OSS activation", "The fibre access line from the OLT to the ONT", ["OLT Port", "ONT", "VLAN"]),
        ("5G FWA Access", "5G NR", "OSS activation", "A fixed wireless access line on a 5G cell", ["FWA CPE", "SIM Profile"]),
        ("IP Connectivity", "IP / BNG", "BNG / AAA", "IP session, addressing and the bandwidth profile", ["IP Address"]),
        ("IMS Voice", "IMS", "IMS core", "A voice subscription on the IMS core", ["Phone Number"]),
        ("Mobile Subscription", "HSS / UDM", "HSS / UDM", "The subscriber on the home subscriber server", ["SIM Profile", "MSISDN"]),
        ("Packet Data", "EPC / 5GC", "PGW / SMF", "Data sessions on the packet core", ["APN / DNN"]),
        ("Policy & Charging", "PCF / OCS", "PCF / OCS", "Allowances, speed and the balance the line is charged against", []),
        ("Multicast TV", "IPTV", "Middleware", "TV channels to the set-top box", ["Set-top Box"]),
        ("Wi-Fi Management", "TR-069 / USP", "ACS", "The customer's router and access points, managed remotely", ["Router CPE"]),
        ("MPLS L3VPN", "MPLS", "Network orchestrator", "A VRF on the provider edge per site", ["VLAN", "IP Address"]),
        ("SIP Trunk", "SIP / SBC", "SBC", "Trunk group and channels on the session border controller", ["SBC Trunk Group", "Phone Number"]),
    ],
    "resource": [
        ("ONT", "GPON", "Inventory", "Optical network terminal at the customer's premises", []),
        ("OLT Port", "GPON", "Inventory", "A PON port on the optical line terminal", []),
        ("VLAN", "Ethernet", "Inventory", "Service VLAN on the access network", []),
        ("FWA CPE", "5G NR", "Inventory", "Indoor / outdoor 5G router", []),
        ("SIM Profile", "UICC / eSIM", "SM-DP+", "Physical SIM or eSIM profile (ICCID / IMSI)", []),
        ("MSISDN", "E.164", "Number inventory", "The mobile number", []),
        ("IP Address", "IPv4 / IPv6", "IPAM", "Address or prefix from the IP pools", []),
        ("Phone Number", "E.164", "Number inventory", "A geographic or DID number", []),
        ("APN / DNN", "EPC / 5GC", "Packet core", "Access point / data network name", []),
        ("Set-top Box", "IPTV", "Inventory", "The TV receiver", []),
        ("Router CPE", "Wi-Fi 6", "Inventory", "The customer's router", []),
        ("SBC Trunk Group", "SIP", "SBC", "Trunk group with its channel count", []),
    ],
}


def starter_library(db: Session, tenant_id: int) -> dict[str, int]:
    """Loads the reference CFS / RFS / resource catalog and how each layer realises the one above - only what is missing."""
    made = {layer: 0 for layer in LAYERS}
    for layer in ("resource", "rfs", "cfs"):
        for name, technology, system, description, _ in STARTER[layer]:
            if spec_of(db, tenant_id, name, layer) is None:
                upsert_spec(db, tenant_id, layer, name, technology=technology, system=system, description=description)
                made[layer] += 1
    links = 0
    for layer in ("cfs", "rfs"):
        for name, _, _, _, below in STARTER[layer]:
            src = spec_of(db, tenant_id, name, layer)
            for child in below:
                target = spec_of(db, tenant_id, child, _REALISES[layer])
                if src is not None and target is not None and not db.query(SidLink.id).filter(
                        SidLink.tenant_id == tenant_id, SidLink.source_kind == "spec", SidLink.source_id == src.id, SidLink.target_spec_id == target.id).first():
                    link(db, tenant_id, src, target)
                    links += 1
    return {**made, "links": links}


def suggested_services(item: CatalogItem) -> list[str]:
    """The customer facing services a product of this kind is usually realised by (the standard rules)."""
    text = f"{item.product_line} {item.name} {item.family} {item.category}".lower()
    out: list[str] = []
    rules = [(r"\b(mobile|prepaid|postpaid|sim|5g plan|4g plan)\b", "Mobile Connectivity"), (r"\bfwa\b|fixed wireless|airfiber|5g home", "Fixed Wireless Access"),
             (r"fib(re|er)|broadband|internet|connectivity|ftth|dsl|\bdia\b|leased", "Internet Access"), (r"voip|voice|landline|telephon", "Voice Service"),
             (r"iptv|\btv\b|television", "IPTV"), (r"wi-?fi|mesh", "Managed Wi-Fi"), (r"vpn|mpls|sd-?wan", "Business VPN"), (r"\bsip\b|trunk", "SIP Trunking")]
    for pattern, cfs in rules:
        if re.search(pattern, text) and cfs not in out:
            out.append(cfs)
    if "Fixed Wireless Access" in out and "Internet Access" in out:
        out.remove("Internet Access")
    if "Mobile Connectivity" in out and "Internet Access" in out and not re.search(r"fib(re|er)|ftth|home broadband", text):
        out.remove("Internet Access")
    return out


# ---------------------------------------------------------------- readiness, quality, payloads


def _check(key: str, label: str, ok: bool, severity: str = "blocker", fix: str = "") -> dict[str, Any]:
    return {"key": key, "label": label, "ok": bool(ok), "severity": severity, "fix": "" if ok else fix}


def checks(db: Session, tenant_id: int, item: CatalogItem, offering: ProductOffering | None = None, decomposition: list[dict[str, Any]] | None = None) -> dict[str, list[dict[str, Any]]]:
    """What each layer needs before it may receive this product."""
    offering = offering if offering is not None else offering_for(db, tenant_id, item)
    decomposition = decomposition if decomposition is not None else tree(db, tenant_id, item)
    billing, prov = billing_of(item), provisioning_of(item)
    sellable = item.sid_type != "product_specification"
    approved = item.lifecycle in ("approved", "launched")
    gate = _check("approved", "Approved for launch", approved, fix=f"Move it through review to Approved (it is {LIFECYCLE_LABELS[item.lifecycle]})")
    crm = [
        gate,
        _check("code", "Product code", bool(item.code), fix="Give it a code"),
        _check("short_description", "Short description", bool(item.short_description), fix="Write a one-line description sales and customers see"),
        _check("classification", "Product line", bool(item.product_line), "warning", "Classify it (product line)"),
        _check("channels", "Sales channels", bool(item.channels), "warning", "Say where it is sold"),
        _check("long_description", "Full description", len(item.long_description or "") >= 40, "warning", "Describe what the customer gets"),
    ]
    if sellable:
        eligible = offering is not None and db.query(BundleEligibilityRule.id).filter(BundleEligibilityRule.product_offering_id == offering.id).first() is not None
        crm[1:1] = [
            _check("offering", "In the sales catalog with a list price", offering is not None and (offering.price or 0) > 0,
                   fix="Give it a list price - the sales catalog gets its offering"),
            _check("eligibility", "Who may buy it (segment / channel / region)", eligible, "warning", "Set its launch eligibility"),
        ]
    bill = [
        gate,
        *[_check(f, FIELD_LABELS[f], bool(billing.get(f)), fix=f"Set the {FIELD_LABELS[f].lower()}")
          for f in ("charge_code", "gl_code", "tax_category", "revenue_type", "billing_frequency")],
        _check("proration", "Proration", bool(billing.get("proration")), "warning", "Say how a part period is charged"),
    ]
    if sellable:
        bill.insert(1, _check("price", "A price to charge", offering is not None and (offering.price or 0) > 0, fix="Give it a list price"))
    cfs = [n for n in decomposition if n["layer"] == "cfs"]
    no_rfs = [n["name"] for n in cfs if not n["children"]]
    rfs = [c for n in cfs for c in n["children"]]
    no_res = [c["name"] for c in rfs if not c["children"]]
    prov_checks = [
        gate,
        _check("cfs", "Realised by a customer facing service", bool(cfs), fix="Map it to a customer facing service (Service catalog)"),
        _check("rfs", "Every service realised by the network (RFS)", bool(cfs) and not no_rfs,
               fix=("No resource facing service under " + ", ".join(no_rfs)) if no_rfs else "Map it to a customer facing service first"),
        _check("resources", "Resources named for every RFS", bool(rfs) and not no_res, "warning",
               ("No resources under " + ", ".join(no_res)) if no_res else "Name the resources each RFS uses"),
        _check("service_type", FIELD_LABELS["service_type"], bool(prov.get("service_type")), fix="Set the service type"),
        _check("fulfilment_pattern", FIELD_LABELS["fulfilment_pattern"], bool(prov.get("fulfilment_pattern")), "warning",
               "Name its fulfilment pattern - else the standard one for its kind of service is used"),
    ]
    if _kind_of_line(item.product_line, item.name) == "equipment":
        # equipment is shipped, not activated - it needs no service decomposition, and its service type is only a label
        prov_checks = [c for c in prov_checks if c["key"] not in ("cfs", "rfs", "resources")]
        for c in prov_checks:
            if c["key"] == "service_type":
                c["severity"] = "warning"
    return {"crm": crm, "billing": bill, "provisioning": prov_checks}


def readiness(result: dict[str, list[dict[str, Any]]]) -> dict[str, dict[str, Any]]:
    out = {}
    for target, rows in result.items():
        blockers = [r for r in rows if not r["ok"] and r["severity"] == "blocker"]
        warnings = [r for r in rows if not r["ok"] and r["severity"] == "warning"]
        out[target] = {"ready": not blockers, "blockers": [r["label"] for r in blockers], "warnings": [r["label"] for r in warnings],
                       "passed": sum(1 for r in rows if r["ok"]), "total": len(rows)}
    return out


def quality(result: dict[str, list[dict[str, Any]]]) -> int:
    """0-100: how complete and publishable the record is (a blocker weighs twice a warning; the lifecycle gate is not data)."""
    rows = [r for rs in result.values() for r in rs if r["key"] != "approved"]
    total = sum(2 if r["severity"] == "blocker" else 1 for r in rows)
    got = sum(2 if r["severity"] == "blocker" else 1 for r in rows if r["ok"])
    return round(100 * got / total) if total else 100


def _model_attrs(db: Session, tenant_id: int, item: CatalogItem) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if item.sid_type == "product_specification":
        return [], []
    try:
        design = pc.schema(db, tenant_id, item.name, workspace=False)
    except Exception:  # noqa: BLE001 - a product never modelled has no design
        return [], []
    return design.get("attributes") or [], design.get("components") or []


def payload(db: Session, tenant_id: int, item: CatalogItem, target: str, offering: ProductOffering | None = None,
            decomposition: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    offering = offering if offering is not None else offering_for(db, tenant_id, item)
    billing, prov = billing_of(item), provisioning_of(item)
    attrs, components = _model_attrs(db, tenant_id, item)
    currency = billing.get("currency") or "INR"
    price = float(offering.price) if offering is not None else 0.0
    if target == "crm":
        eligibility = [] if offering is None else [{"segment": r.segment, "channel": r.channel, "region": r.region} for r in
                                                   db.query(BundleEligibilityRule).filter(BundleEligibilityRule.product_offering_id == offering.id)]
        return {"@type": "ProductSpecification" if item.sid_type == "product_specification" else
                ("BundledProductOffering" if item.sid_type == "bundled_offering" else "ProductOffering"),
                "id": item.code, "name": item.name, "description": item.short_description, "longDescription": item.long_description,
                "marketingCopy": item.marketing_copy, "lifecycleStatus": LIFECYCLE_LABELS[item.lifecycle], "isBundle": item.sid_type == "bundled_offering",
                "brand": item.brand, "category": [c.strip() for c in item.category.split("/") if c.strip()], "productLine": item.product_line,
                "family": item.family, "keywords": _split(item.tags), "channel": _split(item.channels), "eligibility": eligibility,
                "bundledProductOffering": _split(offering.composition) if offering is not None and item.sid_type == "bundled_offering" else [],
                "productOfferingPrice": [] if offering is None else [{"priceType": "recurring", "recurringChargePeriod": "month",
                                                                      "price": {"value": price, "unit": currency}}]
                + [{"priceType": "recurring" if c.get("charge_type") == "recurring" else "oneTime", "name": c["name"],
                    "price": {"value": float(c.get("price") or 0), "unit": currency}} for c in components if c.get("charge_type")],
                "productSpecCharacteristic": [{"name": a["name"], "valueType": a.get("data_type"), "values": a.get("values") or [],
                                               "configurable": True} for a in attrs if a.get("affects_price") or a.get("kind") == "pricing"],
                "validFor": {"startDateTime": item.launch_date.isoformat() if item.launch_date else None,
                             "endDateTime": item.end_of_sale.isoformat() if item.end_of_sale else None},
                "version": offering.version if offering is not None else None}
    if target == "billing":
        charges = [] if offering is None else [{"name": f"{item.name} - monthly charge", "type": "recurring", "frequency": billing.get("billing_frequency") or "monthly",
                                                "amount": price, "currency": currency}]
        charges += [{"name": c["name"], "type": c.get("charge_type"), "amount": float(c.get("price") or 0), "currency": currency}
                    for c in components if c.get("charge_type")]
        charges += [{"name": f"{a['name']}: {i.get('value')}", "type": i.get("charge") or "recurring", "impact": i.get("type"), "amount": i.get("amount"),
                     "currency": currency} for a in attrs for i in (a.get("price_impacts") or [])]
        return {"@type": "ChargeOffer", "productCode": item.code, "name": item.name, "chargeCode": billing.get("charge_code"),
                "glAccount": billing.get("gl_code"), "taxCategory": billing.get("tax_category"), "revenueType": billing.get("revenue_type"),
                "billingFrequency": billing.get("billing_frequency"), "proration": billing.get("proration") or "none",
                "chargeType": billing.get("charge_type") or ("recurring" if price else "one_time"), "currency": currency, "charges": charges,
                "validFrom": item.launch_date.isoformat() if item.launch_date else None}
    decomposition = decomposition if decomposition is not None else tree(db, tenant_id, item)

    def spec_doc(n: dict[str, Any]) -> dict[str, Any]:
        doc = {"name": n["name"], "code": n["code"], "technology": n["technology"], "system": n["system"],
               "cardinality": f"{n['min_qty']}..{n['max_qty']}", "role": n["role"], "condition": n["condition"],
               "characteristics": n["characteristics"]}
        key = {"cfs": "resourceFacingServices", "rfs": "resources"}.get(n["layer"])
        if key:
            doc[key] = [spec_doc(c) for c in n["children"]]
        return doc

    return {"@type": "ServiceCatalogEntry", "productCode": item.code, "name": item.name, "serviceType": prov.get("service_type"),
            "fulfilmentPattern": prov.get("fulfilment_pattern") or "standard", "activationSystem": prov.get("activation_system"),
            "leadTimeDays": prov.get("lead_time_days"), "customerFacingServices": [spec_doc(n) for n in decomposition],
            "technicalCharacteristics": [{"name": a["name"], "valueType": a.get("data_type"), "values": a.get("values") or [],
                                          "capturedAt": a.get("capture_stage") or "sales"}
                                         for a in attrs if a.get("affects_provisioning") or a.get("kind") == "technical"]}


def checksum(doc: dict[str, Any]) -> str:
    stable = {k: v for k, v in doc.items() if k not in ("lifecycleStatus",)}
    return hashlib.sha256(json.dumps(stable, sort_keys=True, default=str).encode()).hexdigest()


def sync_state(db: Session, tenant_id: int, item: CatalogItem, docs: dict[str, dict[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
    rows = {r.target: r for r in db.query(CatalogSync).filter(CatalogSync.item_id == item.id)}
    out = {}
    for target in TARGETS:
        row = rows.get(target)
        if row is None:
            out[target] = {"state": "never", "version": None, "published_at": None}
            continue
        doc = docs[target] if docs and target in docs else payload(db, tenant_id, item, target)
        out[target] = {"state": "in_sync" if checksum(doc) == row.checksum else "changed", "version": row.version, "published_at": row.published_at}
    return out


# ---------------------------------------------------------------- views


def item_out(db: Session, tenant_id: int, item: CatalogItem, detail: bool = False) -> dict[str, Any]:
    offering = offering_for(db, tenant_id, item)
    decomposition = tree(db, tenant_id, item)
    result = checks(db, tenant_id, item, offering, decomposition)
    docs = {t: payload(db, tenant_id, item, t, offering, decomposition) for t in TARGETS}
    out: dict[str, Any] = {
        "id": item.id, "brt_id": item.brt_id, "name": item.name, "code": item.code, "sid_type": item.sid_type, "sid_label": SID_LABELS[item.sid_type],
        "product_line": item.product_line, "family": item.family, "category": item.category, "lifecycle": item.lifecycle,
        "lifecycle_label": LIFECYCLE_LABELS[item.lifecycle], "short_description": item.short_description, "long_description": item.long_description,
        "marketing_copy": item.marketing_copy, "tags": _split(item.tags), "channels": _split(item.channels), "brand": item.brand,
        "owner_name": item.owner_name, "billing": billing_of(item), "provisioning": provisioning_of(item),
        "launch_date": item.launch_date.isoformat() if item.launch_date else None, "end_of_sale": item.end_of_sale.isoformat() if item.end_of_sale else None,
        "offering": None if offering is None else {"id": offering.id, "status": offering.status.value, "version": offering.version, "price": offering.price,
                                                   "segment": offering.segment, "composition": _split(offering.composition)},
        "readiness": readiness(result), "quality": quality(result), "sync": sync_state(db, tenant_id, item, docs),
        "services": [n["name"] for n in decomposition], "updated_at": item.updated_at,
        "actions": [{"action": a, "label": label} for a, (froms, _, label) in ACTIONS.items() if item.lifecycle in froms],
    }
    if detail:
        provenance = _j(item.provenance_json, {})
        out.update({
            "checks": result, "tree": decomposition, "payloads": docs, "history": _j(item.lifecycle_history_json, []),
            "provenance": provenance, "ai_fields": sorted(k for k, v in provenance.items() if isinstance(v, dict) and v.get("by") == "ai"),
            "suggested_services": suggested_services(item),
            "xrefs": _item_xrefs(db, tenant_id, item),
            "publications": [publication_out(p) for p in db.query(CatalogPublication).filter(CatalogPublication.tenant_id == tenant_id)
                             .order_by(CatalogPublication.version.desc()).limit(200) if item.name in _j(p.items_json, [])][:20],
        })
    return out


def _item_xrefs(db: Session, tenant_id: int, item: CatalogItem) -> list[dict[str, Any]]:
    from app.crm_core import catalog_sync

    return catalog_sync.item_xrefs(db, tenant_id, item)


def items(db: Session, tenant_id: int) -> list[dict[str, Any]]:
    ensure_items(db, tenant_id)
    rows = db.query(CatalogItem).filter(CatalogItem.tenant_id == tenant_id).order_by(func.lower(CatalogItem.name)).all()
    return [item_out(db, tenant_id, r) for r in rows]


def overview(db: Session, tenant_id: int) -> dict[str, Any]:
    rows = items(db, tenant_id)
    live = [r for r in rows if r["lifecycle"] != "retired"]
    pubs = db.query(CatalogPublication).filter(CatalogPublication.tenant_id == tenant_id).order_by(CatalogPublication.version.desc()).limit(5).all()
    counts = service_catalog(db, tenant_id)["counts"]
    return {
        "kpis": {
            "products": len(live), "launched": sum(1 for r in rows if r["lifecycle"] == "launched"),
            "in_review": sum(1 for r in rows if r["lifecycle"] == "review"),
            "in_design": sum(1 for r in rows if r["lifecycle"] in ("concept", "design")),
            "quality": round(sum(r["quality"] for r in live) / len(live)) if live else 0,
            "out_of_sync": sum(1 for r in live if any(s["state"] == "changed" for s in r["sync"].values())),
            "ready": {t: sum(1 for r in live if r["readiness"][t]["ready"]) for t in TARGETS},
            "services": counts, "catalog_version": pubs[0].version if pubs else 0,
        },
        "lifecycle": [{"key": k, "label": LIFECYCLE_LABELS[k], "count": sum(1 for r in rows if r["lifecycle"] == k)} for k in LIFECYCLE],
        "items": rows, "publications": [publication_out(p) for p in pubs],
        "targets": [{"key": t, "label": TARGET_LABELS[t]} for t in TARGETS],
        "options": {"sid_types": [{"key": k, "label": v} for k, v in SID_LABELS.items()], "channels": list(CHANNELS),
                    "revenue_types": list(REVENUE_TYPES), "frequencies": list(FREQUENCIES), "layers": [{"key": k, "label": v} for k, v in LAYER_LABELS.items()]},
    }


# ---------------------------------------------------------------- lifecycle


def transition(db: Session, tenant_id: int, item: CatalogItem, action: str, *, note: str = "", who: str = "",
               replacement: str | None = None) -> dict[str, Any]:
    action = str(action or "").strip().lower()
    if action not in ACTIONS:
        raise ProductMasterError(f"Lifecycle action must be one of {', '.join(ACTIONS)}")
    froms, to, label = ACTIONS[action]
    if item.lifecycle not in froms:
        allowed = [ACTIONS[a][2] for a, (f, _, _) in ACTIONS.items() if item.lifecycle in f]
        raise ProductMasterError(f"{item.name} is {LIFECYCLE_LABELS[item.lifecycle]} - it can't '{label}' now"
                                 + (f" (it can: {', '.join(allowed)})" if allowed else ""))
    result = checks(db, tenant_id, item)
    if action == "submit":
        missing = [r["label"] for r in result["crm"] if not r["ok"] and r["severity"] == "blocker" and r["key"] not in ("approved", "eligibility")]
        if missing:
            raise ProductMasterError(f"Before review, {item.name} needs: {', '.join(missing)}")
    if action == "reject" and not str(note or "").strip():
        raise ProductMasterError("Say why it goes back to design - the product manager sees it")
    if action == "launch":
        missing = [r["label"] for r in result["crm"] if not r["ok"] and r["severity"] == "blocker" and r["key"] != "approved"]
        if missing:
            raise ProductMasterError(f"{item.name} can't launch yet: {', '.join(missing)}")
    offering = offering_for(db, tenant_id, item)
    retired_offering = None
    if action == "retire" and offering is not None and offering.status == OfferingStatus.active:
        from app.integration import tmf620_adapter

        if not replacement:
            raise ProductMasterError(f"{item.name} is on sale - name the product its customers move to (replacement)")
        other = tmf620_adapter.get_active_offering_by_name(db, tenant_id, replacement)
        if other is None or other.name.lower() == item.name.lower():
            raise ProductMasterError(f"'{replacement}' is not another product on sale")
        tmf620_adapter.retire_offering(db, offering.id, replacement_offering_id=other.id, end_date=utcnow())
        retired_offering = offering.id
        item.end_of_sale = item.end_of_sale or utcnow().date()
    if action == "launch":
        from app.integration import tmf620_adapter

        if offering is not None and offering.status == OfferingStatus.draft:
            tmf620_adapter.publish_offering(db, offering.id)
        item.launch_date = item.launch_date or utcnow().date()
    before = item.lifecycle
    item.lifecycle = to
    history = _j(item.lifecycle_history_json, [])
    history.append({"at": _now(), "from": before, "to": to, "action": action, "by": who or "", "note": str(note or "")[:500]})
    item.lifecycle_history_json = json.dumps(history[-100:])
    db.flush()
    return {"catalog_item": item.name, "from": before, "lifecycle": to, "lifecycle_label": LIFECYCLE_LABELS[to], "action": action,
            "retired_offering_id": retired_offering}


# ---------------------------------------------------------------- publication


def _stub(name: str):
    from app.capabilities import service

    return service(name)


def preview(db: Session, tenant_id: int, names: list[str] | None, targets: list[str] | None) -> dict[str, Any]:
    chosen = _scope(db, tenant_id, names)
    targets = _targets(targets)
    rows = []
    for item in chosen:
        ready = readiness(checks(db, tenant_id, item))
        state = sync_state(db, tenant_id, item)
        rows.append({"name": item.name, "code": item.code, "lifecycle": item.lifecycle,
                     "targets": {t: {"ready": ready[t]["ready"], "blockers": ready[t]["blockers"], "state": state[t]["state"]} for t in targets}})
    return {"items": rows, "targets": targets}


def _targets(raw: Any) -> list[str]:
    chosen = [t.lower() for t in _split(raw)] or list(TARGETS)
    bad = [t for t in chosen if t not in TARGETS]
    if bad:
        raise ProductMasterError(f"Publish to crm, billing and / or provisioning - not {', '.join(bad)}")
    return [t for t in TARGETS if t in chosen]


def _scope(db: Session, tenant_id: int, names: Any) -> list[CatalogItem]:
    ensure_items(db, tenant_id)
    wanted = _split(names)
    if not wanted or [w.lower() for w in wanted] in (["all"], ["changed"], ["ready"]):
        rows = (db.query(CatalogItem).filter(CatalogItem.tenant_id == tenant_id, CatalogItem.lifecycle.in_(("approved", "launched")))
                .order_by(CatalogItem.name).all())
        if [w.lower() for w in wanted] == ["changed"] or not wanted:
            # what is new or changed since it was last published (all of it, the first time)
            rows = [r for r in rows if any(s["state"] != "in_sync" for s in sync_state(db, tenant_id, r).values())]
        if not rows:
            raise ProductMasterError("Nothing approved is new or changed since the last publication - name the products to publish")
        return rows
    return [item_of(db, tenant_id, n) for n in wanted]


def publish(db: Session, tenant_id: int, names: Any = None, targets: Any = None, *, notes: str = "", who: str = "") -> dict[str, Any]:
    chosen = _scope(db, tenant_id, names)
    targets = _targets(targets)
    version = (db.query(func.max(CatalogPublication.version)).filter(CatalogPublication.tenant_id == tenant_id).scalar() or 0) + 1
    pub = CatalogPublication(tenant_id=tenant_id, version=version, number=f"PUB-{version:04d}", items_json=json.dumps([i.name for i in chosen]),
                             targets_json=json.dumps(targets), notes=str(notes or "")[:2000], published_by=who[:200])
    db.add(pub)
    db.flush()
    results: dict[str, Any] = {}
    payloads: dict[str, Any] = {}
    synced: list[tuple[CatalogItem, str]] = []
    for target in targets:
        docs, blocked = [], {}
        for item in chosen:
            offering = offering_for(db, tenant_id, item)
            decomposition = tree(db, tenant_id, item)
            ready = readiness(checks(db, tenant_id, item, offering, decomposition))[target]
            if not ready["ready"]:
                blocked[item.name] = ready["blockers"]
                continue
            docs.append((item, payload(db, tenant_id, item, target, offering, decomposition)))
        entry: dict[str, Any] = {"status": "blocked" if blocked else "skipped", "published": [], "blocked": blocked, "reference": "", "message": ""}
        if docs:
            try:
                entry.update(_deliver(db, tenant_id, target, version, [d for _, d in docs], [i for i, _ in docs]))
                entry["published"] = [i.name for i, _ in docs]
                entry["status"] = "partial" if blocked else "published"
                synced += [(i, target) for i, _ in docs]
            except ValueError as exc:  # the downstream system refused or is down - nothing of this layer is kept as published
                _stub("stub.keep_failure")(db, exc)
                entry.update(status="failed", message=str(exc))
        elif blocked:
            entry["message"] = "Nothing ready for this layer"
        results[target] = entry
        payloads[target] = {"catalogVersion": version, "items": [d for _, d in docs]}
    now = utcnow()
    for item, target in synced:
        digest = checksum(payload(db, tenant_id, item, target))  # as it stands now - publishing to CRM launches it (its launch date)
        row = db.query(CatalogSync).filter(CatalogSync.item_id == item.id, CatalogSync.target == target).first()
        if row is None:
            row = CatalogSync(tenant_id=tenant_id, item_id=item.id, target=target, publication_id=pub.id, version=version, checksum=digest)
            db.add(row)
        row.publication_id, row.version, row.checksum, row.published_at = pub.id, version, digest, now
    statuses = [r["status"] for r in results.values()]
    pub.status = ("published" if all(s == "published" for s in statuses) else
                  "failed" if not any(s in ("published", "partial") for s in statuses) else "partial")
    pub.results_json = json.dumps(results, default=str)
    pub.payload_json = json.dumps(payloads, default=str)
    db.flush()
    from app.crm_core import catalog_sync  # the systems that sync with every publication get what was published

    synced = catalog_sync.after_publish(db, tenant_id, results, pub.id, who=who)
    return {**publication_out(pub, detail=False), "synced": synced}


def _deliver(db: Session, tenant_id: int, target: str, version: int, docs: list[dict[str, Any]], chosen: list[CatalogItem]) -> dict[str, Any]:
    if target == "crm":
        from app.integration import tmf620_adapter

        made_live = []
        for item in chosen:
            offering = offering_for(db, tenant_id, item)
            if offering is not None and offering.status == OfferingStatus.draft:
                tmf620_adapter.publish_offering(db, offering.id)
                made_live.append(item.name)
            if item.sid_type == "product_specification" and not db.query(ProductSpecification.id).filter(
                    ProductSpecification.tenant_id == tenant_id, ProductSpecification.name == item.name).first():
                db.add(ProductSpecification(tenant_id=tenant_id, name=item.name, product_line=item.product_line or "addon"))
            if item.lifecycle == "approved":
                transition(db, tenant_id, item, "launch", note=f"published to CRM in catalog version {version}", who="Product Master")
        return {"reference": f"CRM-CAT-{version}", "message": (f"On sale now: {', '.join(made_live)}" if made_live else "Sales catalog updated")}
    exchange = _stub("stub.exchange")
    if target == "billing":
        reply = exchange("stub_billing", "POST", "/pdc/v1/chargeOffers/bulk", {"catalogVersion": version, "chargeOffers": docs},
                         lambda r: {"id": f"PDC-{version:04d}", "status": "accepted", "accepted": len(r["chargeOffers"]), "@type": "ChargeOfferImport"},
                         db=db, tenant_id=tenant_id, source="product-master")
        return {"reference": reply.get("id", ""), "message": f"{reply.get('accepted', len(docs))} charge offer(s) accepted by billing"}
    reply = exchange("stub_network", "POST", "/serviceCatalogManagement/v4/importJob", {"catalogVersion": version, "serviceCandidates": docs},
                     lambda r: {"id": f"SVC-CAT-{version:04d}", "status": "completed", "imported": len(r["serviceCandidates"]), "@type": "ImportJob"},
                     db=db, tenant_id=tenant_id, source="product-master")
    return {"reference": reply.get("id", ""), "message": f"{reply.get('imported', len(docs))} service catalog entr{'y' if len(docs) == 1 else 'ies'} imported"}


def publication_out(p: CatalogPublication, detail: bool = False) -> dict[str, Any]:
    out = {"id": p.id, "brt_id": p.brt_id, "number": p.number, "version": p.version, "status": p.status, "items": _j(p.items_json, []),
           "targets": _j(p.targets_json, []), "results": _j(p.results_json, {}), "notes": p.notes, "published_by": p.published_by,
           "created_at": p.created_at, "publication_id": p.id}
    if detail:
        out["payloads"] = _j(p.payload_json, {})
    return out


def publications(db: Session, tenant_id: int, limit: int = 100) -> list[dict[str, Any]]:
    rows = db.query(CatalogPublication).filter(CatalogPublication.tenant_id == tenant_id).order_by(CatalogPublication.version.desc()).limit(limit)
    return [publication_out(p) for p in rows]


def publication(db: Session, tenant_id: int, ref: Any) -> dict[str, Any]:
    text = str(ref or "").strip()
    q = db.query(CatalogPublication).filter(CatalogPublication.tenant_id == tenant_id)
    row = (q.filter(CatalogPublication.id == int(text)).first() if text.isdigit() else
           q.filter(func.lower(CatalogPublication.number) == text.lower()).first())
    if row is None:
        raise ProductMasterError(f"No catalog publication {text}")
    return publication_out(row, detail=True)


# ---------------------------------------------------------------- AI enrichment

ASPECTS = ("descriptions", "classification", "billing", "provisioning", "services", "review")
# a full proposal (every aspect, each with its reason, plus the decomposition) runs past the own model's default 1024 tokens
# (num_predict in deploy/local_llm.sh) - asked for explicitly, and well inside its 8192-token context with the prompt
ENRICH_MAX_TOKENS = 3000
_ASPECT_FIELDS = {
    "descriptions": ("short_description", "long_description", "marketing_copy", "tags"),
    "classification": ("sid_type", "product_line", "family", "category", "channels", "brand"),
    "billing": ("charge_code", "gl_code", "tax_category", "revenue_type", "billing_frequency", "proration", "charge_type"),
    "provisioning": ("service_type", "fulfilment_pattern", "activation_system", "lead_time_days"),
}

_PROMPT = """You are the product-data steward of a telecom operator's Product Master (TM Forum SID). You get ONE product:
its name, SID type, classification, descriptions, list price, segment, bundled products, attributes from the product
model, billing and provisioning data, its current service decomposition, and the operator's service catalog.

Propose values for the requested aspects ONLY, true to THIS product (never generic filler, never invent a price):
- descriptions: short_description (one line, <= 140 chars, customer-facing), long_description (2-4 sentences, what the
  customer gets), marketing_copy (one punchy line), tags (3-6 search keywords).
- classification: sid_type (product_offering | bundled_offering | product_specification), product_line (connectivity,
  broadband, voip, mobile, mobile_addon, iptv, equipment, vpn, security, cloud ...), family, category as a path
  ("Consumer / Broadband / Fibre"), channels from [retail_store, online, app, call_center, b2b_direct, partner, wholesale].
- billing: charge_code (e.g. "RC-FIB300"), gl_code (revenue GL account, e.g. "4100-Broadband Revenue"), tax_category,
  revenue_type from [recurring_service, usage, one_time, equipment, installation, value_added], billing_frequency from
  [monthly, quarterly, annual, one_time, per_use, prepaid_validity], proration (daily | none), charge_type (recurring | one_time).
- provisioning: service_type (e.g. "FTTH broadband", "5G FWA", "Mobile prepaid"), fulfilment_pattern (how it is
  delivered), activation_system (the OSS / network element), lead_time_days.
- services: its decomposition - customer facing services, each realised by resource facing services, each using
  resources. Reuse names from service_catalog when one fits; new ones are allowed when nothing fits.
- review: findings - what looks wrong, inconsistent or missing (severity high | medium | low), each with a fix.

Return JSON only:
{"summary": "one or two sentences", "values": {"field": "value", ...},
 "reasons": {"field": "why, in one short sentence"},
 "services": [{"cfs": str, "reason": str, "rfs": [{"name": str, "resources": [str]}]}],
 "findings": [{"severity": "high"|"medium"|"low", "text": str, "fix": str}]}"""


def _context(db: Session, tenant_id: int, item: CatalogItem) -> dict[str, Any]:
    offering = offering_for(db, tenant_id, item)
    attrs, components = _model_attrs(db, tenant_id, item)
    return {
        "product": item.name, "code": item.code, "sid_type": item.sid_type, "product_line": item.product_line, "family": item.family,
        "category": item.category, "short_description": item.short_description, "long_description": item.long_description,
        "tags": _split(item.tags), "channels": _split(item.channels),
        "segment": offering.segment if offering else None, "monthly_list_price": offering.price if offering else None,
        "bundled_products": _split(offering.composition) if offering else [],
        "attributes": [{"name": a["name"], "kind": a.get("kind"), "values": (a.get("values") or [])[:12]} for a in attrs][:30],
        "child_products": [{"name": c["name"], "charge_type": c.get("charge_type"), "price": c.get("price")} for c in components][:20],
        "billing": billing_of(item), "provisioning": provisioning_of(item),
        "decomposition": [{"cfs": n["name"], "rfs": [{"name": c["name"], "resources": [r["name"] for r in c["children"]]} for c in n["children"]]}
                          for n in tree(db, tenant_id, item)],
        "service_catalog": {layer: [s.name for s in specs(db, tenant_id, layer)][:80] for layer in LAYERS},
    }


def _rules(db: Session, tenant_id: int, item: CatalogItem) -> dict[str, Any]:
    """The standard rules' proposals - what can be worked out without a model."""
    offering = offering_for(db, tenant_id, item)
    kind = _kind_of_line(item.product_line, item.name)
    prepaid = bool(re.search(r"prepaid", f"{item.name} {item.product_line}", re.I))
    short = re.sub(r"[^A-Z0-9]", "", item.code.upper().split("-", 1)[-1])[:10] or "ITEM"
    values: dict[str, Any] = {
        "charge_type": "one_time" if kind == "equipment" else "recurring",
        "revenue_type": "equipment" if kind == "equipment" else "recurring_service",
        "billing_frequency": "one_time" if kind == "equipment" else ("prepaid_validity" if prepaid else "monthly"),
        "proration": "none" if kind == "equipment" or prepaid else "daily",
        "charge_code": f"{'OC' if kind == 'equipment' else 'RC'}-{short}",
        "tax_category": "telecom_services_standard" if kind != "equipment" else "goods_standard",
        "gl_code": {"mobile": "4200-Mobile Service Revenue", "equipment": "4600-Equipment Sales"}.get(kind, "4100-Fixed Service Revenue"),
        "service_type": {"mobile": "Mobile prepaid" if prepaid else "Mobile postpaid", "equipment": "Customer equipment"}.get(kind, "Fixed broadband"),
        "fulfilment_pattern": {"mobile": "Mobile activation (number, SIM, network)", "equipment": "Ship equipment"}.get(kind, "Install, activate and test"),
        "activation_system": {"mobile": "HSS / UDM, PCF, OCS", "equipment": "Warehouse"}.get(kind, "OSS activation"),
        "lead_time_days": {"mobile": 0, "equipment": 3}.get(kind, 5),
    }
    if not item.channels:
        values["channels"] = "b2b_direct,partner" if offering is not None and str(offering.segment).upper().startswith("B2B") else "retail_store,online,app"
    if not item.product_line and offering is not None:
        values["product_line"] = {"mobile": "mobile", "equipment": "equipment"}.get(kind, "connectivity")
    if not item.short_description:
        values["short_description"] = item.name + (f" - {offering.segment} plan at {offering.price:,.0f} a month" if offering is not None else "")
    reasons = {k: "Standard for this kind of product" for k in values}
    services = [{"cfs": c, "reason": "Usually realises this kind of product",
                 "rfs": [{"name": r, "resources": next((s[4] for s in STARTER["rfs"] if s[0] == r), [])}
                         for r in next((s[4] for s in STARTER["cfs"] if s[0] == c), [])]} for c in suggested_services(item)]
    return {"summary": "Standard values for this kind of product - an AI model (Admin -> AI) proposes descriptions and a review too.",
            "values": values, "reasons": reasons, "services": services, "findings": []}


def _clean(item: CatalogItem, raw: dict[str, Any], aspects: list[str]) -> dict[str, Any]:
    allowed = {f for a in aspects for f in _ASPECT_FIELDS.get(a, ())}
    values = raw.get("values") if isinstance(raw.get("values"), dict) else {}
    out: dict[str, Any] = {}
    for field, value in values.items():
        if field not in allowed or value in (None, "", []):
            continue
        if isinstance(value, list):
            value = ",".join(str(v) for v in value)
        text = str(value).strip()
        if field == "sid_type" and text not in SID_TYPES:
            continue
        if field == "revenue_type" and text not in REVENUE_TYPES:
            continue
        if field == "billing_frequency" and text not in FREQUENCIES:
            continue
        if field == "channels":
            text = ",".join(c for c in _split(text) if c in CHANNELS)
            if not text:
                continue
        out[field] = text[:300] if field == "short_description" else text[:4000]
    services = []
    if "services" in aspects:
        for s in raw.get("services") or []:
            if isinstance(s, dict) and str(s.get("cfs") or "").strip():
                services.append({"cfs": str(s["cfs"]).strip()[:200], "reason": str(s.get("reason") or "")[:300],
                                 "rfs": [{"name": str(r.get("name")).strip()[:200], "resources": [str(x).strip()[:200] for x in (r.get("resources") or []) if str(x).strip()][:10]}
                                         for r in (s.get("rfs") or []) if isinstance(r, dict) and str(r.get("name") or "").strip()][:10]})
    findings = [{"severity": f.get("severity") if f.get("severity") in ("high", "medium", "low") else "medium", "text": str(f.get("text"))[:400],
                 "fix": str(f.get("fix") or "")[:400]}
                for f in (raw.get("findings") or []) if isinstance(f, dict) and f.get("text")] if "review" in aspects else []
    reasons = raw.get("reasons") if isinstance(raw.get("reasons"), dict) else {}
    return {"values": out, "reasons": {k: str(reasons.get(k) or "")[:300] for k in out}, "services": services[:8], "findings": findings[:12],
            "summary": str(raw.get("summary") or "")[:600]}


def _current(item: CatalogItem, field: str) -> str:
    if field in BILLING_FIELDS:
        return str(billing_of(item).get(field) or "")
    if field in PROVISIONING_FIELDS:
        return str(provisioning_of(item).get(field) or "")
    return str(getattr(item, field, "") or "")


def propose(db: Session, tenant_id: int, item: CatalogItem, aspects: Any = None) -> dict[str, Any]:
    """AI enrichment proposals - nothing is saved."""
    from app.crm_core import llm

    chosen = [a for a in (_split(aspects) or list(ASPECTS)) if a in ASPECTS] or list(ASPECTS)
    target = llm.resolve(db, tenant_id)
    source, model, note = "rules", "", ""
    raw: dict[str, Any]
    if target is None:
        raw, note = _rules(db, tenant_id, item), "No AI model is set up for this tenant (Admin -> AI) - these are the standard rules' values."
    else:
        try:
            raw = llm.chat_json(target, _PROMPT, json.dumps({"aspects": chosen, **_context(db, tenant_id, item)}, default=str)
                                + "\n\nPropose the requested aspects for this product.",
                                max_tokens=ENRICH_MAX_TOKENS)
            source, model = "ai", str(getattr(target, "label", "") or "AI model")
        except llm.LlmUnavailable as exc:
            raw, note = _rules(db, tenant_id, item), f"The AI model didn't answer ({exc}) - these are the standard rules' values."
    cleaned = _clean(item, raw if isinstance(raw, dict) else {}, chosen)
    if source == "ai":  # the rules fill what the model left out of billing / provisioning
        rules = _clean(item, _rules(db, tenant_id, item), chosen)
        for field, value in rules["values"].items():
            if field not in cleaned["values"] and field in _ASPECT_FIELDS["billing"] + _ASPECT_FIELDS["provisioning"]:
                cleaned["values"][field] = value
                cleaned["reasons"][field] = "Standard for this kind of product (rules)"
        if not cleaned["services"] and "services" in chosen:
            cleaned["services"] = rules["services"]
    existing = {n["name"].lower(): n for n in tree(db, tenant_id, item)}
    proposals = []
    for field, value in cleaned["values"].items():
        now = _current(item, field)
        if now.strip().lower() == str(value).strip().lower():
            continue
        proposals.append({"field": field, "label": FIELD_LABELS.get(field, field), "current": now, "proposed": value,
                          "reason": cleaned["reasons"].get(field, ""), "fills_gap": not now})
    services = []
    for s in cleaned["services"]:
        have = spec_of(db, tenant_id, s["cfs"], "cfs")
        services.append({**s, "exists": have is not None, "mapped": s["cfs"].lower() in existing,
                         "rfs": [{**r, "exists": spec_of(db, tenant_id, r["name"], "rfs") is not None} for r in s["rfs"]]})
    return {"catalog_item": item.name, "source": source, "model": model, "note": note, "aspects": chosen,
            "summary": cleaned["summary"], "proposals": proposals, "services": services, "findings": cleaned["findings"]}


def apply(db: Session, tenant_id: int, item: CatalogItem, values: dict[str, Any] | None, services: list[dict[str, Any]] | None = None, *,
          source: str = "ai", model: str = "", who: str = "", reasons: dict[str, str] | None = None) -> dict[str, Any]:
    """Writes the accepted proposals (and decomposition) - each value remembers it came from the AI or the rules."""
    values = {k: v for k, v in (values or {}).items() if k in TEXT_FIELDS + BILLING_FIELDS + PROVISIONING_FIELDS and v not in (None, "")}
    changed: list[str] = []
    by = source if source in ("ai", "rules") else "user"
    for field, value in values.items():
        _, c, _ = upsert_item(db, tenant_id, item.name, {field: value}, by=by, who=who, reason=(reasons or {}).get(field, ""), model=model)
        changed += c
    mapped: list[str] = []
    for s in services or []:
        cfs_name = str(s.get("cfs") or "").strip()
        if not cfs_name:
            continue
        cfs = spec_of(db, tenant_id, cfs_name, "cfs") or upsert_spec(db, tenant_id, "cfs", cfs_name, description=str(s.get("reason") or ""))[0]
        for r in s.get("rfs") or []:
            rfs = spec_of(db, tenant_id, r.get("name"), "rfs") or upsert_spec(db, tenant_id, "rfs", r.get("name"))[0]
            link(db, tenant_id, cfs, rfs)
            for res_name in r.get("resources") or []:
                res = spec_of(db, tenant_id, res_name, "resource") or upsert_spec(db, tenant_id, "resource", res_name)[0]
                link(db, tenant_id, rfs, res)
        link(db, tenant_id, item, cfs)
        mapped.append(cfs.name)
    if mapped:
        provenance = _j(item.provenance_json, {})
        provenance["services"] = {"by": by, "at": _now(), **({"model": model} if model else {}), "reason": "decomposition " + ", ".join(mapped)}
        item.provenance_json = json.dumps(provenance)
        db.flush()
    return {"catalog_item": item.name, "changed": changed, "services_mapped": mapped, "source": by}


def fill_gaps(db: Session, tenant_id: int, item: CatalogItem, aspects: Any = None, who: str = "") -> dict[str, Any]:
    """Enrichment from the command bar: proposals are applied only where the record is empty - never over what people wrote."""
    proposal = propose(db, tenant_id, item, aspects)
    values = {p["field"]: p["proposed"] for p in proposal["proposals"] if p["fills_gap"]}
    reasons = {p["field"]: p["reason"] for p in proposal["proposals"]}
    services = [s for s in proposal["services"] if not s["mapped"]] if not tree(db, tenant_id, item) else []
    done = apply(db, tenant_id, item, values, services, source=proposal["source"], model=proposal["model"], who=who, reasons=reasons)
    return {**done, "summary": proposal["summary"], "note": proposal["note"], "findings": proposal["findings"],
            "left_for_review": [p["label"] for p in proposal["proposals"] if not p["fills_gap"]]}
