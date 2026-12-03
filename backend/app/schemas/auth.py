from __future__ import annotations

import datetime as dt

from pydantic import BaseModel, Field, field_validator, model_validator

from app import password_policy
from app.crm_core import contact_format

_EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"  # sign-in only: an existing account's address is never refused here


def valid_email(value: str | None) -> str | None:
    """A user's email address - trimmed, and refused when it isn't one (crm_core/contact_format.py)."""
    if value is None:
        return None
    value = value.strip()
    problem = contact_format.email_problem(value)
    if problem:
        raise ValueError(f"Email {problem}")
    return value


class LoginRequest(BaseModel):
    email: str = Field(pattern=_EMAIL_PATTERN, max_length=320)
    password: str = Field(min_length=1, max_length=1024)


class LoginResponse(BaseModel):
    """A session (access_token) - or, when the password was right but a
    second step is due, which step and a short-lived step_token for it."""

    access_token: str | None = None
    token_type: str = "bearer"
    mfa_required: bool = False  # send a code: POST /api/auth/login/mfa
    mfa_setup_required: bool = False  # the company requires two-step sign-in: set it up first
    step_token: str | None = None


class MfaLoginRequest(BaseModel):
    step_token: str
    code: str = Field(min_length=6, max_length=20)


class MfaStatusOut(BaseModel):
    enabled: bool
    required: bool  # by the user's company
    recovery_codes_left: int


class MfaSetupOut(BaseModel):
    secret: str  # for typing in, when the QR code can't be scanned
    otpauth_uri: str
    qr_data_url: str


class MfaCodeRequest(BaseModel):
    code: str = Field(min_length=6, max_length=20)


class MfaEnableOut(BaseModel):
    recovery_codes: list[str]
    access_token: str | None = None  # when set up during sign-in: the session it completes


class MfaDisableRequest(BaseModel):
    password: str = Field(min_length=1)
    code: str = Field(min_length=6, max_length=20)


class SecurityPolicy(BaseModel):
    mfa_required: bool
    # minutes without activity before sign-out; None or 0 = off (max 24 hours)
    idle_timeout_minutes: int | None = Field(default=None, ge=0, le=1440)


class CurrentUserOut(BaseModel):
    id: int
    tenant_id: int | None
    email: str
    name: str
    role: str
    idle_timeout_minutes: int | None = None  # the company's; the screens warn a minute before

    model_config = {"from_attributes": True}


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=1)

    @model_validator(mode="after")
    def _strong(self):
        password_policy.check(self.new_password)  # app/password_policy.py: 12+ characters, not a common password
        return self


class UserCreate(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=1)
    name: str = Field(min_length=1, max_length=200)
    role: str = Field(default="agent")

    _email = field_validator("email")(valid_email)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        value = value.strip()
        problem = contact_format.name_problem(value) if value else "is required"
        if problem:
            raise ValueError(f"Name {problem}")
        return value

    @model_validator(mode="after")
    def _strong(self):
        password_policy.check(self.password, self.email, self.name)
        return self


class UserUpdate(BaseModel):
    """An admin's edit of a user - only the fields given change. is_active=True
    reactivates a deactivated user; password sets a new one."""
    name: str | None = Field(default=None, min_length=1, max_length=200)
    email: str | None = Field(default=None, max_length=254)
    role: str | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=1)

    _email = field_validator("email")(valid_email)

    @field_validator("name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        problem = contact_format.name_problem(value) if value else "is required"
        if problem:
            raise ValueError(f"Name {problem}")
        return value


class UserOut(BaseModel):
    id: int
    email: str
    name: str
    role: str
    is_active: bool
    created_at: dt.datetime
    mfa_enabled: bool = False
    locked_until: dt.datetime | None = None

    model_config = {"from_attributes": True}
