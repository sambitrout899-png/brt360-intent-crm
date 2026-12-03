"""Page Designer (crm_core/page_service.py): the pages records are shown and
entered with, their fields (standard + custom), and their validation rules.

Anyone signed in reads a page's form and checks values against it; designing
pages, fields and rules is for administrators.
"""

from __future__ import annotations

from typing import Any

import json
import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_roles
from app.crm_core import lifecycle_service, page_service
from app.db import get_db
from app.models.auth import User, UserRole
from app.models.custom_fields import CUSTOM_FIELD_DATA_TYPES, JOINED, CustomFieldDefinition
from app.models.flows import FlowDefinition
from app.models.pages import ValidationRule
from app.tenancy import get_current_tenant_id
from app.licensing import entity_available, require_entity, flow_available

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/pages", tags=["pages"], dependencies=[Depends(get_current_user)])
admin_router = APIRouter(prefix="/api/admin/pages", tags=["admin-pages"], dependencies=[Depends(require_roles(UserRole.admin))])


def _entity(raw: str) -> str:
    """Built-in or a tenant's own record type (x_<key>) - adding a field checks the custom type exists."""
    try:
        return page_service.entity_type_of(raw)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


def _module(entity_type: str) -> str:
    """The licence a page of this entity needs."""
    if entity_type == "training_program":
        return "training_management"
    return "custom_development" if page_service._is_custom(entity_type) else "telecom_crm"


def _segment(raw: str | None) -> str | None:
    return page_service.segment_of(raw) if raw else None


def _bad(exc: ValueError) -> HTTPException:
    return HTTPException(400, str(exc))


# ---------------------------------------------------------------- runtime


class ValuesIn(BaseModel):
    values: dict[str, Any] = {}
    page_key: str | None = None
    partial: bool = False


@router.get("/{entity}/form")
def form(entity: str, segment: str | None = None, page_key: str | None = None, record_id: int | None = None,
         party_id: int | None = None, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
         user: User = Depends(get_current_user)) -> dict[str, Any]:
    """party_id: the segment is that prospect's (a lead's page follows its prospect).
    A page the tenant gave to one of the user's roles wins over the default."""
    from app.crm_core import access_service

    role_ids = {r.id for r in access_service.user_roles(db, user)}
    entity_type = _entity(entity)
    from app.licensing import require_module
    require_module(db, tenant_id, _module(entity_type))
    values: dict[str, Any] = {}
    if party_id and not segment:
        from app.crm_core import process_service
        from app.models.crm import Party

        party = db.get(Party, party_id)
        if party is not None and party.tenant_id == tenant_id:
            segment = process_service.party_segment(party)
    if record_id and entity_type == "training_program":
        raise HTTPException(400, "Use the training workspace to read training records")
    if record_id:
        lifecycle = page_service._is_custom(entity_type) or entity_type in lifecycle_service.ENTITY_MODELS
        obj = (lifecycle_service.get_record(db, tenant_id, entity_type, record_id) if lifecycle
               else page_service.page_records.get_record(db, tenant_id, entity_type, record_id))
        if obj is None:
            raise HTTPException(404, "Record not found")
        values = page_service.record_values(db, tenant_id, entity_type, obj)
        values["brt_id"] = getattr(obj, "brt_id", None)
        if lifecycle:
            from app.orchestration.process_journey import record_segment
            segment = record_segment(obj)
    return page_service.form(db, tenant_id, entity_type, _segment(segment), page_key, values, role_ids)


@router.post("/{entity}/validate")
def validate(entity: str, payload: ValuesIn, segment: str | None = None, db: Session = Depends(get_db),
             tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    """Checks values against the page - mandatory fields, types and simple
    rules (flow rules run when the record is actually saved)."""
    entity_type = _entity(entity)
    from app.licensing import require_module
    require_module(db, tenant_id, _module(entity_type))
    errors = page_service.validate(db, tenant_id, entity_type, _segment(segment or payload.values.get("segment")), payload.values,
                                   payload.page_key, partial=payload.partial)
    return {"ok": not errors, "errors": errors}


@router.get("/{entity}/{record_id}/related")
def related_records(entity: str, record_id: int, relation: str, columns: str = "", limit: int = Query(10, ge=1, le=50),
                    db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict[str, Any]:
    """A related-records list on a record's page (a customer's orders, a site's surveys) - only what the user may see."""
    from app.crm_core import access_service, page_er

    entity_type = _entity(entity)
    access = access_service.resolve(db, user)
    require_entity(db, access.tenant_id, entity_type)
    try:
        if not access_service.can_see(db, access, entity_type, record_id):
            raise HTTPException(404, "Record not found")
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001 - a record type without visibility rules
        pass
    try:
        return page_er.related_rows(db, access, entity_type, record_id, relation, [c for c in columns.split(",") if c], limit)
    except ValueError as exc:
        raise _bad(exc)


@router.get("/offerings")
def offerings(segment: str | None = None, party_id: int | None = None, db: Session = Depends(get_db),
              tenant_id: int = Depends(get_current_tenant_id)) -> list[str]:
    """Products sold to a segment (or to a prospect's segment)."""
    from app.crm_core import process_service
    from app.models.crm import Party

    if party_id:
        party = db.get(Party, party_id)
        if party is not None and party.tenant_id == tenant_id:
            segment = process_service.party_segment(party) or segment
    return page_service.offerings_for_segment(db, tenant_id, _segment(segment))


@router.get("/lead/{lead_id}/products")
def lead_products(lead_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> list[dict[str, Any]]:
    from app.models.crm import Lead
    from app.models.pages import LeadProduct

    lead = db.get(Lead, lead_id)
    if lead is None or lead.tenant_id != tenant_id:
        raise HTTPException(404, "Lead not found")
    rows = db.query(LeadProduct).filter(LeadProduct.lead_id == lead_id).order_by(LeadProduct.position, LeadProduct.id)
    return [{"offering_name": r.offering_name, "quantity": r.quantity, "notes": r.notes, "brt_id": r.brt_id} for r in rows]


# ---------------------------------------------------------------- design: pages


class LayoutIn(BaseModel):
    layout: dict[str, Any]
    name: str | None = Field(default=None, max_length=150)
    description: str | None = None


class NewPageIn(BaseModel):
    entity_type: str
    segment: str | None = None
    name: str = Field(min_length=1, max_length=150)
    description: str = ""
    instruction: str = ""  # optional: what the AI should put on it


class InstructionIn(BaseModel):
    instruction: str = Field(min_length=1, max_length=4000)
    page_key: str | None = None


class OpsIn(BaseModel):
    ops: list[dict[str, Any]]
    page_key: str | None = None


@admin_router.get("")
def list_pages(db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    page_service.seed_defaults(db, tenant_id)  # tenants made before the Page Designer get the standard fields on first visit
    db.commit()
    from app.intent_engine import intent_registry
    from app.crm_core import custom_record_service
    from app.models.org import AppRole

    entries = intent_registry.all_intents(db, tenant_id)
    return {
        "pages": page_service.pages(db, tenant_id),
        "entities": [{"key": k, "label": v} for k, v in page_service.ENTITIES.items() if entity_available(db, tenant_id, k)] + [
            {"key": rt.entity_type, "label": rt.label} for rt in custom_record_service.list_types(db, tenant_id)
            if entity_available(db, tenant_id, rt.entity_type)],
        "data_types": list(CUSTOM_FIELD_DATA_TYPES),
        # what a lookup field can point to - the built-in records and the tenant's own types
        "lookup_targets": custom_record_service.entity_options(db, tenant_id),
        "segments": list(page_service.SEGMENTS) if entity_available(db, tenant_id, "party") else [],
        # what buttons and page events can run, and who pages can be given to
        "runnable": [{"code": e["code"], "label": e["label"], "flow": e["code"].startswith("FLOW-"), "target": e.get("target")}
                     for e in entries if e.get("is_active", True)],
        # per record type: the intents that act on it - its action bar's buttons (which a page can hide) and the
        # first choices for a page button
        "actions": {k: page_service.page_records.standard_actions(db, tenant_id, k, entries)
                    for k in page_service.ENTITIES if k in page_service.page_records.RECORDS and entity_available(db, tenant_id, k)},
        "roles": [{"id": r.id, "name": r.name} for r in db.query(AppRole).filter(AppRole.tenant_id == tenant_id).order_by(AppRole.name)],
        "events": list(page_service.PAGE_EVENTS),
    }


@admin_router.get("/catalog/{entity}")
def field_catalog(entity: str, segment: str | None = None, db: Session = Depends(get_db),
                  tenant_id: int = Depends(get_current_tenant_id)) -> list[dict[str, Any]]:
    require_entity(db, tenant_id, _entity(entity))
    return page_service.catalog(db, tenant_id, _entity(entity), _segment(segment), include_inactive=True)


def _page_parts(db: Session, tenant_id: int, page_key: str) -> tuple[str, str | None]:
    found = next((p for p in page_service.pages(db, tenant_id) if p["page_key"] == page_key), None)
    if found is None:
        raise HTTPException(404, "Page not found")
    return found["entity_type"], found["segment"]


@admin_router.put("/{page_key}")
def save_page(page_key: str, payload: LayoutIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    entity_type, segment = _page_parts(db, tenant_id, page_key)
    try:
        out = page_service.save_page(db, tenant_id, entity_type, segment, payload.layout, page_key, payload.name, payload.description)
    except ValueError as exc:
        raise _bad(exc)
    db.commit()
    return out


class CopyIn(BaseModel):
    name: str = Field(min_length=1, max_length=150)


class ActiveIn(BaseModel):
    is_active: bool


@admin_router.post("/{page_key}/copy")
def copy_page(page_key: str, payload: CopyIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    """A new page of this tenant's own, starting as a copy - switched off until activated."""
    _page_parts(db, tenant_id, page_key)
    try:
        out = page_service.copy_page(db, tenant_id, page_key, payload.name)
    except ValueError as exc:
        raise _bad(exc)
    db.commit()
    return out


@admin_router.patch("/{page_key}/active")
def set_page_active(page_key: str, payload: ActiveIn, db: Session = Depends(get_db),
                    tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    _page_parts(db, tenant_id, page_key)
    try:
        out = page_service.set_active(db, tenant_id, page_key, payload.is_active)
    except ValueError as exc:
        raise _bad(exc)
    db.commit()
    return out


@admin_router.delete("/{page_key}", status_code=204)
def reset_page(page_key: str, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> None:
    """A segment page goes back to its default; a page of the tenant's own is removed."""
    _page_parts(db, tenant_id, page_key)
    page_service.reset_page(db, tenant_id, page_key)
    db.commit()


@admin_router.post("")
def new_page(payload: NewPageIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    entity_type = _entity(payload.entity_type)
    require_entity(db, tenant_id, entity_type)
    segment = _segment(payload.segment)
    try:
        out = page_service.new_page(db, tenant_id, entity_type, segment, payload.name, payload.description)
        if payload.instruction.strip():
            plan = page_service.plan_page(db, tenant_id, entity_type, segment, payload.instruction)
            out = page_service.apply_page_ops(db, tenant_id, entity_type, segment, plan["ops"], out["page_key"])
    except ValueError as exc:
        raise _bad(exc)
    db.commit()
    return out


@admin_router.post("/{page_key}/plan")
def plan(page_key: str, payload: InstructionIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    """What the AI would change on the page - nothing is saved."""
    entity_type, segment = _page_parts(db, tenant_id, page_key)
    return page_service.plan_page(db, tenant_id, entity_type, segment, payload.instruction, page_key)


@admin_router.post("/{page_key}/apply")
def apply(page_key: str, payload: OpsIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    entity_type, segment = _page_parts(db, tenant_id, page_key)
    try:
        out = page_service.apply_page_ops(db, tenant_id, entity_type, segment, payload.ops, page_key)
    except ValueError as exc:
        db.rollback()
        raise _bad(exc)
    db.commit()
    return out


# ---------------------------------------------------------------- design: draft, publish, versions (crm_core/page_versions.py)


class DraftIn(BaseModel):
    layout: dict[str, Any]
    name: str | None = Field(default=None, max_length=150)
    description: str | None = Field(default=None, max_length=4000)
    is_active: bool | None = None


class PublishIn(BaseModel):
    note: str = Field(default="", max_length=300)


def _versions():
    from app.crm_core import page_versions

    return page_versions


def _lock(db: Session, tenant_id: int, page_key: str) -> dict[str, Any] | None:
    """Who holds the page in a change-control workspace (None = free)."""
    from app import capabilities
    from app.models.pages import PageLayout

    row = db.query(PageLayout.id).filter(PageLayout.tenant_id == tenant_id, PageLayout.page_key == page_key).first()
    if row is None:
        return None
    lock = capabilities.service("change.lock_of")(db, tenant_id, "page", str(row[0]))
    if lock is None:
        return None
    holder = db.get(User, lock.user_id) if lock.user_id else None
    return {"workspace_id": lock.workspace_id, "user": holder.name if holder else None, "user_id": lock.user_id}


@admin_router.get("/{page_key}/draft")
def get_draft(page_key: str, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    """The page as the designer edits it - the draft, else the live page - with its versions and who holds it."""
    _page_parts(db, tenant_id, page_key)
    return {**_versions().draft(db, tenant_id, page_key), "lock": _lock(db, tenant_id, page_key)}


@admin_router.put("/{page_key}/draft")
def put_draft(page_key: str, payload: DraftIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
              user: User = Depends(get_current_user)) -> dict[str, Any]:
    """Save the designer's work - users still get the published page."""
    _page_parts(db, tenant_id, page_key)
    try:
        out = _versions().save_draft(db, tenant_id, page_key, payload.layout, user.id, payload.name, payload.description, payload.is_active)
    except ValueError as exc:
        db.rollback()
        raise _bad(exc)
    db.commit()
    return {**out, "lock": _lock(db, tenant_id, page_key)}


@admin_router.delete("/{page_key}/draft")
def delete_draft(page_key: str, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    _page_parts(db, tenant_id, page_key)
    out = _versions().discard(db, tenant_id, page_key)
    db.commit()
    return out


@admin_router.post("/{page_key}/publish")
def publish(page_key: str, payload: PublishIn, x_brt_workspace: int | None = Header(default=None), db: Session = Depends(get_db),
            tenant_id: int = Depends(get_current_tenant_id), user: User = Depends(get_current_user)) -> dict[str, Any]:
    """The draft goes live (a new published version) - or, working in a change-control workspace, into the workspace:
    it goes live with the workspace's release."""
    from app import capabilities
    from app.models.pages import PageLayout

    entity_type, segment = _page_parts(db, tenant_id, page_key)
    versions = _versions()
    try:
        workspace = capabilities.service("change.working")(db, tenant_id, user, x_brt_workspace)
    except (LookupError, ValueError) as exc:
        raise HTTPException(409, str(exc))
    state = versions.draft(db, tenant_id, page_key)
    if state["draft"] is None:
        raise HTTPException(400, "There is nothing to publish - the page has no draft (change it first)")
    row = db.query(PageLayout).filter(PageLayout.tenant_id == tenant_id, PageLayout.page_key == page_key).first()
    try:
        if row is not None:
            capabilities.service("change.check_free")(db, tenant_id, "page", str(row.id), user, workspace, f"The page “{state['page']['name']}”")
        if workspace is None:
            out = versions.publish(db, tenant_id, page_key, payload.note, user.id)
            db.commit()
            return {**out, "target": "live"}
        # into the workspace: the page row must exist (its id is the change-control key) - created as it is live today
        if row is None:
            page_service.save_page(db, tenant_id, entity_type, segment, state["page"]["layout"], page_key, state["page"]["name"])
            row = db.query(PageLayout).filter(PageLayout.tenant_id == tenant_id, PageLayout.page_key == page_key).first()
        d = state["draft"]
        clean = page_service._clean_layout(db, tenant_id, entity_type, segment, d["layout"])
        snap = {"page_key": page_key, "entity_type": entity_type, "segment": segment, "name": d["name"], "description": d.get("description") or "",
                "layout_json": json.dumps(clean), "is_default": row.is_default, "is_active": d["is_active"]}
        capabilities.service("change.save")(db, tenant_id, user, workspace, "page", str(row.id), snap, d["name"])
        versions.discard(db, tenant_id, page_key)
        db.commit()
        return {"target": "workspace", "workspace_id": workspace.id, "state": versions.draft(db, tenant_id, page_key)}
    except ValueError as exc:
        db.rollback()
        raise HTTPException(409 if "locked" in str(exc) else 400, str(exc))


@admin_router.get("/{page_key}/versions")
def list_versions(page_key: str, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> list[dict[str, Any]]:
    _page_parts(db, tenant_id, page_key)
    return _versions().versions(db, tenant_id, page_key)


@admin_router.get("/{page_key}/versions/{number}")
def one_version(page_key: str, number: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    _page_parts(db, tenant_id, page_key)
    try:
        return _versions().version_out(_versions().get_version(db, tenant_id, page_key, number), with_layout=True)
    except LookupError as exc:
        raise HTTPException(404, str(exc))


@admin_router.post("/{page_key}/versions/{number}/restore")
def restore_version(page_key: str, number: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
                    user: User = Depends(get_current_user)) -> dict[str, Any]:
    """A version back in the draft - publish it to make it live again (a rollback)."""
    _page_parts(db, tenant_id, page_key)
    try:
        out = _versions().restore(db, tenant_id, page_key, number, user.id)
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        db.rollback()
        raise _bad(exc)
    db.commit()
    return out


@admin_router.get("/{page_key}/diff")
def compare(page_key: str, before: str = "live", after: str = "draft", db: Session = Depends(get_db),
            tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    """What differs between two of: live, draft, a version number."""
    _page_parts(db, tenant_id, page_key)
    if not all(x in ("live", "draft") or x.isdigit() for x in (before, after)):
        raise HTTPException(400, "Compare live, draft or a version number")
    try:
        return _versions().diff(db, tenant_id, page_key, before, after)
    except LookupError as exc:
        raise HTTPException(404, str(exc))


# ---------------------------------------------------------------- design: the ER model (crm_core/page_er.py)


@admin_router.get("/er")
def er_model(entity_type: str, depth: int = Query(2, ge=1, le=4), db: Session = Depends(get_db),
             tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    """The record and its relationships - parents (what it can join), children and links (what it can list)."""
    from app.crm_core import page_er

    try:
        entity = page_service.entity_type_of(entity_type, db, tenant_id)
        require_entity(db, tenant_id, entity)
        return page_er.er(db, tenant_id, entity, depth)
    except ValueError as exc:
        raise _bad(exc)


@admin_router.get("/relations")
def relations(entity_type: str, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> list[dict[str, Any]]:
    from app.crm_core import page_er

    try:
        entity = page_service.entity_type_of(entity_type, db, tenant_id)
    except ValueError as exc:
        raise _bad(exc)
    require_entity(db, tenant_id, entity)
    return page_er.relations(db, tenant_id, entity)


# ---------------------------------------------------------------- design: the assistant (runs as INT-103 on the draft)


class AssistIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation: list[dict[str, str]] = Field(default=[], max_length=20)
    layout: dict[str, Any] | None = None  # the designer's unsaved layout, when it has one


class AssistApplyIn(BaseModel):
    ops: list[dict[str, Any]] = Field(min_length=1, max_length=60)
    message: str = Field(default="", max_length=4000)


@admin_router.post("/{page_key}/assist/plan")
def assist_plan(page_key: str, payload: AssistIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    """What the assistant would change on the draft - nothing is saved."""
    entity_type, segment = _page_parts(db, tenant_id, page_key)
    state = _versions().draft(db, tenant_id, page_key)
    layout = (state["draft"] or state["page"])["layout"]
    if payload.layout and isinstance(payload.layout.get("sections"), list):
        try:  # the designer's unsaved layout, cleaned like a saved one
            layout = page_service._clean_layout(db, tenant_id, entity_type, segment, payload.layout)
        except (ValueError, TypeError, KeyError, AttributeError):
            pass
    try:
        return page_service.plan_page(db, tenant_id, entity_type, segment, payload.message, page_key, layout, payload.conversation)
    except ValueError as exc:
        raise _bad(exc)
    except Exception:  # noqa: BLE001 - the assistant answers, it never fails the studio
        logger.exception("Page assistant plan failed for %s", page_key)
        raise HTTPException(400, "I couldn't work that out - try saying it another way, one change at a time.")


@admin_router.post("/{page_key}/assist/apply")
def assist_apply(page_key: str, payload: AssistApplyIn, db: Session = Depends(get_db), user: User = Depends(get_current_user),
                 tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    """The reviewed changes, applied to the draft as the intent INT-103 - audited; flows and permissions apply."""
    from app.capabilities import service
    from app.crm_core import access_service

    _page_parts(db, tenant_id, page_key)
    access = access_service.resolve(db, user)
    try:
        out = service("intents.run")(db, user, access, "INT-103", {"page": page_key, "instruction": payload.message or "Page Designer assistant",
                                                                   "ops": payload.ops, "target": "draft"},
                                     payload.message or f"Customize the page {page_key}")
    except (ValueError, PermissionError) as exc:
        db.rollback()
        raise _bad(exc)
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:  # noqa: BLE001 - a bad change is refused, the studio keeps working
        db.rollback()
        logger.exception("Page assistant apply failed for %s", page_key)
        raise HTTPException(400, f"That change couldn't be made ({type(exc).__name__}) - nothing was changed.")
    return {"result": out, "state": {**_versions().draft(db, tenant_id, page_key), "lock": _lock(db, tenant_id, page_key)}}


# ---------------------------------------------------------------- design: fields


class FieldIn(BaseModel):
    entity_type: str
    key: str | None = Field(default=None, max_length=60)
    label: str = Field(min_length=1, max_length=150)
    data_type: str = "text"
    values: list[str] = []
    segment: str | None = None
    section: str | None = None
    help: str | None = None
    # business rules (custom_field_service.coerce checks them on every save)
    max_length: int | None = Field(default=None, ge=1, le=10000)
    char_type: str | None = None
    min_value: float | None = None
    max_value: float | None = None
    # data_type "joined": the links up (["quote_id", "opportunity_id"]) and the field shown from the record they reach
    via: list[str] = Field(default=[], max_length=4)
    source_field: str | None = Field(default=None, max_length=120)


class FieldUpdate(BaseModel):
    label: str | None = Field(default=None, max_length=150)
    values: list[str] | None = None
    section: str | None = None
    help: str | None = None
    segment: str | None = None
    is_active: bool | None = None
    max_length: int | None = Field(default=None, ge=0, le=10000)  # 0 clears it
    char_type: str | None = None  # "" clears it
    min_value: float | None = None
    max_value: float | None = None
    clear_range: bool = False
    # a joined field: change where it comes from (the links up and the field shown)
    via: list[str] | None = Field(default=None, max_length=4)
    source_field: str | None = Field(default=None, max_length=120)


def _field_of(db: Session, tenant_id: int, field_id: int) -> CustomFieldDefinition:
    row = db.get(CustomFieldDefinition, field_id)
    if row is None or row.tenant_id != tenant_id:
        raise HTTPException(404, "Field not found")
    require_entity(db, tenant_id, row.entity_type)
    return row


@admin_router.post("/fields")
def add_field(payload: FieldIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    import re

    try:
        entity_type = page_service.entity_type_of(payload.entity_type, db, tenant_id)
    except ValueError as exc:
        raise _bad(exc)
    require_entity(db, tenant_id, entity_type)
    key = re.sub(r"[^a-z0-9_]", "_", (payload.key or payload.label).lower()).strip("_")[:60]
    if not re.match(r"^[a-z][a-z0-9_]*$", key or ""):
        raise HTTPException(400, "The field name must start with a letter")
    from app import system_fields

    if key in system_fields.NAMES:
        raise HTTPException(400, f"'{key}' is a system field the platform keeps (shown, never edited) - pick another name")
    if payload.data_type == JOINED:
        return _add_joined_field(db, tenant_id, entity_type, key, payload)
    if payload.data_type not in CUSTOM_FIELD_DATA_TYPES:
        raise HTTPException(400, f"Type must be one of: {', '.join(CUSTOM_FIELD_DATA_TYPES)}")
    values = [v.strip() for v in payload.values if v.strip()]
    if payload.data_type == "picklist" and not values:
        raise HTTPException(400, "A picklist needs its values")
    allowed = ",".join(values) if payload.data_type == "picklist" else None
    if payload.data_type == "lookup":
        from app.crm_core import custom_record_service

        try:  # a lookup points to one record of a built-in or custom type
            allowed = custom_record_service.check_target(db, tenant_id, values[0] if values else "")
        except ValueError as exc:
            raise _bad(exc)
    core = set(lifecycle_service.UPDATABLE_CORE_FIELDS.get(entity_type, {})) | {f["key"] for f in page_service.core_specs(db, tenant_id, entity_type)}
    if page_service._is_custom(entity_type):
        from app.crm_core import custom_record_service

        core |= custom_record_service.RESERVED_FIELD_KEYS
    if key in core or db.query(CustomFieldDefinition.id).filter(CustomFieldDefinition.tenant_id == tenant_id,
                                                               CustomFieldDefinition.entity_type == entity_type, CustomFieldDefinition.key == key).first():
        raise HTTPException(400, f"There is already a field '{key}' - pick another name")
    row = CustomFieldDefinition(
        tenant_id=tenant_id, entity_type=entity_type, key=key, label=payload.label, data_type=payload.data_type,
        allowed_values=allowed, required=False, is_system=False,
        segment=_segment(payload.segment), section=(payload.section or "More details")[:60], help_text=payload.help,
        **page_service.field_rules(payload.model_dump(), payload.data_type),
    )
    if row.min_value is not None and row.max_value is not None and row.min_value > row.max_value:
        raise HTTPException(400, "The lowest value is above the highest")
    db.add(row)
    db.commit()
    return page_service._def_out(row)


def _taken_keys(db: Session, tenant_id: int, entity_type: str) -> set[str]:
    core = set(lifecycle_service.UPDATABLE_CORE_FIELDS.get(entity_type, {})) | {f["key"] for f in page_service.core_specs(db, tenant_id, entity_type)}
    if page_service._is_custom(entity_type):
        from app.crm_core import custom_record_service

        core |= custom_record_service.RESERVED_FIELD_KEYS
    return core | {k for (k,) in db.query(CustomFieldDefinition.key).filter(CustomFieldDefinition.tenant_id == tenant_id,
                                                                            CustomFieldDefinition.entity_type == entity_type)}


def _add_joined_field(db: Session, tenant_id: int, entity_type: str, key: str, payload: FieldIn) -> dict[str, Any]:
    """A read-only field shown from the parent or grandparent record (crm_core/joined_fields.py)."""
    import json

    from app.crm_core import joined_fields

    try:
        spec = joined_fields.make_spec(db, tenant_id, entity_type, payload.via, payload.source_field or "")
    except ValueError as exc:
        raise _bad(exc)
    import re

    key = re.sub(r"_+", "_", key)  # "Opportunity: Expected close" -> opportunity_expected_close
    taken = _taken_keys(db, tenant_id, entity_type)
    if key in taken:
        base, n = key[:56], 2
        while f"{base}_{n}" in taken:
            n += 1
        if payload.key:  # a key the admin chose is never changed behind their back
            raise HTTPException(400, f"There is already a field '{key}' - pick another name")
        key = f"{base}_{n}"
    row = CustomFieldDefinition(
        tenant_id=tenant_id, entity_type=entity_type, key=key, label=payload.label or spec["label"], data_type=JOINED,
        allowed_values=json.dumps(spec), required=False, is_system=False, segment=_segment(payload.segment),
        section=(payload.section or "More details")[:60], help_text=payload.help or None,
    )
    db.add(row)
    db.commit()
    return page_service._def_out(row)


@admin_router.get("/joins")
def joinable(entity_type: str, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    """The records a page's record can show fields from - its parent and grandparent through each of its links -
    with their fields, for a new joined field."""
    from app.crm_core import joined_fields

    try:
        entity = page_service.entity_type_of(entity_type, db, tenant_id)
    except ValueError as exc:
        raise _bad(exc)
    require_entity(db, tenant_id, entity)
    return joined_fields.explore(db, tenant_id, entity)


@admin_router.patch("/fields/{field_id}")
def update_field(field_id: int, payload: FieldUpdate, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    row = _field_of(db, tenant_id, field_id)
    if payload.via is not None or payload.source_field is not None:
        if row.data_type != JOINED:
            raise HTTPException(400, "Only a field shown from a related record has a path to change")
        from app.crm_core import joined_fields

        old = joined_fields.spec_of(row)
        try:
            spec = joined_fields.make_spec(db, tenant_id, row.entity_type, payload.via if payload.via is not None else old.get("via") or [],
                                           payload.source_field or old.get("field") or "")
        except ValueError as exc:
            raise _bad(exc)
        if payload.label is None and row.label in (old.get("label"), None, ""):
            row.label = spec["label"]  # a name that was only the old path's name follows the new one
        row.allowed_values = json.dumps(spec)
    if payload.label is not None:
        row.label = payload.label
    if payload.values is not None and row.data_type == "picklist":
        values = [v.strip() for v in payload.values if v.strip()]
        if not values:
            raise HTTPException(400, "A picklist needs its values")
        row.allowed_values = ",".join(values)
    if payload.section is not None:
        row.section = payload.section[:60]
    if payload.help is not None:
        row.help_text = payload.help
    if payload.segment is not None:
        row.segment = _segment(payload.segment)
    if payload.is_active is not None:
        row.is_active = payload.is_active
    if payload.max_length is not None:
        row.max_length = payload.max_length or None
    if payload.char_type is not None:
        from app.crm_core.custom_field_service import CHAR_TYPES

        if payload.char_type and payload.char_type not in CHAR_TYPES:
            raise HTTPException(400, f"Characters must be one of: {', '.join(CHAR_TYPES)}")
        row.char_type = payload.char_type or None
    if payload.clear_range:
        row.min_value = row.max_value = None
    if payload.min_value is not None:
        row.min_value = payload.min_value
    if payload.max_value is not None:
        row.max_value = payload.max_value
    if row.min_value is not None and row.max_value is not None and row.min_value > row.max_value:
        raise HTTPException(400, "The lowest value is above the highest")
    db.commit()
    return page_service._def_out(row)


def _flow_rows(db: Session, tenant_id: int) -> list[Any]:
    """The tenant's flows, for the warning that a deleted field is still mentioned in one (they are never changed)."""
    return list(db.query(FlowDefinition).filter(FlowDefinition.tenant_id == tenant_id))


@admin_router.get("/fields/{field_id}/impact")
def field_impact(field_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    """What deleting the field would do - pages, lists, joined fields, values, rules, flows. Nothing is changed."""
    from app.crm_core import field_removal

    return field_removal.impact(db, tenant_id, _field_of(db, tenant_id, field_id), _flow_rows(db, tenant_id))


@admin_router.delete("/fields/{field_id}")
def delete_field(field_id: int, confirm: bool = False, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
                 user: User = Depends(get_current_user)) -> dict[str, Any]:
    """Deletes a custom field and takes it off every page, list and rule (field_removal). Without confirm=true nothing
    happens - the answer is a 409 with what would be affected, so the admin agrees to it first."""
    from app.crm_core import field_removal

    row = _field_of(db, tenant_id, field_id)
    flows = _flow_rows(db, tenant_id)
    if not confirm:
        raise HTTPException(409, {"message": "Confirm the delete - see what it affects", "impact": field_removal.impact(db, tenant_id, row, flows)})
    try:
        out = field_removal.remove(db, tenant_id, row, getattr(user, "id", None), flows)
    except ValueError as exc:
        db.rollback()
        raise _bad(exc)
    db.commit()
    return out


# ---------------------------------------------------------------- design: validation rules


class RuleIn(BaseModel):
    entity_type: str
    text: str = Field(default="", max_length=2000)
    segment: str | None = None
    name: str | None = Field(default=None, max_length=150)
    message: str = Field(default="", max_length=300)
    flow_id: int | None = None


class CompileIn(BaseModel):
    entity_type: str
    text: str = Field(min_length=1, max_length=2000)
    segment: str | None = None
    values: dict[str, Any] | None = None  # optional sample to test the rule on


@admin_router.get("/rules/all")
def list_rules(entity_type: str | None = None, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    query = db.query(ValidationRule).filter(ValidationRule.tenant_id == tenant_id)
    if entity_type:
        query = query.filter(ValidationRule.entity_type == _entity(entity_type))
    flows = db.query(FlowDefinition).filter(FlowDefinition.tenant_id == tenant_id, FlowDefinition.trigger_type == "validation").order_by(FlowDefinition.name)
    return {
        "rules": [page_service.rule_out(db, tenant_id, r) for r in query.order_by(ValidationRule.id) if entity_available(db, tenant_id, r.entity_type)],
        "flows": [{"id": f.id, "name": f.name, "entity_type": f.entity_type, "is_active": f.is_active} for f in flows if flow_available(db, tenant_id, f)],
        "formats": {k: v[1] for k, v in page_service.FORMATS.items()},
    }


@admin_router.post("/rules/compile")
def compile_rule(payload: CompileIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    """The AI rule compiler: what the sentence becomes - nothing is saved."""
    entity_type = _entity(payload.entity_type)
    require_entity(db, tenant_id, entity_type)
    segment = _segment(payload.segment)
    try:
        out = page_service.compile_rule(db, tenant_id, entity_type, payload.text, segment)
    except ValueError as exc:
        raise _bad(exc)
    if payload.values is not None:
        labels = {f["key"]: f["label"] for f in page_service.catalog(db, tenant_id, entity_type, segment)}
        out["test"] = page_service.evaluate(out["compiled"], payload.values, labels)
    return out


@admin_router.post("/rules")
def add_rule(payload: RuleIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    entity_type = _entity(payload.entity_type)
    require_entity(db, tenant_id, entity_type)
    if not payload.flow_id and not payload.text.strip():
        raise HTTPException(400, "Describe the rule, or pick a flow for a complex one")
    try:
        row = page_service.save_rule(db, tenant_id, entity_type, payload.text, _segment(payload.segment), payload.name, payload.message, payload.flow_id)
    except ValueError as exc:
        db.rollback()
        raise _bad(exc)
    db.commit()
    return page_service.rule_out(db, tenant_id, row)


@admin_router.put("/rules/{rule_id}")
def update_rule(rule_id: int, payload: RuleIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    row = db.get(ValidationRule, rule_id)
    if row is None or row.tenant_id != tenant_id:
        raise HTTPException(404, "Rule not found")
    require_entity(db, tenant_id, row.entity_type)
    try:
        row = page_service.save_rule(db, tenant_id, row.entity_type, payload.text, _segment(payload.segment), payload.name, payload.message,
                                     payload.flow_id, rule_id)
    except ValueError as exc:
        db.rollback()
        raise _bad(exc)
    db.commit()
    return page_service.rule_out(db, tenant_id, row)


@admin_router.patch("/rules/{rule_id}/active")
def toggle_rule(rule_id: int, active: bool, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    row = db.get(ValidationRule, rule_id)
    if row is None or row.tenant_id != tenant_id:
        raise HTTPException(404, "Rule not found")
    require_entity(db, tenant_id, row.entity_type)
    row.is_active = active
    db.commit()
    return page_service.rule_out(db, tenant_id, row)


@admin_router.delete("/rules/{rule_id}", status_code=204)
def delete_rule(rule_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> None:
    row = db.get(ValidationRule, rule_id)
    if row is None or row.tenant_id != tenant_id:
        raise HTTPException(404, "Rule not found")
    require_entity(db, tenant_id, row.entity_type)
    db.delete(row)
    db.commit()
