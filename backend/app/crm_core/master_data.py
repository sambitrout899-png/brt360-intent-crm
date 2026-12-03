"""An administrator corrects master data in place - every value of the record.

Master data is what the business keeps about who it deals with: prospects and
customers (a Party with its B2B/B2C profile, its place in the account
hierarchy and every page field), their contacts, billing profiles, addresses
and premises. An admin can change any of their values here, whatever state
the record is in (an inactive customer, a qualified prospect...).

Transactions - leads, opportunities, quotes, orders, services, tickets,
invoices, payments - are not here: they change through their sales and service
processes (revise a quote, change an installed service...), which keep their
prices, approvals and history right.

The record's own rules still hold - a phone number must be a phone number, a
B2C customer needs a mobile number and an ID, a hierarchy can't loop, a card
payment needs the card's last four digits - because master data is read by
every process that comes after. Each save is kept (models/master_data.py):
who changed which value, from what to what, and why.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models.auth import User
from app.models.comms import ACCOUNT_CLASSES, CmAccountDetail, CmAddress, CmBillingProfile, CmContact, CmContactAccount, CmPremise
from app.models.crm import Party, PartyProfile
from app.models.master_data import MasterDataChange

# What isn't master data, and where it changes instead.
TRANSACTIONS = {
    "lead": "a lead moves through qualification",
    "opportunity": "an opportunity changes through its sales process (configure, quote, close)",
    "quote": "a quote changes by revising it (new revision, negotiated price) and its approval",
    "order": "an order changes through order management (revise, cancel) or a change to the installed service",
    "asset": "an installed service changes through a change order (modify, suspend, disconnect...)",
    "service": "an installed service changes through a change order (modify, suspend, disconnect...)",
    "ticket": "a ticket changes through its service process",
    "invoice": "an invoice changes through an adjustment request",
    "payment": "a payment changes through an adjustment or a refund",
}
ALIASES = {"customer": "party", "prospect": "party", "account": "party", "parties": "party", "customers": "party",
           "prospects": "party", "accounts": "party", "contacts": "contact", "billing_profiles": "billing_profile",
           "billing-profile": "billing_profile", "addresses": "address", "premises": "premise"}


@dataclass
class F:
    key: str
    label: str
    type: str = "text"  # text / textarea / email / phone / integer / number / boolean / picklist / party / date
    section: str = "Details"
    options: list[str] | None = None  # picklist values (the stored values; labels in `labels`)
    labels: dict[str, str] = field(default_factory=dict)
    required: bool = False
    readonly: bool = False
    help: str = ""
    store: str = "col"  # col / profile / detail / custom


@dataclass
class Entity:
    key: str
    label: str
    model: type
    title: Callable[[Any], str]
    subtitle: Callable[[Session, Any], str]
    search: tuple[str, ...]


ENTITIES: dict[str, Entity] = {
    "party": Entity("party", "Prospect / customer", Party, lambda p: p.name,
                    lambda db, p: " · ".join(x for x in ((p.profile.segment if p.profile else ""), p.email or "", p.phone or "") if x),
                    ("name", "email", "phone", "brt_id")),
    "contact": Entity("contact", "Contact", CmContact, lambda c: f"{c.first_name} {c.last_name}".strip(),
                      lambda db, c: " · ".join(x for x in (c.title, c.email, c.phone) if x),
                      ("first_name", "last_name", "email", "phone", "brt_id")),
    "billing_profile": Entity("billing_profile", "Billing profile", CmBillingProfile, lambda b: b.name,
                              lambda db, b: " · ".join(x for x in (_party_name(db, b.party_id), b.frequency, b.payment_method) if x),
                              ("name", "email", "brt_id")),
    "address": Entity("address", "Address", CmAddress,
                      lambda a: ", ".join(x for x in (" ".join(y for y in (a.house_number, a.street) if y), a.city) if x) or a.raw or f"Address #{a.id}",
                      lambda db, a: " · ".join(x for x in (_party_name(db, a.party_id), a.kind, a.postal_code) if x),
                      ("raw", "street", "city", "postal_code", "brt_id")),
    "premise": Entity("premise", "Premises", CmPremise, lambda p: p.address,
                      lambda db, p: " · ".join(x for x in (p.city, p.premise_type, _party_name(db, p.party_id)) if x),
                      ("address", "city", "postal_code", "brt_id")),
}


def _party_name(db: Session, party_id: int | None) -> str:
    p = db.get(Party, party_id) if party_id else None
    return p.name if p is not None else ""


def entity_of(raw: str) -> Entity:
    key = str(raw or "").strip().lower().replace(" ", "_")
    key = ALIASES.get(key, key)
    if key in ENTITIES:
        return ENTITIES[key]
    if key in TRANSACTIONS or key.rstrip("s") in TRANSACTIONS:
        why = TRANSACTIONS.get(key) or TRANSACTIONS[key.rstrip("s")]
        raise LookupError(f"A {key.rstrip('s')} is a transaction, not master data - {why}")
    raise LookupError(f"No master data called '{raw}' - there are: {', '.join(e.label for e in ENTITIES.values())}")


def record_of(db: Session, tenant_id: int, entity: Entity, record_id: int):
    obj = db.get(entity.model, record_id)
    if obj is None or obj.tenant_id != tenant_id:
        raise LookupError(f"{entity.label} {record_id} not found")
    return obj


# ---------------------------------------------------------------- the fields of each kind


def _party_fields(db: Session, tenant_id: int, party: Party) -> list[F]:
    from app import capabilities
    from app.crm_core import account_hierarchy, custom_field_service, page_service

    price_lists = capabilities.service("pricing.price_list_names")(db, tenant_id)
    contact_ids = [cid for (cid,) in db.query(CmContactAccount.contact_id).filter(CmContactAccount.party_id == party.id)]
    contacts = db.query(CmContact).filter(CmContact.id.in_(contact_ids or [0])).order_by(CmContact.id).all()
    industries = [f for f in page_service.CORE_FIELDS["party"] if f["key"] == "industry"][0]["allowed_values"].split(",")
    out = [
        F("name", "Name", required=True, section="Basics"),
        F("segment", "Prospect type", "picklist", "Basics", ["B2B", "B2C"], help="Business (B2B) or consumer (B2C)"),
        F("party_type", "Party type", "picklist", "Basics", ["organization", "individual"],
          {"organization": "Organization", "individual": "Individual"}, required=True),
        F("email", "Email", "email", "Basics"),
        F("phone", "Phone", "phone", "Basics"),
        F("industry", "Industry", "picklist", "Basics", industries, store="profile"),
        F("account_status", "Account status", "picklist", "Basics", ["prospect", "account"], {"prospect": "Prospect", "account": "Account"},
          store="profile", help="A prospect becomes an account when it is converted (INT-35)"),
        F("price_list_id", "Price list", "picklist", "Basics", [str(i) for i in price_lists], {str(i): n for i, n in price_lists.items()},
          store="profile", help="Empty = the tenant's default price list"),
        F("account_class", "Account class", "picklist", "Account hierarchy", list(ACCOUNT_CLASSES), dict(account_hierarchy.CLASS_LABELS),
          store="detail"),
        F("parent_party_id", "Parent account", "party", "Account hierarchy", store="detail", help="Empty = the top of its hierarchy"),
        F("account_type", "Account type", "picklist", "Account hierarchy", ["business", "residential"], store="detail"),
        F("site", "Site", section="Account hierarchy", store="detail"),
        F("region", "Region", section="Account hierarchy", store="detail"),
        F("synonyms", "Also known as", section="Account hierarchy", store="detail"),
        F("primary_contact_id", "Primary contact", "picklist", "Account hierarchy", [str(c.id) for c in contacts],
          {str(c.id): f"{c.first_name} {c.last_name}".strip() for c in contacts}, store="detail"),
        F("good_standing", "In good standing", "boolean", "Account hierarchy", store="detail",
          help="Off = centrally blocked: no new orders"),
        F("block_reason", "Block reason", section="Account hierarchy", store="detail"),
        F("partner", "Partner account", "boolean", "Account hierarchy", store="detail"),
        F("lock_assignment", "Lock assignment", "boolean", "Account hierarchy", store="detail",
          help="On = assignment rules leave its owner alone"),
    ]
    taken = {f.key for f in out}
    for d in custom_field_service.list_definitions(db, tenant_id, "party"):
        if d.key in taken or not custom_field_service.is_stored(d):  # a joined field is a related record's value
            continue
        kind = d.data_type if d.data_type in ("text", "textarea", "email", "phone", "number", "boolean", "picklist", "date") else "text"
        values = custom_field_service.allowed_values(d)
        out.append(F(d.key, d.label, kind, d.section or "More details", values or None, required=bool(d.required),
                     help=" · ".join(x for x in (d.help_text or "", f"{d.segment} only" if d.segment else "") if x), store="custom"))
    return out


def _custom_fields(db: Session, tenant_id: int, entity_key: str, taken: set[str]) -> list[F]:
    """The record's field definitions (Page Designer -> fields of a contact, billing profile, address, premises)."""
    from app.crm_core import custom_field_service

    out = []
    for d in custom_field_service.list_definitions(db, tenant_id, entity_key):
        if d.key in taken or not custom_field_service.is_stored(d):
            continue
        kind = d.data_type if d.data_type in ("text", "textarea", "email", "phone", "number", "boolean", "picklist", "date") else "text"
        out.append(F(d.key, d.label, kind, d.section or "More details", custom_field_service.allowed_values(d) or None,
                     required=bool(d.required), help=" · ".join(x for x in (d.help_text or "", f"{d.segment} only" if d.segment else "") if x),
                     store="custom"))
    return out


def _fields(db: Session, tenant_id: int, entity: Entity, obj) -> list[F]:
    if entity.key == "party":
        return _party_fields(db, tenant_id, obj)
    own = _own_fields(entity)
    return own + _custom_fields(db, tenant_id, entity.key, {f.key for f in own})


def _own_fields(entity: Entity) -> list[F]:
    if entity.key == "contact":
        return [
            F("first_name", "First name", section="Contact"), F("last_name", "Last name", required=True, section="Contact"),
            F("title", "Job title", section="Contact"), F("email", "Email", "email", "Contact"), F("phone", "Phone", "phone", "Contact"),
            F("preferred_channel", "Preferred channel", "picklist", "Contact", ["email", "phone", "sms"]),
            F("active", "Active", "boolean", "Contact"), F("notes", "Notes", "textarea", "Contact"),
        ]
    if entity.key == "billing_profile":
        return [
            F("name", "Profile name", required=True, section="Billing"),
            F("is_primary", "Primary profile", "boolean", "Billing", help="The profile new services are billed on"),
            F("frequency", "Bill frequency", "picklist", "Billing", ["monthly", "quarterly", "annual"]),
            F("bill_day", "Bill day", "integer", "Billing", help="1-28"),
            F("payment_terms_days", "Payment terms (days)", "integer", "Billing", help="1-90"),
            F("bill_media", "Bill media", "picklist", "Billing", ["email", "paper", "portal", "sms"]),
            F("email", "Bill email", "email", "Billing"), F("address", "Bill address", "textarea", "Billing"),
            F("payment_type", "Payment type", "picklist", "Payment", ["postpaid", "prepaid"]),
            F("payment_method", "Payment method", "picklist", "Payment", ["bill_me", "credit_card", "auto_debit"],
              {"bill_me": "Bill me", "credit_card": "Credit card", "auto_debit": "Automatic debit"}),
            F("card_brand", "Card brand", section="Payment"),
            F("card_last4", "Card - last 4 digits", section="Payment", help="Only the last four digits are ever kept"),
            F("bank_last4", "Bank account - last 4 digits", section="Payment"),
            F("card_blocked", "Card blocked", "boolean", "Payment"), F("blocked_reason", "Blocked reason", section="Payment"),
            F("auto_topup", "Auto top-up", "boolean", "Prepaid"), F("topup_amount", "Top-up amount", "number", "Prepaid"),
            F("topup_threshold", "Top-up when the balance falls below", "number", "Prepaid"),
            F("sms_notify", "SMS notifications", "boolean", "Prepaid"),
            # kept by billing and collections, not typed in
            F("prepaid_balance", "Prepaid balance", "number", "From billing", readonly=True),
            F("status", "Collections status", section="From billing", readonly=True),
            F("sub_status", "Collections sub-status", section="From billing", readonly=True),
        ]
    if entity.key == "address":
        return [
            F("kind", "Address type", "picklist", "Address", ["service", "billing", "mailing"]),
            F("is_primary", "Primary address", "boolean", "Address"),
            F("house_number", "House / building no.", section="Address"), F("street", "Street", section="Address"),
            F("unit", "Unit / floor", section="Address"), F("city", "City", section="Address"),
            F("region", "State / region", section="Address"), F("postal_code", "PIN / postal code", section="Address"),
            F("country", "Country", section="Address"), F("raw", "Address as given", "textarea", "Address"),
            F("access_instruction", "Access instructions", "textarea", "Address"),
            F("validated", "Validated", "boolean", "Validation", readonly=True,
              help="Changing the address clears this - validate it again against the street guide"),
            F("standard_form", "Standard form", section="Validation", readonly=True),
        ]
    return [  # premise
        F("address", "Address", required=True, section="Premises"), F("city", "City", section="Premises"),
        F("region", "State / region", section="Premises"), F("postal_code", "PIN / postal code", section="Premises"),
        F("premise_type", "Premises type", "picklist", "Premises", ["building", "apartment", "land", "office"]),
        F("buildings", "Buildings", "integer", "Premises"), F("floors", "Floors", "integer", "Premises"),
        F("status", "Status", "picklist", "Premises", ["active", "vacant"]),
        F("read_route", "Read route", section="Metering"), F("read_sequence", "Read sequence", "integer", "Metering"),
        F("bill_group", "Bill group", section="Metering"), F("notes", "Notes", "textarea", "Premises"),
    ]


def _values(db: Session, tenant_id: int, entity: Entity, obj, fields: list[F]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    detail = None
    from app.crm_core import custom_field_service

    custom = custom_field_service.get_values(db, tenant_id, entity.key, obj.id) if any(f.store == "custom" for f in fields) else {}
    if entity.key == "party":
        detail = db.query(CmAccountDetail).filter(CmAccountDetail.party_id == obj.id).first()
    for f in fields:
        if f.store == "custom":
            v = custom.get(f.key)
        elif f.store == "profile":
            v = getattr(obj.profile, f.key, None) if obj.profile is not None else None
        elif f.store == "detail":
            defaults = {"account_class": "customer", "good_standing": True, "partner": False, "lock_assignment": False}
            v = getattr(detail, f.key, None) if detail is not None else defaults.get(f.key)
        elif f.key == "segment":
            v = obj.profile.segment if obj.profile is not None else None
        else:
            v = getattr(obj, f.key, None)
        v = getattr(v, "value", v)
        if f.key in ("price_list_id", "primary_contact_id", "parent_party_id") and v is not None:
            v = str(v)
        out[f.key] = v
    return out


# ---------------------------------------------------------------- reading


def _shown(f: F, value: Any, db: Session) -> str:
    if value in (None, ""):
        return ""
    if f.type == "boolean":
        return "Yes" if value else "No"
    if f.type == "party":
        return _party_name(db, int(value)) or str(value)
    return f.labels.get(str(value), str(value))


def related(db: Session, tenant_id: int, entity: Entity, obj) -> list[dict[str, Any]]:
    """The other master data hanging off this record - each can be opened and corrected here too."""
    rows: list[dict[str, Any]] = []
    if entity.key == "party":
        ids = [cid for (cid,) in db.query(CmContactAccount.contact_id).filter(CmContactAccount.party_id == obj.id)]
        groups = [
            ("contact", db.query(CmContact).filter(CmContact.id.in_(ids or [0])).order_by(CmContact.id).all()),
            ("billing_profile", db.query(CmBillingProfile).filter(CmBillingProfile.tenant_id == tenant_id, CmBillingProfile.party_id == obj.id)
             .order_by(CmBillingProfile.id).all()),
            ("address", db.query(CmAddress).filter(CmAddress.tenant_id == tenant_id, CmAddress.party_id == obj.id).order_by(CmAddress.id).all()),
            ("premise", db.query(CmPremise).filter(CmPremise.tenant_id == tenant_id, CmPremise.party_id == obj.id).order_by(CmPremise.id).all()),
            ("party", [db.get(Party, d.party_id) for d in db.query(CmAccountDetail).filter(
                CmAccountDetail.tenant_id == tenant_id, CmAccountDetail.parent_party_id == obj.id).order_by(CmAccountDetail.id)]),
        ]
    elif entity.key == "contact":
        ids = [pid for (pid,) in db.query(CmContactAccount.party_id).filter(CmContactAccount.contact_id == obj.id)]
        groups = [("party", db.query(Party).filter(Party.id.in_(ids or [0])).order_by(Party.id).all())]
    else:
        party = db.get(Party, obj.party_id) if getattr(obj, "party_id", None) else None
        groups = [("party", [party] if party is not None else [])]
    for kind, items in groups:
        e = ENTITIES[kind]
        for item in items:
            if item is not None:
                rows.append({"entity_type": kind, "entity_label": e.label, "id": item.id, "title": e.title(item),
                             "subtitle": e.subtitle(db, item)})
    return rows


def history(db: Session, tenant_id: int, entity_type: str, record_id: int, limit: int = 50) -> list[dict[str, Any]]:
    rows = (db.query(MasterDataChange).filter(MasterDataChange.tenant_id == tenant_id, MasterDataChange.entity_type == entity_type,
                                              MasterDataChange.entity_id == record_id)
            .order_by(MasterDataChange.id.desc()).limit(limit).all())
    users = {u.id: u.name for u in db.query(User).filter(User.id.in_({r.user_id for r in rows if r.user_id} or {0}))}
    return [{"id": r.id, "at": r.created_at, "by": users.get(r.user_id, ""), "reason": r.reason,
             "changes": json.loads(r.changes_json or "{}")} for r in rows]


def view(db: Session, tenant_id: int, entity_type: str, record_id: int) -> dict[str, Any]:
    entity = entity_of(entity_type)
    obj = record_of(db, tenant_id, entity, record_id)
    fields = _fields(db, tenant_id, entity, obj)
    values = _values(db, tenant_id, entity, obj, fields)
    sections: dict[str, list[dict[str, Any]]] = {}
    from app import system_fields

    for f in fields:
        locked = f.readonly or (f.store != "custom" and system_fields.is_system(f.key))
        sections.setdefault(f.section, []).append({
            "key": f.key, "label": f.label, "type": f.type, "required": f.required and not locked, "readonly": locked, "help": f.help,
            "options": [{"value": o, "label": f.labels.get(o, o)} for o in (f.options or [])] if f.type == "picklist" else None,
            "value": values[f.key], "display": _shown(f, values[f.key], db),
        })
    # the record's system fields - for viewing only, whoever looks
    system = []
    for key, label in (("brt_id", "BRT ID"), ("id", "Record no."), ("created_at", "Created"), ("updated_at", "Last changed")):
        if key in entity.model.__table__.columns:
            value = getattr(obj, key, None)
            shown = value.isoformat(sep=" ", timespec="minutes") if hasattr(value, "isoformat") else ("" if value is None else str(value))
            system.append({"key": key, "label": label, "type": "text", "required": False, "readonly": True, "system": True,
                           "help": "Kept by the platform - shown, never edited", "options": None, "value": shown, "display": shown})
    out = {"entity_type": entity.key, "entity_label": entity.label, "id": obj.id, "brt_id": getattr(obj, "brt_id", None),
           "title": entity.title(obj), "subtitle": entity.subtitle(db, obj),
           "sections": [{"title": t, "fields": fs} for t, fs in sections.items()] + ([{"title": "System", "fields": system}] if system else []),
           "related": related(db, tenant_id, entity, obj), "history": history(db, tenant_id, entity.key, obj.id)}
    if entity.key == "party":
        from app.crm_core import lifecycle_service

        out["state"] = lifecycle_service.effective_state(db, tenant_id, "party", obj,
                                                         lifecycle_service.get_meta(db, tenant_id, "party", obj.id, create=False))
    return out


def search(db: Session, tenant_id: int, entity_type: str, q: str = "", limit: int = 50) -> list[dict[str, Any]]:
    entity = entity_of(entity_type)
    m = entity.model
    query = db.query(m).filter(m.tenant_id == tenant_id)
    text = (q or "").strip()
    if text:
        like = f"%{text}%"
        conds = [getattr(m, c).ilike(like) for c in entity.search]
        if text.isdigit():
            conds.append(m.id == int(text))
        query = query.filter(or_(*conds))
    rows = query.order_by(m.id.desc()).limit(max(1, min(limit, 200))).all()
    return [{"entity_type": entity.key, "id": r.id, "brt_id": getattr(r, "brt_id", None), "title": entity.title(r),
             "subtitle": entity.subtitle(db, r)} for r in rows]


# ---------------------------------------------------------------- changing


def _blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def _cast(entity: Entity, f: F, raw: Any) -> Any:
    """The value as the record keeps it - or ValueError naming the field."""
    from app.crm_core.comm_service import _bool

    if f.type == "boolean":
        return _bool(raw)
    if _blank(raw):
        if f.required:
            raise ValueError(f"{f.label} can't be blank")
        return None
    if f.type == "integer":
        try:
            return int(float(str(raw).strip()))
        except ValueError:
            raise ValueError(f"{f.label} must be a whole number, got '{raw}'") from None
    if f.type == "number":
        try:
            return float(str(raw).replace(",", "").strip())
        except ValueError:
            raise ValueError(f"{f.label} must be a number, got '{raw}'") from None
    if f.type == "party":
        try:
            return int(raw)
        except (TypeError, ValueError):
            raise ValueError(f"{f.label}: pick an account") from None
    text = str(raw).strip()
    if f.type == "picklist" and f.options is not None and f.store != "custom":
        match = next((o for o in f.options if o.lower() == text.lower() or f.labels.get(o, "").lower() == text.lower()), None)
        if match is None:
            raise ValueError(f"{f.label} must be one of: {', '.join(f.labels.get(o, o) for o in f.options)}")
        text = match
    if f.store == "col":
        col = entity.model.__table__.c.get(f.key)
        length = getattr(getattr(col, "type", None), "length", None)
        if length and len(text) > length:
            raise ValueError(f"{f.label} can be at most {length} characters")
    return text


def _formats(changes: dict[str, Any], fields: dict[str, F], context: dict[str, Any], segment: str | None) -> None:
    from app.crm_core import contact_format

    given = {k: v for k, v in changes.items() if not _blank(v) and fields[k].type not in ("boolean", "integer", "number", "picklist", "party")}
    if given:
        contact_format.clean(given, labels={k: fields[k].label for k in given}, context=context, segment=segment)


def _apply_party(db: Session, tenant_id: int, party: Party, changes: dict[str, Any], fields: dict[str, F]) -> None:
    from app.crm_core import comm_service, page_service, record_service

    profile_keys = {k: v for k, v in changes.items() if fields[k].store == "profile"}
    detail_keys = {k: v for k, v in changes.items() if fields[k].store == "detail"}
    rest = {k: v for k, v in changes.items() if k not in profile_keys and k not in detail_keys}

    # a page's mandatory fields stay filled (a B2C customer keeps its mobile number and ID proof)
    segment = page_service.segment_of(rest.get("segment")) or (party.profile.segment if party.profile is not None else None)
    shown = page_service.page(db, tenant_id, "party", segment)
    mandatory = {p["key"] for s in shown["layout"]["sections"] for p in s["fields"] if p.get("mandatory") and not p.get("hidden")}
    for k, v in changes.items():
        if k in mandatory and _blank(v) and fields[k].type != "boolean":
            whose = f" for a {segment} customer" if segment else ""
            raise ValueError(f"{fields[k].label} is mandatory{whose} - it can't be blank")

    if rest:
        # name, email, phone, prospect type and every page field: the same checks as anywhere else a party is saved
        # (formats, a prospect type change against the new page and the orders it already has) - whatever its state
        record_service.update_fields(db, tenant_id, "party", party, rest, enforce_editable=False)
    if profile_keys:
        if "price_list_id" in profile_keys and profile_keys["price_list_id"] is not None:
            profile_keys["price_list_id"] = int(profile_keys["price_list_id"])  # one of the picklist's - checked by _cast
        profile = party.profile
        if profile is None:
            profile = PartyProfile(party_id=party.id)
            db.add(profile)
            party.profile = profile
        for k, v in profile_keys.items():
            setattr(profile, k, v)
    if detail_keys:
        place = {k: detail_keys.pop(k) for k in ("account_class", "parent_party_id") if k in detail_keys}
        if place:
            # a move in the hierarchy: its rules (which class sits under which, no loops, depth) - comm_service.set_hierarchy
            e: dict[str, Any] = {"party_id": party.id}
            if "account_class" in place:
                e["account_class"] = place["account_class"] or "customer"
            if "parent_party_id" in place:
                if place["parent_party_id"] is None:
                    e["detach"] = True
                else:
                    e["parent_id"] = place["parent_party_id"]
            comm_service.set_hierarchy(db, tenant_id, e)
        detail = comm_service.account_detail(db, tenant_id, party)
        if "primary_contact_id" in detail_keys:
            cid = detail_keys.pop("primary_contact_id")
            links = db.query(CmContactAccount).filter(CmContactAccount.party_id == party.id).all()
            if cid is not None and int(cid) not in {link.contact_id for link in links}:
                raise ValueError("The primary contact must be one of the account's contacts")
            for link in links:
                link.is_primary = cid is not None and link.contact_id == int(cid)
            detail.primary_contact_id = int(cid) if cid is not None else None
        for k, v in detail_keys.items():
            setattr(detail, k, "" if v is None and k not in ("good_standing", "partner", "lock_assignment") else v)
        if "good_standing" in detail_keys and detail.good_standing:
            detail.block_reason = ""
        if detail_keys.get("good_standing") is False and not detail.block_reason:
            raise ValueError("Say why the account is blocked (Block reason)")


def _apply_billing_profile(db: Session, tenant_id: int, p: CmBillingProfile, changes: dict[str, Any]) -> None:
    """Through comm_service.save_billing_profile - the billing system's rules (one frequency per account, a card
    method needs its last four digits, bills by email need an email...) and the sync to it."""
    from app.crm_core import comm_service

    if changes.get("is_primary") is False and p.is_primary:
        raise ValueError("Make another profile the primary one instead - an account always has one")
    direct = ("name", "email", "address", "card_brand", "card_last4", "bank_last4", "blocked_reason", "card_blocked")
    e: dict[str, Any] = {"party_id": p.party_id, "billing_profile_id": p.id}
    for k, v in changes.items():
        if k in ("card_last4", "bank_last4") and not _blank(v):
            e[k] = v  # checked to be 4 digits - and never a whole number
        elif k in direct:
            setattr(p, k, "" if v is None else v)
        elif k == "is_primary":
            e["primary"] = bool(v)
        elif v is not None:
            e[k] = v
    if "bill_day" in changes and changes["bill_day"] is not None and not 1 <= changes["bill_day"] <= 28:
        raise ValueError("Bill day must be between 1 and 28")
    if "payment_terms_days" in changes and changes["payment_terms_days"] is not None and not 1 <= changes["payment_terms_days"] <= 90:
        raise ValueError("Payment terms must be between 1 and 90 days")
    comm_service.save_billing_profile(db, tenant_id, e)


def _apply_plain(db: Session, tenant_id: int, entity: Entity, obj, changes: dict[str, Any], fields: dict[str, F]) -> None:
    context = {"country": changes.get("country", getattr(obj, "country", None))}
    _formats(changes, fields, context, None)
    for k, v in changes.items():
        numeric = fields[k].type in ("integer", "number")
        if numeric and v is None:
            v = 0  # these columns always hold a number
        if numeric and v < 0:
            raise ValueError(f"{fields[k].label} can't be negative")
        if k in ("buildings", "floors") and v < 1:
            raise ValueError(f"{fields[k].label} must be at least 1")
        setattr(obj, k, "" if v is None else v)
    if entity.key == "contact" and "email" in changes and changes["email"]:
        obj.email = changes["email"].lower()
    if entity.key == "address":
        if {"house_number", "street", "unit", "city", "region", "postal_code", "country", "raw"} & set(changes):
            obj.validated, obj.validated_at, obj.standard_form = False, None, ""  # it isn't the address that was validated any more
        if changes.get("is_primary"):
            for other in db.query(CmAddress).filter(CmAddress.tenant_id == tenant_id, CmAddress.party_id == obj.party_id,
                                                    CmAddress.kind == obj.kind, CmAddress.id != obj.id):
                other.is_primary = False


def update(db: Session, tenant_id: int, user: User | None, entity_type: str, record_id: int, given: dict[str, Any],
           reason: str = "") -> dict[str, Any]:
    """Change any of the record's values. Raises ValueError (nothing is kept) when a value is wrong or nothing changes."""
    entity = entity_of(entity_type)
    obj = record_of(db, tenant_id, entity, record_id)
    fields = {f.key: f for f in _fields(db, tenant_id, entity, obj)}
    before = _values(db, tenant_id, entity, obj, list(fields.values()))
    from app import system_fields

    # the record's ids, BRT ID and timestamps are shown, never edited - administrators included
    system_fields.refuse([k for k in given if k not in fields or fields[k].store != "custom"], entity.label.lower())
    unknown = [k for k in given if k not in fields]
    if unknown:
        raise ValueError(f"{entity.label} has no field {', '.join(unknown)}")
    locked = [fields[k].label for k in given if fields[k].readonly and given[k] != before.get(k)]
    if locked:
        raise ValueError(f"{', '.join(locked)} {'is' if len(locked) == 1 else 'are'} kept by the system and can't be typed in")
    changes: dict[str, Any] = {}
    for k, raw in given.items():
        if fields[k].readonly:
            continue
        value = _cast(entity, fields[k], raw)
        old = before.get(k)
        if fields[k].type in ("party",) or k in ("price_list_id", "primary_contact_id"):
            same = (str(value) if value is not None else None) == old
        elif fields[k].type == "boolean":
            same = bool(value) == bool(old)
        else:
            same = (value if not _blank(value) else None) == (old if not _blank(old) else None)
        if not same:
            changes[k] = value
    if not changes:
        raise ValueError("Nothing changed")

    with db.begin_nested():  # every value or none
        if entity.key != "party":  # a party's own fields go with the rest of the party (its page's checks)
            from app.crm_core import custom_field_service

            for k in [k for k in changes if fields[k].store == "custom"]:
                defn = custom_field_service.definition_by_key(db, tenant_id, entity.key, k)
                custom_field_service.set_value(db, tenant_id, entity.key, obj.id, defn, changes.pop(k))
        if not changes:
            pass
        elif entity.key == "party":
            _apply_party(db, tenant_id, obj, changes, fields)
        elif entity.key == "billing_profile":
            _formats({k: v for k, v in changes.items() if k == "email"}, fields, {}, None)
            _apply_billing_profile(db, tenant_id, obj, changes)
        else:
            _apply_plain(db, tenant_id, entity, obj, changes, fields)
        db.flush()

    db.expire(obj)
    after_fields = _fields(db, tenant_id, entity, obj)  # a new contact list, a new class...
    after = _values(db, tenant_id, entity, obj, after_fields)
    diff = {}
    for f in after_fields:
        if f.key in before and (before[f.key] if not _blank(before[f.key]) else None) != (after[f.key] if not _blank(after[f.key]) else None):
            diff[f.key] = {"label": f.label, "from": _shown(fields.get(f.key, f), before[f.key], db), "to": _shown(f, after[f.key], db)}
    if diff:
        db.add(MasterDataChange(tenant_id=tenant_id, entity_type=entity.key, entity_id=obj.id, user_id=user.id if user else None,
                                changes_json=json.dumps(diff, default=str), reason=str(reason or "").strip()[:300]))
    db.flush()
    return {"changed": diff, "record": view(db, tenant_id, entity.key, obj.id)}


def kinds() -> list[dict[str, str]]:
    return [{"key": e.key, "label": e.label} for e in ENTITIES.values()]
