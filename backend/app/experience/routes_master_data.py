"""Admin -> Master data: an administrator corrects any value of a prospect /
customer, contact, billing profile, address or premises (crm_core/master_data.py).
Transactions (leads, opportunities, quotes, orders, services...) are refused -
they change through their own processes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_roles
from app.crm_core import master_data
from app.db import get_db
from app.models.auth import User, UserRole
from app.tenancy import get_current_tenant_id

router = APIRouter(prefix="/api/admin/master-data", tags=["master data"], dependencies=[Depends(require_roles(UserRole.admin))])


class MasterDataUpdate(BaseModel):
    fields: dict[str, Any] = Field(default_factory=dict)
    reason: str = Field(default="", max_length=300)


@router.get("")
def kinds() -> list[dict[str, str]]:
    return master_data.kinds()


@router.get("/{entity_type}")
def search(entity_type: str, q: str = Query(default="", max_length=100), limit: int = Query(default=50, ge=1, le=200),
           db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> list[dict[str, Any]]:
    try:
        return master_data.search(db, tenant_id, entity_type, q, limit)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from None


@router.get("/{entity_type}/{record_id}")
def record(entity_type: str, record_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    try:
        out = master_data.view(db, tenant_id, entity_type, record_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from None
    db.rollback()  # read-only
    return out


@router.put("/{entity_type}/{record_id}")
def update(entity_type: str, record_id: int, payload: MasterDataUpdate, db: Session = Depends(get_db),
           tenant_id: int = Depends(get_current_tenant_id), user: User = Depends(get_current_user)) -> dict[str, Any]:
    try:
        out = master_data.update(db, tenant_id, user, entity_type, record_id, payload.fields, payload.reason)
    except LookupError as exc:
        db.rollback()
        raise HTTPException(404, str(exc)) from None
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from None
    db.commit()
    return out
