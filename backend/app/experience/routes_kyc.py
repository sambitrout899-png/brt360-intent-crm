"""KYC from the provider (crm_core/kyc_service.py) - the "Fetch from KYC provider" panel of Add a prospect (INT-15) and
Add a consumer (INT-41).

  GET  /api/kyc/status              whether a provider is connected, which, and the numbers it looks up per customer type
  POST /api/kyc/lookup              {id_type, id_number, segment, consent} -> the form's values and page fields + a signed token
  POST /api/kyc/connect-simulated   (administrators) the simulated provider for a demo, through the Integration Hub
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_roles
from app.crm_core import kyc_service
from app.db import get_db
from app.models.auth import User, UserRole
from app.tenancy import get_current_tenant_id

router = APIRouter(prefix="/api/kyc", tags=["kyc"])


class LookupIn(BaseModel):
    id_type: str = Field(min_length=2, max_length=30)
    id_number: str = Field(min_length=4, max_length=40)
    segment: str | None = Field(default=None, max_length=10)
    consent: bool = False


@router.get("/status")
def status(db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
           user: User = Depends(get_current_user)) -> dict[str, Any]:
    return kyc_service.status(db, tenant_id)


@router.post("/lookup")
def lookup(payload: LookupIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
           user: User = Depends(get_current_user)) -> dict[str, Any]:
    try:
        out = kyc_service.lookup(db, tenant_id, payload.id_type, payload.id_number, payload.segment, payload.consent, user.id)
    except kyc_service.KycError as exc:
        db.commit()  # the exchange stays in the Integration Hub's message log
        raise HTTPException(400, str(exc)) from exc
    db.commit()
    return out


@router.post("/connect-simulated", dependencies=[Depends(require_roles(UserRole.admin))])
def connect_simulated(db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    out = kyc_service.connect_simulated(db, tenant_id)
    db.commit()
    return out
