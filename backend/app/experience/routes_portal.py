"""The customer portal (crm_core/portal_service.py).

/api/portal/{tenant}/...   public by design (security_catalog.PUBLIC_BY_DESIGN): sign-up (consumers only) and
                           sign-in are rate limited per address; everything else needs a portal session and reads
                           only the signed-in customer's own records.
/api/portal-admin/...      staff: the Account Manager issues and resets a business customer's sign-in."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import ratelimit
from app.auth import get_current_user, require_roles
from app.crm_core import portal_selfcare as sc
from app.crm_core import portal_service as ps
from app.db import get_db
from app.models.auth import User, UserRole
from app.models.portal import PortalAccount
from app.tenancy import get_current_tenant_id

router = APIRouter(prefix="/api/portal", tags=["customer portal"])
admin_router = APIRouter(prefix="/api/portal-admin", tags=["customer portal"], dependencies=[Depends(require_roles(UserRole.admin, UserRole.agent))])


def _limit(request: Request, what: str, per_minute: int = 10) -> None:
    who = request.client.host if request.client else "?"
    if not ratelimit.allow(f"portal:{what}:{who}", per_minute):
        raise HTTPException(429, "Too many tries - wait a minute")


def _bad(exc: Exception) -> HTTPException:
    return HTTPException(401 if "Sign in" in str(exc) else 400, str(exc))


def _tenant(db: Session, slug: str):
    try:
        return ps.tenant_of(db, slug)
    except ps.PortalError as exc:
        raise HTTPException(404, str(exc)) from exc


def portal_account(tenant: str, authorization: str = Header(default=""), db: Session = Depends(get_db)) -> PortalAccount:
    raw = authorization.split(" ", 1)[1] if authorization.lower().startswith("bearer ") else ""
    try:
        account = ps.account_of(db, raw)
    except ps.PortalError as exc:
        raise HTTPException(401, str(exc)) from exc
    if account.tenant_id != _tenant(db, tenant).id:
        raise HTTPException(401, "Sign in to the portal")
    return account


class RegisterIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    email: str = Field(max_length=200)
    phone: str = Field(default="", max_length=30)
    password: str = Field(min_length=1, max_length=200)
    marketing_consent: bool = False
    details: dict[str, Any] = {}  # what the B2C prospect page also requires (signup_fields)


class LoginIn(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


class PasswordIn(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(min_length=1, max_length=200)


class TicketIn(BaseModel):
    description: str = Field(max_length=2000)
    topic: str = Field(default="", max_length=30)
    asset_id: int | None = None


class ChangeIn(BaseModel):
    operation: str = Field(max_length=40)
    values: dict[str, Any] = {}


class LineActionIn(BaseModel):
    values: dict[str, Any] = {}


class PayIn(BaseModel):
    amount: float | None = None
    invoice: str = Field(default="", max_length=40)
    method: str = Field(default="upi", max_length=20)


class NewConnectionIn(BaseModel):
    offering_name: str = Field(max_length=200)
    installation_address: str = Field(default="", max_length=400)
    initial_recharge: float | None = None
    payment_method: str = Field(default="upi", max_length=20)
    sim_type: str = Field(default="", max_length=10)


@router.get("/{tenant}")
def operator(tenant: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Who the portal belongs to - its name, colour and logo, for the sign-in screen."""
    t = _tenant(db, tenant)
    return {"name": getattr(t, "display_name", None) or t.name, "slug": t.slug, "signup_fields": ps.signup_fields(db, t.id),
            "phone_required": ps.phone_required(db, t.id), "brand_color": getattr(t, "brand_color", None) or None,
            "logo": getattr(t, "logo_data_url", None) or None}


@router.post("/{tenant}/register")
def register(tenant: str, payload: RegisterIn, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    _limit(request, "register", 20)
    t = _tenant(db, tenant)
    try:
        account = ps.register(db, t.id, payload.model_dump())
    except (ps.PortalError, ValueError) as exc:
        db.rollback()
        raise _bad(exc) from exc
    db.commit()
    return {"token": ps.token(account), "account": ps.account_out(db, account)}


@router.post("/{tenant}/login")
def login(tenant: str, payload: LoginIn, request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    _limit(request, "login", 30)
    t = _tenant(db, tenant)
    try:
        account = ps.login(db, t.id, payload.email, payload.password)
    except ps.PortalError as exc:
        db.commit()  # the failed try counts
        raise HTTPException(401, str(exc)) from exc
    db.commit()
    return {"token": ps.token(account), "account": ps.account_out(db, account)}


@router.get("/{tenant}/me")
def me(account: PortalAccount = Depends(portal_account), db: Session = Depends(get_db)) -> dict[str, Any]:
    if account.must_change_password:
        return {"account": ps.account_out(db, account)}  # nothing else until the one-time password is replaced
    return ps.home(db, account)


@router.post("/{tenant}/password")
def change_password(payload: PasswordIn, account: PortalAccount = Depends(portal_account), db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        ps.change_password(db, account, payload.current, payload.new)
    except ps.PortalError as exc:
        raise _bad(exc) from exc
    db.commit()
    return {"account": ps.account_out(db, account)}


@router.post("/{tenant}/tickets")
def raise_ticket(payload: TicketIn, request: Request, account: PortalAccount = Depends(portal_account), db: Session = Depends(get_db)) -> dict[str, Any]:
    _limit(request, f"ticket:{account.id}", 5)
    return _act(db, account, lambda: ps.raise_ticket(db, account, payload.description, payload.topic, payload.asset_id))


# ---------------------------------------------------------------- self-care (crm_core/portal_selfcare.py)


def _customer(account: PortalAccount) -> PortalAccount:
    if account.must_change_password:
        raise HTTPException(403, "Set your own password first")
    return account


def _read(db: Session, account: PortalAccount, fn) -> Any:
    _customer(account)
    try:
        return fn()
    except (ps.PortalError, ValueError) as exc:
        db.rollback()
        raise _bad(exc) from exc


def _act(db: Session, account: PortalAccount, fn) -> Any:
    """A change the customer makes: all or nothing."""
    _customer(account)
    try:
        out = fn()
    except (ps.PortalError, ValueError) as exc:
        db.rollback()
        raise _bad(exc) from exc
    db.commit()
    return out


@router.get("/{tenant}/services/{asset_id}")
def service(asset_id: int, account: PortalAccount = Depends(portal_account), db: Session = Depends(get_db)) -> dict[str, Any]:
    return _read(db, account, lambda: sc.service(db, account, asset_id))


@router.post("/{tenant}/services/{asset_id}/price")
def price_change(asset_id: int, payload: ChangeIn, account: PortalAccount = Depends(portal_account), db: Session = Depends(get_db)) -> dict[str, Any]:
    out = _read(db, account, lambda: sc.price_change(db, account, asset_id, payload.operation, payload.values))
    db.rollback()  # a price, never an order
    return out


@router.post("/{tenant}/services/{asset_id}/change")
def change_service(asset_id: int, payload: ChangeIn, request: Request, account: PortalAccount = Depends(portal_account),
                   db: Session = Depends(get_db)) -> dict[str, Any]:
    _limit(request, f"change:{account.id}", 10)
    return _act(db, account, lambda: sc.change(db, account, asset_id, payload.operation, payload.values))


@router.get("/{tenant}/lines/{msisdn}")
def mobile_line(msisdn: str, account: PortalAccount = Depends(portal_account), db: Session = Depends(get_db)) -> dict[str, Any]:
    return _read(db, account, lambda: sc.line(db, account, msisdn))


@router.post("/{tenant}/lines/{msisdn}/{action}")
def line_action(msisdn: str, action: str, payload: LineActionIn, request: Request, account: PortalAccount = Depends(portal_account),
                db: Session = Depends(get_db)) -> dict[str, Any]:
    _limit(request, f"line:{account.id}", 15)
    return _act(db, account, lambda: sc.line_action(db, account, msisdn, action, payload.values))


@router.get("/{tenant}/bills")
def bills(account: PortalAccount = Depends(portal_account), db: Session = Depends(get_db)) -> dict[str, Any]:
    return _read(db, account, lambda: sc.billing(db, account))


@router.get("/{tenant}/bills/{number}")
def bill(number: str, account: PortalAccount = Depends(portal_account), db: Session = Depends(get_db)) -> dict[str, Any]:
    out = _read(db, account, lambda: sc.bill(db, account, number))
    db.commit()  # bill statuses refreshed while reading
    return out


@router.get("/{tenant}/bills/{number}/pdf")
def bill_pdf(number: str, account: PortalAccount = Depends(portal_account), db: Session = Depends(get_db)) -> Response:
    name, content = _read(db, account, lambda: sc.bill_pdf(db, account, number))
    return Response(content, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/{tenant}/pay")
def pay(payload: PayIn, request: Request, account: PortalAccount = Depends(portal_account), db: Session = Depends(get_db)) -> dict[str, Any]:
    _limit(request, f"pay:{account.id}", 6)
    return _act(db, account, lambda: sc.pay(db, account, payload.model_dump()))


@router.get("/{tenant}/orders/{order_id}")
def order(order_id: int, account: PortalAccount = Depends(portal_account), db: Session = Depends(get_db)) -> dict[str, Any]:
    return _read(db, account, lambda: sc.order(db, account, order_id))


@router.post("/{tenant}/orders/{order_id}/cancel")
def cancel_change(order_id: int, account: PortalAccount = Depends(portal_account), db: Session = Depends(get_db)) -> dict[str, Any]:
    return _act(db, account, lambda: sc.cancel_change(db, account, order_id))


@router.get("/{tenant}/shop")
def shop(account: PortalAccount = Depends(portal_account), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    return _read(db, account, lambda: sc.catalog(db, account))


@router.get("/{tenant}/shop/{name}/picture/{image_id}")
def shop_picture(name: str, image_id: int, account: PortalAccount = Depends(portal_account), db: Session = Depends(get_db)) -> Response:
    from app.crm_core import product_content

    img = product_content.image(db, account.tenant_id, name, image_id)
    if img is None:
        raise HTTPException(404, "No such picture")
    return Response(img.content, media_type=img.content_type, headers={"Cache-Control": "private, max-age=3600"})


@router.post("/{tenant}/shop/order")
def new_connection(payload: NewConnectionIn, request: Request, account: PortalAccount = Depends(portal_account),
                   db: Session = Depends(get_db)) -> dict[str, Any]:
    _limit(request, f"order:{account.id}", 5)
    return _act(db, account, lambda: sc.new_connection(db, account, payload.model_dump()))


# ---------------------------------------------------------------- staff


class IssueIn(BaseModel):
    party_id: int
    email: str = Field(max_length=200)
    name: str = Field(default="", max_length=200)


@admin_router.get("/parties/{party_id}")
def party_accounts(party_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> list[dict[str, Any]]:
    return ps.accounts_of_party(db, tenant_id, party_id)


@admin_router.post("/accounts")
def issue(payload: IssueIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
          user: User = Depends(get_current_user)) -> dict[str, Any]:
    """A business contact's sign-in: the one-time password is in this answer only - hand it over offline."""
    from app.models.tenant import Tenant

    try:
        account, one_time = ps.issue(db, tenant_id, payload.party_id, payload.email, payload.name, user.id)
    except ps.PortalError as exc:
        raise HTTPException(400, str(exc)) from exc
    db.commit()
    tenant = db.get(Tenant, tenant_id)
    return {"account": ps.account_out(db, account), "one_time_password": one_time, "portal_path": f"/portal/{tenant.slug}"}


@admin_router.post("/accounts/{account_id}/disable")
def disable(account_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    account = db.get(PortalAccount, account_id)
    if account is None or account.tenant_id != tenant_id:
        raise HTTPException(404, "Portal sign-in not found")
    account.is_active = False
    db.commit()
    return ps.account_out(db, account)
