"""Campaign management (crm_core/campaign_service.py): campaigns, their audience, launch, responses that become
prospects and leads, and results. Agents and administrators work campaigns; viewers only read."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.access import require_page
from app.auth import get_current_user, require_roles
from app.crm_core import campaign_service as cs
from app.db import get_db
from app.models.auth import User, UserRole
from app.models.campaigns import CHANNELS, Campaign
from app.tenancy import get_current_tenant_id

router = APIRouter(prefix="/api/campaigns", tags=["campaigns"], dependencies=[Depends(require_page("campaigns"))])
_WRITE = Depends(require_roles(UserRole.admin, UserRole.agent))


def _bad(exc: Exception) -> HTTPException:
    return HTTPException(404 if "not found" in str(exc) else 400, str(exc))


class CampaignIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    objective: str | None = None
    segment: str | None = None
    channel: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    budget: float | None = None
    actual_cost: float | None = None
    target_leads: int | None = None
    offerings: list[str] | None = None
    subject: str | None = Field(default=None, max_length=300)
    message: str | None = Field(default=None, max_length=5000)
    region: str | None = Field(default=None, max_length=100)
    owner_name: str | None = Field(default=None, max_length=200)


class Contact(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    company: str = ""
    email: str = ""
    phone: str = ""


class AudienceIn(BaseModel):
    contacts: list[Contact] | None = None
    rule: dict[str, Any] | None = None  # {segment, status, industry, region, limit}


class ResponseIn(BaseModel):
    member_id: int | None = None
    name: str = ""
    company: str = ""
    email: str = ""
    phone: str = ""
    interest: str = ""
    note: str = Field(default="", max_length=2000)
    region: str = ""


@router.get("/meta")
def meta() -> dict[str, Any]:
    from app.models.campaigns import CAMPAIGN_STATUSES

    return {"channels": list(CHANNELS), "objectives": list(cs.OBJECTIVES), "statuses": list(CAMPAIGN_STATUSES)}


@router.get("")
def list_campaigns(status: str | None = None, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> list[dict[str, Any]]:
    q = db.query(Campaign).filter(Campaign.tenant_id == tenant_id)
    if status:
        q = q.filter(Campaign.status == status)
    return [cs.campaign_out(db, c) for c in q.order_by(Campaign.id.desc()).limit(300)]


@router.post("", dependencies=[_WRITE])
def create(payload: CampaignIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
           user: User = Depends(get_current_user)) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    data.setdefault("owner_name", getattr(user, "full_name", None) or user.email)
    try:
        c = cs.save(db, tenant_id, data)
    except cs.CampaignError as exc:
        raise _bad(exc) from exc
    db.commit()
    return cs.campaign_out(db, c, full=True)


@router.get("/{campaign_id}")
def detail(campaign_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    try:
        return cs.campaign_out(db, cs.get(db, tenant_id, campaign_id), full=True)
    except cs.CampaignError as exc:
        raise _bad(exc) from exc


@router.put("/{campaign_id}", dependencies=[_WRITE])
def update(campaign_id: int, payload: CampaignIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    try:
        c = cs.save(db, tenant_id, payload.model_dump(exclude_unset=True), campaign_id)
    except cs.CampaignError as exc:
        raise _bad(exc) from exc
    db.commit()
    return cs.campaign_out(db, c, full=True)


@router.post("/{campaign_id}/status/{to}", dependencies=[_WRITE])
def change_status(campaign_id: int, to: str, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    try:
        c = cs.move(db, tenant_id, campaign_id, to)
    except cs.CampaignError as exc:
        raise _bad(exc) from exc
    db.commit()
    return cs.campaign_out(db, c, full=True)


@router.post("/{campaign_id}/audience", dependencies=[_WRITE])
def audience(campaign_id: int, payload: AudienceIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    try:
        if payload.rule is not None:
            added = cs.build_audience(db, tenant_id, campaign_id, payload.rule)
        else:
            added = cs.add_contacts(db, tenant_id, campaign_id, [c.model_dump() for c in payload.contacts or []])
    except cs.CampaignError as exc:
        raise _bad(exc) from exc
    db.commit()
    return {**added, "campaign": cs.campaign_out(db, cs.get(db, tenant_id, campaign_id), full=True)}


@router.post("/{campaign_id}/responses", dependencies=[_WRITE])
def respond(campaign_id: int, payload: ResponseIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
            user: User = Depends(get_current_user)) -> dict[str, Any]:
    """A response becomes a lead - a prospect first when the contact isn't one yet."""
    try:
        out = cs.respond(db, tenant_id, campaign_id, payload.model_dump(), user.id)
    except (cs.CampaignError, ValueError) as exc:
        db.rollback()
        raise _bad(exc) from exc
    db.commit()
    return out


@router.post("/members/{member_id}/{event}", dependencies=[_WRITE])
def track(member_id: int, event: str, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    try:
        m = cs.track(db, tenant_id, member_id, event)
    except cs.CampaignError as exc:
        raise _bad(exc) from exc
    db.commit()
    return cs.member_out(m)
