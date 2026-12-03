"""Promote to production (orchestration/promotion.py) and where this server sits (app/governance.py).

    GET  /api/environment                       anyone signed in: staging / production, what may happen here
    GET  /api/admin/promotion                   the Promote to production screen (staging)
    POST /api/admin/promotion/approve/{id}      root admin, staging: approve the version running here (DELETE: take it back)
    POST /api/admin/promotion/check             root admin, staging: what deploying would do (production keeps nothing)
    POST /api/admin/promotion/deploy            root admin, staging: send it - it goes live in production
    POST /api/promotion/receive                 production only: staging's call, with the shared X-Promotion-Token
"""
from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import governance
from app.auth import get_current_user, require_roles
from app.config import get_settings
from app.db import get_db
from app.models.auth import User, UserRole
from app.orchestration import change_control, promotion
from app.tenancy import get_current_tenant_id

router = APIRouter(prefix="/api/admin/promotion", tags=["promotion"], dependencies=[Depends(require_roles(UserRole.admin))])
environment_router = APIRouter(tags=["promotion"])
receive_router = APIRouter(prefix="/api/promotion", tags=["promotion"])


def _run(db: Session, fn, *args):
    try:
        return fn(*args)
    except change_control.NotRoot as exc:
        raise HTTPException(403, str(exc)) from exc
    except promotion.PromotionError as exc:
        db.rollback()
        raise HTTPException(409, str(exc)) from exc


@environment_router.get("/api/environment")
def environment(user: User = Depends(get_current_user)) -> dict[str, Any]:
    out = governance.status()
    out["refusal"] = governance.refusal(user.role.value)
    return out


@router.get("")
def overview(db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    return promotion.overview(db, tenant_id)


@router.post("/approve/{version_id}")
def approve(version_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
            user: User = Depends(get_current_user)) -> dict[str, Any]:
    return _run(db, promotion.approve, db, tenant_id, user, version_id, True)


@router.delete("/approve/{version_id}")
def withdraw(version_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
             user: User = Depends(get_current_user)) -> dict[str, Any]:
    return _run(db, promotion.approve, db, tenant_id, user, version_id, False)


@router.post("/check")
def check(db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id), user: User = Depends(get_current_user)) -> dict[str, Any]:
    return _run(db, promotion.check, db, tenant_id, user)


@router.post("/deploy")
def deploy(db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id), user: User = Depends(get_current_user)) -> dict[str, Any]:
    return _run(db, promotion.deploy, db, tenant_id, user)


class ReceiveIn(BaseModel):
    package: dict[str, Any]
    dry_run: bool = False


@receive_router.post("/receive")
def receive(payload: ReceiveIn, x_promotion_token: str = Header(default=""), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Staging's deploy. Answers only on production, only to the shared token - compared in constant time."""
    expected = get_settings().promotion_token
    if not governance.is_production() or not expected:
        raise HTTPException(404, "Not found")
    if not x_promotion_token or not hmac.compare_digest(x_promotion_token.encode(), expected.encode()):
        raise HTTPException(401, "Not a promotion from this platform's staging")
    return _run(db, promotion.receive, db, payload.package, payload.dry_run)
