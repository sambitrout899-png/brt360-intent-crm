"""The customer portal: customers sign in to see and do their own business with the operator.

  B2C  a consumer registers themselves (anonymous sign-up): they become a PROSPECT in the standard pathway (INT-15,
       the B2C prospect page's own rules) and sign in straight away.
  B2B  a business never self-registers: its Account Manager issues the sign-in for one of its contacts
       (issue()) - a one-time password shown once, handed over offline - and the contact sets their own password
       at the first sign-in.

A portal session is a token of its own kind (purpose "portal"): staff APIs refuse it, and the portal's APIs read
only the signed-in customer's party - its services, orders, bills and tickets; it raises tickets through the same
intent a CSR uses (INT-10). Five wrong passwords lock the sign-in for 15 minutes.
"""

from __future__ import annotations

import datetime as dt
import secrets
from typing import Any

from sqlalchemy.orm import Session

from app.auth import hash_password, verify_password
from app.models.crm import Party
from app.models.portal import PortalAccount
from app.timeutils import utcnow

LOCK_AFTER = 5
LOCK_FOR = dt.timedelta(minutes=15)
SESSION_MINUTES = 60


class PortalError(ValueError):
    pass


def tenant_of(db: Session, slug: str):
    from app.models.tenant import Tenant

    t = db.query(Tenant).filter(Tenant.slug == slug).first()
    if t is None or not getattr(t, "is_active", True):
        raise PortalError("Unknown operator")
    return t


def _email(raw: str) -> str:
    from app.crm_core import contact_format

    email = (raw or "").strip().lower()
    if not email or contact_format.email_problem(email):
        raise PortalError("Enter a valid email address")
    return email


def _password(password: str, email: str, name: str) -> None:
    from app import password_policy

    reason = password_policy.problem(password, email, name)
    if reason:
        raise PortalError(reason)


def _run(db: Session, tenant_id: int, code: str, entities: dict[str, Any]) -> dict[str, Any]:
    from app import capabilities
    from app.data_intelligence import audit

    log = audit.start_execution(db, tenant_id, f"[portal] {code}", channel="portal")
    out: dict[str, Any] = {}
    for step in capabilities.step_builder(code)(db, tenant_id, log.id, {**entities, "_actor_role": "agent", "_actor_user_id": None}):
        out.update(step.action() or {})
    audit.complete(log, "executed")
    return out


BASIC = {"name", "email", "phone", "segment"}


def signup_fields(db: Session, tenant_id: int) -> list[dict[str, Any]]:
    """What sign-up asks besides name, email, phone and password: the B2C prospect page's mandatory fields
    (ID proof, ...) - the same rules a sales agent's prospect form has."""
    from app.crm_core import page_service

    out = []
    for section in page_service.form(db, tenant_id, "party", "B2C")["sections"]:
        for f in section["fields"]:
            if f.get("mandatory") and not f.get("readonly") and f.get("key") not in BASIC and f.get("kind") not in ("button", "text"):
                out.append({"key": f["key"], "label": f["label"], "type": f["type"], "values": f.get("values") or [], "help": f.get("help") or ""})
    return out


def phone_required(db: Session, tenant_id: int) -> bool:
    from app.crm_core import page_service

    return any(f.get("key") == "phone" and f.get("mandatory") for s in page_service.form(db, tenant_id, "party", "B2C")["sections"] for f in s["fields"])


def register(db: Session, tenant_id: int, data: dict[str, Any]) -> PortalAccount:
    """A consumer signs up: a B2C prospect (INT-15) with their portal sign-in."""
    email = _email(data.get("email", ""))
    name = str(data.get("name") or "").strip()
    if len(name) < 2:
        raise PortalError("Enter your full name")
    if db.query(PortalAccount.id).filter(PortalAccount.tenant_id == tenant_id, PortalAccount.email == email).first():
        raise PortalError("There is already a sign-in for this email - sign in, or reset your password")
    _password(str(data.get("password") or ""), email, name)
    allowed = {f["key"] for f in signup_fields(db, tenant_id)}
    details = {k: v for k, v in (data.get("details") or {}).items() if k in allowed and v not in (None, "")}
    made = _run(db, tenant_id, "INT-15", {"name": name, "email": email, "phone": str(data.get("phone") or "").strip() or None, "segment": "B2C",
                                          "details": {**details, "marketing_consent": bool(data.get("marketing_consent"))}})
    account = PortalAccount(tenant_id=tenant_id, party_id=made["party_id"], email=email, name=name,
                            password_hash=hash_password(str(data["password"])), kind="b2c")
    db.add(account)
    db.flush()
    return account


def issue(db: Session, tenant_id: int, party_id: int, email: str, name: str, user_id: int | None) -> tuple[PortalAccount, str]:
    """The Account Manager gives a business contact a sign-in: (account, one-time password - shown once, handed
    over offline). Issuing again for the same email resets it."""
    party = db.get(Party, party_id)
    if party is None or party.tenant_id != tenant_id:
        raise PortalError("Customer not found")
    segment = party.profile.segment if party.profile else None
    if segment == "B2C":
        raise PortalError("Consumers register themselves on the portal - sign-ins are issued for business customers")
    email = _email(email)
    one_time = "-".join(secrets.token_hex(2).upper() for _ in range(3)) + secrets.choice("!@#$%") + str(secrets.randbelow(10))
    account = db.query(PortalAccount).filter(PortalAccount.tenant_id == tenant_id, PortalAccount.email == email).first()
    if account is not None and account.party_id != party_id:
        raise PortalError("This email already signs in for another customer")
    if account is None:
        account = PortalAccount(tenant_id=tenant_id, party_id=party_id, email=email, kind="b2b")
        db.add(account)
    account.name = (name or "").strip()[:200] or account.name or party.name
    account.password_hash = hash_password(one_time)
    account.must_change_password, account.is_active, account.failed_logins, account.locked_until = True, True, 0, None
    account.issued_by_user_id = user_id
    db.flush()
    return account, one_time


def login(db: Session, tenant_id: int, email: str, password: str) -> PortalAccount:
    email = (email or "").strip().lower()
    account = db.query(PortalAccount).filter(PortalAccount.tenant_id == tenant_id, PortalAccount.email == email).first()
    now = utcnow()
    if account is not None and account.locked_until and account.locked_until > now:
        raise PortalError("Too many wrong passwords - try again in a few minutes")
    if account is None or not account.is_active or not verify_password(password or "", account.password_hash):
        if account is not None:
            account.failed_logins = (account.failed_logins or 0) + 1
            if account.failed_logins >= LOCK_AFTER:
                account.locked_until, account.failed_logins = now + LOCK_FOR, 0
            db.flush()
        raise PortalError("Wrong email or password")
    account.failed_logins, account.locked_until, account.last_login_at = 0, None, now
    db.flush()
    return account


def token(account: PortalAccount) -> str:
    """A portal session - purpose "portal", so no staff API takes it (auth.get_current_user refuses purpose tokens)."""
    from app.auth import create_access_token

    class _Holder:  # create_access_token reads id / tenant_id / role
        id, tenant_id = account.id, account.tenant_id
        role = type("R", (), {"value": "portal"})()

    return create_access_token(_Holder(), purpose="portal", minutes=SESSION_MINUTES)  # type: ignore[arg-type]


def account_of(db: Session, raw_token: str) -> PortalAccount:
    from app import rls
    from app.auth import decode_token

    payload = decode_token(raw_token or "")
    if payload is None or payload.get("purpose") != "portal":
        raise PortalError("Sign in to the portal")
    account = db.get(PortalAccount, int(payload["sub"]))
    if account is None or not account.is_active or account.tenant_id != payload.get("tenant_id"):
        raise PortalError("Sign in to the portal")
    rls.scope(db, account.tenant_id)
    return account


def change_password(db: Session, account: PortalAccount, current: str, new: str) -> None:
    if not verify_password(current or "", account.password_hash):
        raise PortalError("The current password is wrong")
    if current == new:
        raise PortalError("Choose a new password")
    _password(new, account.email, account.name)
    account.password_hash, account.must_change_password = hash_password(new), False
    db.flush()


def account_out(db: Session, account: PortalAccount) -> dict[str, Any]:
    party = db.get(Party, account.party_id)
    return {"id": account.id, "email": account.email, "name": account.name, "kind": account.kind, "must_change_password": account.must_change_password,
            "customer": {"id": party.id, "name": party.name, "segment": party.profile.segment if party and party.profile else None,
                         "status": party.profile.account_status if party and party.profile else None} if party else None,
            "last_login_at": account.last_login_at.isoformat(timespec="seconds") if account.last_login_at else None}


# ---------------------------------------------------------------- what the customer sees and does


def home(db: Session, account: PortalAccount) -> dict[str, Any]:
    """The customer's own services, lines, orders, bills and tickets - nothing else (crm_core/portal_selfcare.py)."""
    from app.crm_core import portal_selfcare

    return portal_selfcare.overview(db, account)


def raise_ticket(db: Session, account: PortalAccount, description: str, topic: str = "", asset_id: Any = None) -> dict[str, Any]:
    from app.crm_core import portal_selfcare

    return portal_selfcare.raise_ticket(db, account, description, topic, asset_id)


def accounts_of_party(db: Session, tenant_id: int, party_id: int) -> list[dict[str, Any]]:
    return [{"id": a.id, "email": a.email, "name": a.name, "kind": a.kind, "is_active": a.is_active, "must_change_password": a.must_change_password,
             "last_login_at": a.last_login_at.isoformat(timespec="seconds") if a.last_login_at else None}
            for a in db.query(PortalAccount).filter(PortalAccount.tenant_id == tenant_id, PortalAccount.party_id == party_id).order_by(PortalAccount.id)]

