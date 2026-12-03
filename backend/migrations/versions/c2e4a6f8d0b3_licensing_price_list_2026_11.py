"""Licensing price list 2026-11: four SaaS offers per user in USD, free user licence and installation, support 15%.

- licensing_settings.support_pct (15) and tenant_subscriptions.support_pct (a contract's own %, NULL = the platform's)
- the catalog (on a platform that already has one - a fresh one gets it from ensure_catalog):
  the offers BRT 360 Essentials $98, Professional $126, Enterprise (Intent AI) $184, Enterprise on dedicated cell $224
  per user per month; the User Licence and the Platform & Installation at $0; the add-ons in USD; the products and
  edition the offers replace switched off (kept, so earlier contracts still price); every price in USD only
- the platform's currencies: USD only; a contract in another currency moves to USD - its negotiated line prices
  (in the old currency) are cleared so the USD list prices apply

The catalog values come from app/crm_core/subscription_service.py (DEFAULT_PRODUCTS / DEFAULT_EDITIONS).

Revision ID: c2e4a6f8d0b3
Revises: f2a4c6e8b0d3
Create Date: 2026-11-27
"""

import datetime as dt

import sqlalchemy as sa
from alembic import op

revision = "c2e4a6f8d0b3"
down_revision = "f2a4c6e8b0d3"
branch_labels = None
depends_on = None

_products = sa.table(
    "license_products", sa.column("id", sa.Integer), sa.column("code", sa.String), sa.column("name", sa.String), sa.column("kind", sa.String),
    sa.column("unit", sa.String), sa.column("unit_label", sa.String), sa.column("description", sa.Text), sa.column("features", sa.JSON),
    sa.column("modules", sa.JSON), sa.column("prices", sa.JSON), sa.column("annual_discount_pct", sa.Float), sa.column("min_quantity", sa.Integer),
    sa.column("max_quantity", sa.Integer), sa.column("requires", sa.JSON), sa.column("limits", sa.JSON), sa.column("trial_days", sa.Integer),
    sa.column("is_active", sa.Boolean), sa.column("sort_order", sa.Integer), sa.column("created_at", sa.DateTime), sa.column("updated_at", sa.DateTime),
    sa.column("brt_id", sa.String),
)
_editions = sa.table(
    "license_editions", sa.column("id", sa.Integer), sa.column("code", sa.String), sa.column("name", sa.String), sa.column("description", sa.Text),
    sa.column("items", sa.JSON), sa.column("discount_pct", sa.Float), sa.column("trial_days", sa.Integer), sa.column("highlight", sa.Boolean),
    sa.column("is_active", sa.Boolean), sa.column("sort_order", sa.Integer), sa.column("created_at", sa.DateTime), sa.column("brt_id", sa.String),
)
_settings = sa.table("licensing_settings", sa.column("id", sa.Integer), sa.column("currencies", sa.JSON), sa.column("default_currency", sa.String),
                     sa.column("support_pct", sa.Float))
_subs = sa.table("tenant_subscriptions", sa.column("id", sa.Integer), sa.column("tenant_id", sa.Integer), sa.column("currency", sa.String))
_lines = sa.table("subscription_lines", sa.column("subscription_id", sa.Integer), sa.column("unit_price", sa.Float))
_events = sa.table("license_events", sa.column("tenant_id", sa.Integer), sa.column("action", sa.String), sa.column("summary", sa.String),
                   sa.column("detail", sa.JSON), sa.column("actor", sa.String), sa.column("at", sa.DateTime), sa.column("brt_id", sa.String))


def _id(bind, table: str) -> str:
    """A new row's BRT_ID from the register the app uses (app/brt_id.py)."""
    from app import brt_id

    return brt_id.mint(bind, table)[0]


def _usd(prices):
    return {"USD": prices["USD"]} if isinstance(prices, dict) and prices.get("USD") is not None else {}


def upgrade() -> None:
    from app.crm_core.subscription_service import (
        CURRENCY,
        DEFAULT_EDITIONS,
        DEFAULT_PRODUCTS,
        RETIRED_EDITIONS,
        RETIRED_PRODUCTS,
        SUPPORT_PCT,
    )

    with op.batch_alter_table("licensing_settings") as batch:
        batch.add_column(sa.Column("support_pct", sa.Float(), nullable=True))
    with op.batch_alter_table("tenant_subscriptions") as batch:
        batch.add_column(sa.Column("support_pct", sa.Float(), nullable=True))

    bind = op.get_bind()
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    bind.execute(_settings.update().values(currencies=[CURRENCY], default_currency=CURRENCY, support_pct=SUPPORT_PCT))

    existing = {r.code: r for r in bind.execute(sa.select(_products.c.id, _products.c.code, _products.c.prices))}
    if not existing:
        return  # a fresh platform: ensure_catalog lays the price list down on first use
    for order, p in enumerate(DEFAULT_PRODUCTS):
        values = {"name": p["name"], "kind": p["kind"], "unit": p["unit"], "unit_label": p["unit_label"], "description": p["description"],
                  "features": p.get("features") or [], "modules": p.get("modules") or [], "prices": p["prices"],
                  "annual_discount_pct": p.get("annual_discount_pct", 0), "max_quantity": p.get("max_quantity"), "requires": p.get("requires") or [],
                  "limits": p.get("limits") or {}, "trial_days": p.get("trial_days", 0), "is_active": True, "sort_order": order, "updated_at": now}
        if p["code"] in existing:
            bind.execute(_products.update().where(_products.c.code == p["code"]).values(**values))
        else:
            bind.execute(_products.insert().values(code=p["code"], min_quantity=1, created_at=now, brt_id=_id(bind, "license_products"), **values))
    known = {p["code"] for p in DEFAULT_PRODUCTS}
    for code, row in existing.items():
        if code in known:
            continue
        values = {"prices": _usd(row.prices), "updated_at": now}
        if code in RETIRED_PRODUCTS:
            values["is_active"] = False
            values["sort_order"] = 100 + RETIRED_PRODUCTS.index(code)  # listed after the price list
        bind.execute(_products.update().where(_products.c.code == code).values(**values))

    editions = {r.code for r in bind.execute(sa.select(_editions.c.code))}
    for order, e in enumerate(DEFAULT_EDITIONS):
        values = {"name": e["name"], "description": e["description"], "items": e["items"], "discount_pct": e.get("discount_pct", 0),
                  "trial_days": e.get("trial_days", 0), "highlight": bool(e.get("highlight")), "is_active": True, "sort_order": order}
        if e["code"] in editions:
            bind.execute(_editions.update().where(_editions.c.code == e["code"]).values(**values))
        else:
            bind.execute(_editions.insert().values(code=e["code"], created_at=now, brt_id=_id(bind, "license_editions"), **values))
    bind.execute(_editions.update().where(_editions.c.code.in_(RETIRED_EDITIONS)).values(is_active=False))

    moved = list(bind.execute(sa.select(_subs.c.id, _subs.c.tenant_id, _subs.c.currency).where(_subs.c.currency != CURRENCY)))
    for sub in moved:
        bind.execute(_subs.update().where(_subs.c.id == sub.id).values(currency=CURRENCY))
        bind.execute(_lines.update().where(_lines.c.subscription_id == sub.id).values(unit_price=None))
        bind.execute(_events.insert().values(tenant_id=sub.tenant_id, action="updated", actor="price list 2026-11", at=now, brt_id=_id(bind, "license_events"),
                                             summary=f"Contract moved from {sub.currency} to {CURRENCY} - the USD list prices apply",
                                             detail={"before": sub.currency, "after": CURRENCY}))
    bind.execute(_events.insert().values(tenant_id=None, action="catalog", actor="price list 2026-11", at=now, detail={"support_pct": SUPPORT_PCT},
                                         brt_id=_id(bind, "license_events"),
                                         summary="Price list 2026-11: Essentials $98, Professional $126, Enterprise $184, dedicated cell $224 "
                                                 "per user / month; licence and installation free; support 15%; USD only"))


def downgrade() -> None:
    with op.batch_alter_table("tenant_subscriptions") as batch:
        batch.drop_column("support_pct")
    with op.batch_alter_table("licensing_settings") as batch:
        batch.drop_column("support_pct")
