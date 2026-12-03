"""Who may commit customizations, and where.

Customizations are what a tenant adds over and above BRT's vanilla intents and processes: Functional Map versions and the
processes staged into them, Flow Studio flows, Page Designer pages and rules, custom fields, record types, intent settings,
automation priorities, Customer 360 layouts and change-control releases.

    business user (agent, viewer)  never - a gentle refusal: their administrator makes such changes
    administrator on staging / a PC  yes - made and tested there, then approved
    administrator on production      never directly - changes arrive only by promotion from staging
                                     (app/orchestration/promotion.py, Admin -> Promote to production)

The gate (`gate_message`) runs on every request in app/service.py, before any route, for the write methods of the
customization APIs below; previews, plans, simulations and rehearsals stay open. The command bar asks the same question
(`refusal`) before it offers to set anything up.
"""
from __future__ import annotations

import re

from app.config import get_settings

ENVIRONMENTS = ("development", "staging", "production")
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

# (path, previews that stay open, production blocks it too) - write methods only
_RULES: list[tuple[re.Pattern, re.Pattern | None, bool]] = [
    (re.compile(r"^/api/admin/function-map(?:/|$)"), re.compile(r"/(?:plan|simulate)$"), True),
    # building: rehearse / simulate are previews - execute is checked in the route (it needs the body)
    (re.compile(r"^/api/process-builder/build$"), None, False),
    (re.compile(r"^/api/process-builder/(?:stage|architect/implement|brd|use-cases)(?:/|$)"),
     re.compile(r"/(?:preview|tests|rollback-plan|restore-plan)$"), True),
    (re.compile(r"^/api/admin/(?:flows|custom-fields|assignment-rules|state-models)(?:/|$)"),
     re.compile(r"/flows/(?:review|ai-generate)$|/flows/\d+/simulate$"), True),
    (re.compile(r"^/api/admin/pages(?:/|$)"), re.compile(r"/plan$|/rules/compile$"), True),
    (re.compile(r"^/api/admin/record-types(?:/|$)"), re.compile(r"^/api/admin/record-types/design$"), True),
    (re.compile(r"^/api/admin/intents(?:/|$)"), None, True),
    (re.compile(r"^/api/admin/conflicts(?:/|$)"), None, True),
    (re.compile(r"^/api/admin/change/(?:workspaces|releases|locks)(?:/|$)"), None, True),
    (re.compile(r"^/api/admin/c360/(?:layout|undo|restore|agent|connectors)(?:/|$)"), re.compile(r"/test$|/preview/"), True),
    (re.compile(r"^/api/assistant/scratch/build$"), None, True),
]


def environment() -> str:
    value = (get_settings().brt_environment or "development").strip().lower()
    return value if value in ENVIRONMENTS else "production"  # an unknown name is treated as the safest


def is_production() -> bool:
    return environment() == "production"


def customizable_here() -> bool:
    return not is_production()


def _staging_hint() -> str:
    url = get_settings().staging_url.strip()
    return f"on staging ({url})" if url else "on your staging system"


BUSINESS_USER = ("Changing how BRT 360 works - processes, automations, pages, fields and actions - is something your administrators look "
                 "after, so I can't make this change for you. Pass the request on to your administrator: they'll set it up, test it on "
                 "staging and bring it to production. Everything you can already do is in the command bar.")


def production_message() -> str:
    return ("This is the production system, so customizations aren't made here directly - that keeps the live business safe. "
            f"Make the change {_staging_hint()}, test it there and approve it, then bring it here with Admin → Promote to production.")


def refusal(role: str | None) -> str | None:
    """Why this user may not commit a customization here - or None when they may."""
    if role not in ("admin",):
        return BUSINESS_USER
    if is_production():
        return production_message()
    return None


def gate_message(method: str, path: str, role: str | None) -> str | None:
    """The refusal for a request that would commit a customization - None when it may go ahead (or isn't one)."""
    if method.upper() not in WRITE_METHODS:
        return None
    for pattern, preview, production_too in _RULES:
        if not pattern.search(path) or (preview is not None and preview.search(path)):
            continue
        if role != "admin":
            return BUSINESS_USER
        if production_too and is_production():
            return production_message()
        return None
    return None


def status() -> dict:
    """What the screens show: this server's environment and what may happen on it."""
    s = get_settings()
    env = environment()
    return {"environment": env, "customizable": env != "production",
            "can_promote": env != "production" and bool(s.promotion_target_url and s.promotion_token),
            "receives_promotions": env == "production" and bool(s.promotion_token),
            "staging_url": s.staging_url or None, "production_url": s.promotion_target_url or None if env != "production" else None}
