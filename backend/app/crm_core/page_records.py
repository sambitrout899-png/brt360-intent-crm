"""Which records have pages in the Page Designer, and every field and button each one offers.

Nothing is left out: a built-in record offers every column it keeps (named from the column, typed
from it, choices from its enumeration) beside the curated fields of page_service.CORE_FIELDS and the
field definitions (standard and custom). Columns the record's processes keep - a status, a price, a
timestamp - are offered read-only: they can be shown, labelled, placed and hidden, but are changed by
the record's actions. A column a curated page does not show yet is offered in the palette, not
pushed onto pages already designed - the admin chooses.

Buttons: every intent that acts on the record (its target), the generic record actions, and the
tenant's own flows are offered as page buttons; the record's built-in action buttons can be hidden
per page (layout "hidden_actions").
"""

from __future__ import annotations

import datetime as dt
import enum
import importlib
from typing import Any

from sqlalchemy import Boolean, Date, DateTime, Enum, Float, Integer, Numeric, Text
from sqlalchemy.orm import Session

# record type -> (label, "module:Model", licence) - the built-in records a page can be designed for
RECORDS: dict[str, tuple[str, str]] = {
    "party": ("Prospect / Customer", "app.models.crm:Party"),
    "lead": ("Lead", "app.models.crm:Lead"),
    "opportunity": ("Opportunity", "app.models.crm:Opportunity"),
    "quote": ("Quote", "app.models.crm:Quote"),
    "order": ("Order", "app.models.orders:Order"),
    "contact": ("Contact", "app.models.comms:CmContact"),
    "billing_profile": ("Billing profile", "app.models.comms:CmBillingProfile"),
    "address": ("Address", "app.models.comms:CmAddress"),
    "premise": ("Premises", "app.models.comms:CmPremise"),
    "ticket": ("Trouble ticket", "app.models.assurance:TroubleTicket"),
    "work_order": ("Work order", "app.models.assurance:WorkOrder"),
    "asset": ("Installed service (asset)", "app.models.fulfillment:Asset"),
}
# the records' side tables a page can show too (one row per record) - (prefix, "module:Model", foreign key, label)
SIDE_TABLES: dict[str, list[tuple[str, str, str, str]]] = {
    "party": [("profile", "app.models.crm:PartyProfile", "party_id", "Profile")],
    "opportunity": [("config", "app.models.crm:OpportunityConfig", "opportunity_id", "Configuration")],
    "order": [("profile", "app.models.orders:OrderProfile", "order_id", "Order profile")],
}
# never offered: the plumbing of a row
_INTERNAL = {"id", "tenant_id", "password_hash"}
_LABELS = {"brt_id": "BRT ID", "party_id": "Customer", "lead_id": "Lead", "opportunity_id": "Opportunity", "quote_id": "Quote",
           "order_id": "Order", "order_item_id": "Order line", "ticket_id": "Ticket", "service_order_id": "Service order",
           "service_account_id": "Service account", "billing_account_id": "Billing account", "billing_profile_id": "Billing profile",
           "created_at": "Created", "updated_at": "Last changed", "offering_name": "Product", "msisdn": "Mobile number",
           "sla_class": "SLA class", "url": "URL", "email": "Email", "phone": "Phone"}
# lookup targets of foreign keys - a page shows the record, not its number
_LOOKUPS = {"party_id": "party", "lead_id": "lead", "opportunity_id": "opportunity", "quote_id": "quote", "order_id": "order",
            "ticket_id": "ticket", "billing_profile_id": "billing_profile"}


def model_of(entity_type: str):
    spec = RECORDS.get(entity_type)
    if spec is None:
        return None
    module, _, name = spec[1].partition(":")
    return getattr(importlib.import_module(module), name)


def _side_model(path: str):
    module, _, name = path.partition(":")
    return getattr(importlib.import_module(module), name)


def label_of(entity_type: str) -> str:
    return RECORDS.get(entity_type, (entity_type,))[0]


def _label(key: str) -> str:
    if key in _LABELS:
        return _LABELS[key]
    words = key.removesuffix("_id").removesuffix("_json").replace("_", " ").strip()
    return words[:1].upper() + words[1:]


def _type_of(column) -> tuple[str, list[str]]:
    t = column.type
    if isinstance(t, Enum):
        return "picklist", [e.value for e in t.enum_class] if t.enum_class else list(t.enums)
    if isinstance(t, Boolean):
        return "boolean", []
    if isinstance(t, (Integer,)):
        return "number", []
    if isinstance(t, (Float, Numeric)):
        return "number", []
    if isinstance(t, DateTime):
        return "text", []  # a timestamp the record keeps - shown as it is, never typed in
    if isinstance(t, Date):
        return "date", []
    if isinstance(t, Text):
        return "textarea", []
    name = column.key
    if "email" in name:
        return "email", []
    if name in ("phone", "mobile", "msisdn") or name.endswith("_phone"):
        return "phone", []
    return "text", []


def columns(entity_type: str) -> list[dict[str, Any]]:
    """Every column of the record (and its side tables) as a page field spec - curated or not."""
    model = model_of(entity_type)
    if model is None:
        return []
    out = []
    for prefix, path, fk, section in [("", "", "", "Record")] + SIDE_TABLES.get(entity_type, []):
        m = model if not prefix else _side_model(path)
        for col in m.__table__.columns:
            key = col.key
            if key in _INTERNAL or (prefix and key == fk) or key.endswith("_json"):
                continue  # plumbing, or a stored blob (its parts are fields of their own where a page needs them)
            data_type, values = _type_of(col)
            if key in _LOOKUPS:
                data_type, values = "lookup", [_LOOKUPS[key]]
            out.append({"key": f"{prefix}.{key}" if prefix else key, "column": key, "side": prefix or None, "label": _label(key),
                        "data_type": data_type, "values": values, "section": section})
    return out


def get_record(db: Session, tenant_id: int, entity_type: str, record_id: int):
    model = model_of(entity_type)
    if model is None:
        return None
    obj = db.get(model, record_id)
    if obj is None or getattr(obj, "tenant_id", tenant_id) != tenant_id:
        return None
    return obj


def plain(value: Any) -> Any:
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, (dt.datetime, dt.date)):
        return value.isoformat()
    return value


def column_value(db: Session, entity_type: str, obj, key: str) -> Any:
    """A column's value on the record (or on its side table: "profile.account_status")."""
    if "." in key:
        prefix, _, col = key.partition(".")
        side = next((s for s in SIDE_TABLES.get(entity_type, []) if s[0] == prefix), None)
        if side is None:
            return None
        row = getattr(obj, prefix, None)
        if row is None:
            row = db.query(_side_model(side[1])).filter(getattr(_side_model(side[1]), side[2]) == obj.id).first()
        return plain(getattr(row, col, None)) if row is not None else None
    return plain(getattr(obj, key, None))


# ---------------------------------------------------------------- buttons


def standard_actions(db: Session, tenant_id: int, entity_type: str, entries: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """The intents that act on this record - what its action bar can show, and what a page button can run."""
    from app import capabilities

    out = []
    for e in entries if entries is not None else capabilities.service("intents.all")(db, tenant_id):
        if not e.get("is_active", True):
            continue
        fields = {f["key"] for f in e.get("fields") or []}
        if e.get("target") == entity_type or f"{entity_type}_id" in fields or (e.get("target") == "@entity_type"):
            out.append({"code": e["code"], "label": e["label"], "generic": e.get("target") == "@entity_type",
                        "segment": e.get("segment"), "flow": e["code"].startswith("FLOW-")})
    return out


def hidden_actions(db: Session, tenant_id: int, entity_type: str, segment: str | None) -> set[str]:
    """The built-in action buttons the record's page hides (Page Designer -> Record buttons)."""
    from app.crm_core import page_service
    from app.db import cached
    from app.models.pages import PageLayout

    def load() -> set[str]:
        try:
            shown = page_service.page(db, tenant_id, entity_type, segment)
        except ValueError:
            return set()
        return {str(c) for c in shown["layout"].get("hidden_actions") or []}

    # asked for every record on a list's page of buttons - once per page kind per request (a saved page drops it)
    return set(cached(db, ("hidden_actions", tenant_id, entity_type, segment), PageLayout, load))
