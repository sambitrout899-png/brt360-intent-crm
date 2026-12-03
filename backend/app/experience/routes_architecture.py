"""The AS-IS technical architecture page (app/architecture.py) - administrators."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import require_roles
from app.db import get_db
from app.models.auth import UserRole
from app.tenancy import get_current_tenant_id

router = APIRouter(prefix="/api/admin/architecture", tags=["architecture"], dependencies=[Depends(require_roles(UserRole.admin))])


@router.get("")
def architecture(db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    from app import architecture as arch

    out = arch.current(db, tenant_id)
    db.commit()  # a changed architecture keeps its new version number
    return out
