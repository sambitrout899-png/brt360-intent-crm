"""The CSR desk (crm_core/csr_service.py) - agents and administrators."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import capabilities
from app.access import get_access, require_page
from app.auth import get_current_user, require_roles
from app.crm_core import access_service, csr_service as cs
from app.crm_core.access_service import Access
from app.db import get_db
from app.models.auth import User, UserRole
from app.models.csr import CHANNELS, REASONS, WRAP_CODES
from app.tenancy import get_current_tenant_id

router = APIRouter(prefix="/api/csr", tags=["csr"], dependencies=[Depends(require_roles(UserRole.admin, UserRole.agent)),
                                                               Depends(require_page("csr"))])


def _bad(exc: Exception) -> HTTPException:
    return HTTPException(404 if "not found" in str(exc) else 400, str(exc))


class StartIn(BaseModel):
    party_id: int
    channel: str = "phone"
    reason: str = "general"
    caller_name: str = Field(default="", max_length=200)


class VerifyIn(BaseModel):
    method: str
    verification_id: int | None = None
    note: str = Field(default="", max_length=300)


class ActionIn(BaseModel):
    code: str
    label: str = Field(default="", max_length=100)  # which of the code's desk actions (e.g. INT-107 "Suspend the service")
    result: dict[str, Any] | None = None


class WrapIn(BaseModel):
    wrap_code: str
    notes: str = Field(default="", max_length=4000)


class UpdateIn(BaseModel):
    channel: str | None = None
    reason: str | None = None
    caller_name: str | None = Field(default=None, max_length=200)


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


def _position(access: Access) -> str:
    p = access.active_position
    scope = dict(access_service.DATA_SCOPES).get(access.scope, access.scope)
    return f"{p.name if p else 'no position'} · {scope}"


def _check_visible(db: Session, access: Access, party_id: int) -> None:
    # the desk shows only the callers the working position may act on - the same rule every action runs under
    if not access_service.can_see(db, access, "party", party_id):
        raise HTTPException(403, f"This customer is outside the data your position ({_position(access)}) can see - "
                                 "switch to a position or data view that covers every customer to serve them.")


@router.get("/meta")
def meta(access: Access = Depends(get_access)) -> dict[str, Any]:
    return {"channels": list(CHANNELS), "reasons": list(REASONS), "wrap_codes": list(WRAP_CODES),
            "restricted": not access.unrestricted, "position": _position(access)}


@router.get("/customers")
def find(q: str = "", db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
         access: Access = Depends(get_access)) -> list[dict[str, Any]]:
    return [h for h in cs.find(db, tenant_id, q) if access_service.can_see(db, access, "party", h["id"])]


@router.get("/customers/{party_id}")
def context(party_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
            access: Access = Depends(get_access), user: User = Depends(get_current_user)) -> dict[str, Any]:
    _check_visible(db, access, party_id)
    try:
        out = cs.context(db, tenant_id, party_id)
    except cs.CsrError as exc:
        raise _bad(exc) from exc
    # the CSR's own interaction with this customer still open (the page was left mid-call) - the desk picks it up again
    out["open_interaction"] = cs.open_interaction(db, tenant_id, user.id, party_id)
    # the fields each action takes - the desk fills those it knows (customer, line, service, order, bill, ticket)
    inputs = capabilities.service("flow.intent_inputs")
    for a in out["actions"]:
        a["fields"] = inputs(a["code"]) or ["party_id"]
    return out


def _done(db: Session, fn) -> dict[str, Any]:
    try:
        i = fn()
    except cs.CsrError as exc:
        raise _bad(exc) from exc
    db.commit()
    return cs.interaction_out(i)


@router.post("/interactions")
def start(payload: StartIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
          user: User = Depends(get_current_user), access: Access = Depends(get_access)) -> dict[str, Any]:
    _check_visible(db, access, payload.party_id)
    return _done(db, lambda: cs.start(db, tenant_id, user.id, payload.party_id, payload.channel, payload.reason, payload.caller_name))


@router.patch("/interactions/{interaction_id}")
def update(interaction_id: int, payload: UpdateIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    return _done(db, lambda: cs.update(db, tenant_id, interaction_id, payload.channel, payload.reason, payload.caller_name))


@router.post("/interactions/{interaction_id}/verify")
def verify(interaction_id: int, payload: VerifyIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    return _done(db, lambda: cs.verify(db, tenant_id, interaction_id, payload.method, payload.verification_id, payload.note))


@router.post("/interactions/{interaction_id}/actions")
def action(interaction_id: int, payload: ActionIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    return _done(db, lambda: cs.record_action(db, tenant_id, interaction_id, payload.code, payload.result, payload.label))


@router.post("/interactions/{interaction_id}/notes")
def add_note(interaction_id: int, payload: NoteIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    return _done(db, lambda: cs.note(db, tenant_id, interaction_id, payload.text))


@router.post("/interactions/{interaction_id}/wrap")
def wrap(interaction_id: int, payload: WrapIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    return _done(db, lambda: cs.wrap(db, tenant_id, interaction_id, payload.wrap_code, payload.notes))
