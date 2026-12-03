"""Quote and order revisions (crm_core/deal_revision.py). Changes run as their intents (INT-30 revise a quote, INT-180 change
an order in flight, INT-181 withdraw a revision) so permissions, flows and the audit trail apply.

  GET  /api/revisions?quote_id=&order_id=&status=          the revisions of a quote (every version) or an order
  GET  /api/revisions/{ref}                                one, with its changes, price impact, path and timeline
  GET  /api/revisions/quote/{id}/start                     what a quote revision starts from, and the quote's versions
  GET  /api/revisions/order/{id}/start                     what an order change starts from, and where the order is
  POST /api/revisions/quote/{id}                           revise the quote (INT-30)
  POST /api/revisions/order/{id}                           change the order in flight (INT-180)
  POST /api/revisions/{ref}/withdraw                       withdraw it (INT-181)
  GET/PUT /api/revisions/settings                          the policy - Presales, customer acceptance, points of no return
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.access import require_page
from app.auth import require_roles
from app.crm_core import deal_revision as rv
from app.crm_core.access_service import Access
from app.db import get_db
from app.models.auth import UserRole
from app.models.crm import Quote
from app.models.orders import Order

router = APIRouter(prefix="/api/revisions", tags=["revisions"])
_PAGE = require_page("orders", "pipeline", "customer", "field")


def _intent(db: Session, access: Access, code: str, entities: dict[str, Any], text: str) -> dict[str, Any]:
    from app.capabilities import service

    try:
        return service("intents.run")(db, access.user, access, code, {k: v for k, v in entities.items() if v not in (None, "", {}, [])}, text)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(400, str(exc))


def _quote(db: Session, access: Access, quote_id: int) -> Quote:
    quote = db.get(Quote, quote_id)
    if quote is None or quote.tenant_id != access.tenant_id:
        raise HTTPException(404, f"Quote {quote_id} not found")
    return quote


def _order(db: Session, access: Access, order_id: int) -> Order:
    order = db.get(Order, order_id)
    if order is None or order.tenant_id != access.tenant_id:
        raise HTTPException(404, f"Order {order_id} not found")
    return order


@router.get("")
def listing(quote_id: int | None = None, order_id: int | None = None, status: str = "", limit: int = Query(100, ge=1, le=500),
            db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> list[dict[str, Any]]:
    return rv.listing(db, access.tenant_id, quote_id, order_id, status or None, limit)


@router.get("/settings")
def get_settings(db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    return {"settings": rv.settings(db, access.tenant_id), "defaults": rv.DEFAULTS, "stages": [
        {"key": s, "label": rv.STAGE_LABELS[s]} for s in rv.STAGES[1:]]}


@router.put("/settings", dependencies=[Depends(require_roles(UserRole.admin))])
def put_settings(payload: dict[str, Any], db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    try:
        out = rv.save_settings(db, access.tenant_id, payload)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(400, str(exc))
    db.commit()
    return {"settings": out}


@router.get("/quote/{quote_id}/start")
def quote_start(quote_id: int, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    quote = _quote(db, access, quote_id)
    out = {**rv.draft_for_quote(db, access.tenant_id, quote), "versions": rv.versions(db, access.tenant_id, quote),
           "revisions": rv.listing(db, access.tenant_id, quote_id=quote.id)}
    db.commit()
    return out


@router.get("/order/{order_id}/start")
def order_start(order_id: int, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    order = _order(db, access, order_id)
    out = {**rv.draft_for_order(db, access.tenant_id, order), "revisions": rv.listing(db, access.tenant_id, order_id=order.id)}
    db.commit()
    return out


class ChangeIn(BaseModel):
    offering_name: str = ""
    quantity: int | None = None
    pricing_attributes: dict[str, Any] = {}
    technical_attributes: dict[str, Any] = {}
    requested_discount_pct: float | None = None
    discount_justification: str = ""
    service_term_months: int | None = None
    site_address: str = ""
    reason: str = ""
    work_order_id: int | None = None
    strategy: str = ""


@router.post("/quote/{quote_id}")
def revise_quote(quote_id: int, payload: ChangeIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    _quote(db, access, quote_id)
    data = payload.model_dump(exclude={"work_order_id", "strategy"})
    return _intent(db, access, "INT-30", {"quote_id": quote_id, **data}, f"Revise quote {quote_id}")


@router.post("/order/{order_id}")
def change_order(order_id: int, payload: ChangeIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    _order(db, access, order_id)
    data = payload.model_dump(exclude={"requested_discount_pct", "discount_justification", "service_term_months"})
    return _intent(db, access, "INT-180", {"order_id": order_id, **data}, f"Change order {order_id} in flight")


class WithdrawIn(BaseModel):
    reason: str = ""


@router.post("/{ref}/withdraw")
def withdraw(ref: str, payload: WithdrawIn, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    return _intent(db, access, "INT-181", {"revision_ref": ref, "reason": payload.reason}, f"Withdraw revision {ref}")


@router.get("/{ref}")
def one(ref: str, db: Session = Depends(get_db), access: Access = Depends(_PAGE)) -> dict[str, Any]:
    try:
        return rv.revision_out(db, rv.of(db, access.tenant_id, ref))
    except ValueError as exc:
        raise HTTPException(404, str(exc))
