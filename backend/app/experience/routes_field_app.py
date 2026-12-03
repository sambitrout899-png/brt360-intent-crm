"""The mobile app for sales executives and field delivery agents (crm_core/field_app.py) - the phone at /m.

  GET  /api/field-app/me                  who is signed in and which apps they have (sales: the Sales Pipeline page;
                                          field: the Field Service page and a place on the engineer roster)
  GET  /api/field-app/leads               my leads (owned or raised by me); ?q= searches every lead I may see
  GET  /api/field-app/leads/{id}          one lead: contact, product, where, the last few visits
  GET  /api/field-app/lead-form           what a new lead asks: products, sources, the fields the tenant made mandatory
  GET  /api/field-app/jobs                my jobs: today (and overdue), coming up, done today
  GET  /api/field-app/jobs/{id}           one job: steps, parts in my trunk, the site, how it closes
  POST /api/field-app/sync                one entry from the phone (new lead, visit, job on the way / arrived, step,
                                          part, expense, finished) - under the phone's reference, made once
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.access import get_access, require_page
from app.auth import get_current_user
from app.crm_core import field_app
from app.crm_core.access_service import Access
from app.db import get_db
from app.models.auth import User
from app.tenancy import get_current_tenant_id

router = APIRouter(prefix="/api/field-app", tags=["field-app"], dependencies=[Depends(require_page("pipeline", "field"))])
_SALES = [Depends(require_page(*field_app.SALES_PAGES))]
_FIELD = [Depends(require_page(*field_app.FIELD_PAGES))]


class EntryIn(BaseModel):
    client_ref: str = Field(min_length=1, max_length=64)
    kind: str = Field(max_length=40)
    data: dict[str, Any] = Field(default_factory=dict)


def _bad(exc: Exception) -> HTTPException:
    code = 404 if isinstance(exc, LookupError) else 403 if isinstance(exc, PermissionError) else 400
    return HTTPException(code, str(exc).strip("'\"") or "That can't be done")


@router.get("/me")
def me(db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id), user: User = Depends(get_current_user),
       access: Access = Depends(get_access)) -> dict[str, Any]:
    out = field_app.me(db, tenant_id, user, access)
    db.commit()  # the roster kept in step with who holds the engineer position
    return out


@router.get("/leads", dependencies=_SALES)
def leads(q: str = "", db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id), user: User = Depends(get_current_user),
          access: Access = Depends(get_access)) -> dict[str, Any]:
    return field_app.my_leads(db, tenant_id, user, access, q)


@router.get("/leads/{lead_id}", dependencies=_SALES)
def lead(lead_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id), user: User = Depends(get_current_user),
         access: Access = Depends(get_access)) -> dict[str, Any]:
    try:
        return field_app.lead_detail(db, tenant_id, user, access, lead_id)
    except LookupError as exc:
        raise _bad(exc) from exc


@router.get("/lead-form", dependencies=_SALES)
def lead_form(segment: str | None = None, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    return field_app.form(db, tenant_id, segment)


@router.get("/jobs", dependencies=_FIELD)
def jobs(db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id), user: User = Depends(get_current_user)) -> dict[str, Any]:
    out = field_app.my_jobs(db, tenant_id, user)
    db.commit()  # reads fill in field details for older work orders
    return out


@router.get("/jobs/{activity_id}", dependencies=_FIELD)
def job(activity_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
        user: User = Depends(get_current_user)) -> dict[str, Any]:
    try:
        out = field_app.job_detail(db, tenant_id, user, activity_id)
    except (LookupError, ValueError) as exc:
        db.rollback()
        raise _bad(LookupError(str(exc))) from exc
    db.commit()
    return out


@router.post("/sync")
def sync(entry: EntryIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id), user: User = Depends(get_current_user),
         access: Access = Depends(get_access)) -> dict[str, Any]:
    try:
        out = field_app.apply(db, tenant_id, user, access, entry.client_ref, entry.kind, entry.data)
    except (ValueError, LookupError, PermissionError, KeyError, TypeError) as exc:
        db.rollback()
        raise _bad(exc) from exc
    db.commit()
    return out
