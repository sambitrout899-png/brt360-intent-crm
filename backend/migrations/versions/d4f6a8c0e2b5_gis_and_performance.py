"""GIS & geo-fencing (app/models/gis.py) and Performance & Incentives (app/models/performance.py).

- geo_zones, geo_points, geo_routes, geo_sites, geo_stamps, geo_settings: serviceable / build-on-demand / partner / no-go
  zones, PoPs and splice points, fibre routes, site positions, the engineers' geo-fenced stamps, the map's settings
- pi_payees, pi_schemes, pi_members, pi_periods, pi_scores, pi_measures, pi_statements: the performance index and incentives
- the licence product "performance_incentives" on a platform that already has a catalog (a fresh one gets it from ensure_catalog)

Revision ID: d4f6a8c0e2b5
Revises: c2e4a6f8d0b3
Create Date: 2026-11-30
"""

import datetime as dt

import sqlalchemy as sa
from alembic import op

revision = "d4f6a8c0e2b5"
down_revision = "c2e4a6f8d0b3"
branch_labels = None
depends_on = None


def _system(name: str) -> list:
    """Every table carries the BRT_ID and the system audit columns (app/brt_id.py)."""
    return [
        sa.Column("brt_id", sa.String(20), nullable=False),
        sa.Column("sys_created_at", sa.DateTime(), nullable=True),
        sa.Column("sys_created_by", sa.Integer(), nullable=True),
        sa.Column("sys_created_position_id", sa.Integer(), nullable=True),
        sa.Column("sys_department_id", sa.Integer(), nullable=True),
        sa.Column("sys_updated_at", sa.DateTime(), nullable=True),
        sa.Column("sys_updated_by", sa.Integer(), nullable=True),
        sa.UniqueConstraint("brt_id", name=f"uq_{name}_brt_id"),
    ]


def _tenant() -> sa.Column:
    return sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False)


def _table(name: str, *cols, index_tenant: bool = True) -> None:
    op.create_table(name, sa.Column("id", sa.Integer(), primary_key=True), _tenant(), *cols, *_system(name))
    if index_tenant:
        op.create_index(f"ix_{name}_tenant_id", name, ["tenant_id"])


_products = sa.table(
    "license_products", sa.column("id", sa.Integer), sa.column("code", sa.String), sa.column("name", sa.String), sa.column("kind", sa.String),
    sa.column("unit", sa.String), sa.column("unit_label", sa.String), sa.column("description", sa.Text), sa.column("features", sa.JSON),
    sa.column("modules", sa.JSON), sa.column("prices", sa.JSON), sa.column("annual_discount_pct", sa.Float), sa.column("min_quantity", sa.Integer),
    sa.column("max_quantity", sa.Integer), sa.column("requires", sa.JSON), sa.column("limits", sa.JSON), sa.column("trial_days", sa.Integer),
    sa.column("is_active", sa.Boolean), sa.column("sort_order", sa.Integer), sa.column("created_at", sa.DateTime), sa.column("updated_at", sa.DateTime),
    sa.column("brt_id", sa.String),
)


def upgrade() -> None:
    # ---------------- GIS
    _table("geo_zones",
           sa.Column("name", sa.String(150), nullable=False), sa.Column("kind", sa.String(20), nullable=False, server_default="serviceable"),
           sa.Column("reason", sa.String(150), nullable=False, server_default=""), sa.Column("partner_name", sa.String(150), nullable=False, server_default=""),
           sa.Column("polygon_json", sa.Text(), nullable=False, server_default="[]"), sa.Column("source", sa.String(20), nullable=False, server_default="manual"),
           sa.Column("external_id", sa.String(100), nullable=False, server_default=""), sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
           sa.Column("created_at", sa.DateTime(), nullable=False))
    _table("geo_points",
           sa.Column("kind", sa.String(20), nullable=False, server_default="splice"), sa.Column("code", sa.String(60), nullable=False, server_default=""),
           sa.Column("name", sa.String(150), nullable=False, server_default=""), sa.Column("lat", sa.Float(), nullable=False), sa.Column("lon", sa.Float(), nullable=False),
           sa.Column("inventory_ref", sa.String(100), nullable=False, server_default=""), sa.Column("source", sa.String(20), nullable=False, server_default="manual"),
           sa.Column("external_id", sa.String(100), nullable=False, server_default=""), sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
           sa.Column("created_at", sa.DateTime(), nullable=False))
    _table("geo_routes",
           sa.Column("name", sa.String(150), nullable=False, server_default=""), sa.Column("kind", sa.String(20), nullable=False, server_default="fibre"),
           sa.Column("points_json", sa.Text(), nullable=False, server_default="[]"), sa.Column("length_m", sa.Float(), nullable=False, server_default="0"),
           sa.Column("source", sa.String(20), nullable=False, server_default="manual"), sa.Column("external_id", sa.String(100), nullable=False, server_default=""),
           sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()), sa.Column("created_at", sa.DateTime(), nullable=False))
    _table("geo_sites",
           sa.Column("address_key", sa.String(400), nullable=False), sa.Column("address", sa.String(400), nullable=False, server_default=""),
           sa.Column("lat", sa.Float(), nullable=False), sa.Column("lon", sa.Float(), nullable=False), sa.Column("party_id", sa.Integer(), nullable=True),
           sa.Column("located_by", sa.String(20), nullable=False, server_default="map"), sa.Column("located_at", sa.DateTime(), nullable=False),
           sa.UniqueConstraint("tenant_id", "address_key", name="uq_geo_sites_address"))
    _table("geo_stamps",
           sa.Column("activity_id", sa.Integer(), nullable=False), sa.Column("user_id", sa.Integer(), nullable=True), sa.Column("event", sa.String(20), nullable=False),
           sa.Column("lat", sa.Float(), nullable=False), sa.Column("lon", sa.Float(), nullable=False), sa.Column("accuracy_m", sa.Float(), nullable=False, server_default="0"),
           sa.Column("distance_m", sa.Float(), nullable=True), sa.Column("inside", sa.Boolean(), nullable=True),
           sa.Column("fence_m", sa.Float(), nullable=False, server_default="150"), sa.Column("at", sa.DateTime(), nullable=False))
    op.create_index("ix_geo_stamps_activity_id", "geo_stamps", ["activity_id"])
    op.create_table("geo_settings", sa.Column("id", sa.Integer(), primary_key=True),
           sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False, unique=True),
           sa.Column("fence_radius_m", sa.Float(), nullable=False, server_default="150"), sa.Column("build_cost_per_m", sa.Float(), nullable=False, server_default="850"),
           sa.Column("currency", sa.String(3), nullable=False, server_default="INR"), sa.Column("max_own_build_m", sa.Float(), nullable=False, server_default="1000"),
           sa.Column("max_rf_km", sa.Float(), nullable=False, server_default="5"), sa.Column("gis_url", sa.String(400), nullable=False, server_default=""),
           sa.Column("last_sync_at", sa.DateTime(), nullable=True), sa.Column("sync_note", sa.String(400), nullable=False, server_default=""),
           *_system("geo_settings"))

    # ---------------- Performance & Incentives
    _table("pi_payees",
           sa.Column("kind", sa.String(20), nullable=False, server_default="staff"), sa.Column("user_id", sa.Integer(), nullable=True),
           sa.Column("name", sa.String(200), nullable=False), sa.Column("role_label", sa.String(120), nullable=False, server_default=""),
           sa.Column("circle", sa.String(80), nullable=False, server_default=""), sa.Column("tier", sa.String(40), nullable=False, server_default=""),
           sa.Column("vendor_id", sa.Integer(), nullable=True), sa.Column("employee_code", sa.String(40), nullable=False, server_default=""),
           sa.Column("gstin", sa.String(15), nullable=False, server_default=""), sa.Column("pan", sa.String(10), nullable=False, server_default=""),
           sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()), sa.Column("created_at", sa.DateTime(), nullable=False))
    op.create_index("ix_pi_payees_user_id", "pi_payees", ["user_id"])
    _table("pi_schemes",
           sa.Column("name", sa.String(150), nullable=False), sa.Column("family", sa.String(20), nullable=False, server_default="sales"),
           sa.Column("payee_kind", sa.String(20), nullable=False, server_default="staff"), sa.Column("period", sa.String(20), nullable=False, server_default="monthly"),
           sa.Column("kpis_json", sa.Text(), nullable=False, server_default="[]"), sa.Column("achievement_kpi", sa.String(40), nullable=False, server_default=""),
           sa.Column("index_floor", sa.Float(), nullable=False, server_default="70"), sa.Column("plan_amount", sa.Float(), nullable=False, server_default="0"),
           sa.Column("currency", sa.String(3), nullable=False, server_default="INR"), sa.Column("slabs_json", sa.Text(), nullable=False, server_default="[]"),
           sa.Column("cap_multiplier", sa.Float(), nullable=False, server_default="1.5"), sa.Column("kickers_json", sa.Text(), nullable=False, server_default="[]"),
           sa.Column("clawback_lock_in_days", sa.Integer(), nullable=False, server_default="180"),
           sa.Column("clawback_mrc_multiple", sa.Float(), nullable=False, server_default="1"),
           sa.Column("clawback_unpaid_days", sa.Integer(), nullable=False, server_default="90"),
           sa.Column("clawback_unpaid_pct", sa.Float(), nullable=False, server_default="10"),
           sa.Column("sla_offset_per_breach", sa.Float(), nullable=False, server_default="0"),
           sa.Column("approval_chain_json", sa.Text(), nullable=False, server_default="[]"), sa.Column("dispute_days", sa.Integer(), nullable=False, server_default="5"),
           sa.Column("gst_pct", sa.Float(), nullable=False, server_default="18"), sa.Column("tds_pct", sa.Float(), nullable=False, server_default="2"),
           sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()), sa.Column("created_at", sa.DateTime(), nullable=False))
    _table("pi_members",
           sa.Column("scheme_id", sa.Integer(), sa.ForeignKey("pi_schemes.id"), nullable=False), sa.Column("payee_id", sa.Integer(), sa.ForeignKey("pi_payees.id"), nullable=False),
           sa.Column("targets_json", sa.Text(), nullable=False, server_default="{}"), sa.Column("plan_amount", sa.Float(), nullable=True),
           sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()), sa.UniqueConstraint("scheme_id", "payee_id", name="uq_pi_members"))
    op.create_index("ix_pi_members_scheme_id", "pi_members", ["scheme_id"])
    _table("pi_periods",
           sa.Column("scheme_id", sa.Integer(), sa.ForeignKey("pi_schemes.id"), nullable=False), sa.Column("start", sa.Date(), nullable=False),
           sa.Column("end", sa.Date(), nullable=False), sa.Column("status", sa.String(20), nullable=False, server_default="open"),
           sa.Column("computed_at", sa.DateTime(), nullable=True), sa.Column("dispute_until", sa.Date(), nullable=True),
           sa.Column("closed_at", sa.DateTime(), nullable=True), sa.Column("paid_at", sa.DateTime(), nullable=True),
           sa.UniqueConstraint("scheme_id", "start", name="uq_pi_periods"))
    op.create_index("ix_pi_periods_scheme_id", "pi_periods", ["scheme_id"])
    _table("pi_scores",
           sa.Column("period_id", sa.Integer(), sa.ForeignKey("pi_periods.id"), nullable=False), sa.Column("payee_id", sa.Integer(), sa.ForeignKey("pi_payees.id"), nullable=False),
           sa.Column("index_value", sa.Float(), nullable=False, server_default="0"), sa.Column("achievement_pct", sa.Float(), nullable=False, server_default="0"),
           sa.Column("forecast_index", sa.Float(), nullable=True), sa.Column("rank", sa.Integer(), nullable=True),
           sa.Column("kpis_json", sa.Text(), nullable=False, server_default="[]"), sa.Column("computed_at", sa.DateTime(), nullable=False),
           sa.UniqueConstraint("period_id", "payee_id", name="uq_pi_scores"))
    op.create_index("ix_pi_scores_period_id", "pi_scores", ["period_id"])
    op.create_index("ix_pi_scores_payee_id", "pi_scores", ["payee_id"])
    _table("pi_measures",
           sa.Column("period_id", sa.Integer(), sa.ForeignKey("pi_periods.id"), nullable=False), sa.Column("payee_id", sa.Integer(), sa.ForeignKey("pi_payees.id"), nullable=False),
           sa.Column("kpi", sa.String(40), nullable=False), sa.Column("value", sa.Float(), nullable=False), sa.Column("note", sa.String(400), nullable=False, server_default=""),
           sa.Column("recorded_by", sa.Integer(), nullable=True), sa.Column("recorded_at", sa.DateTime(), nullable=False),
           sa.UniqueConstraint("period_id", "payee_id", "kpi", name="uq_pi_measures"))
    _table("pi_statements",
           sa.Column("number", sa.String(20), nullable=False), sa.Column("period_id", sa.Integer(), sa.ForeignKey("pi_periods.id"), nullable=False),
           sa.Column("payee_id", sa.Integer(), sa.ForeignKey("pi_payees.id"), nullable=False), sa.Column("index_value", sa.Float(), nullable=False, server_default="0"),
           sa.Column("achievement_pct", sa.Float(), nullable=False, server_default="0"), sa.Column("earned", sa.Float(), nullable=False, server_default="0"),
           sa.Column("adjustments_json", sa.Text(), nullable=False, server_default="[]"), sa.Column("payable", sa.Float(), nullable=False, server_default="0"),
           sa.Column("explain", sa.Text(), nullable=False, server_default=""), sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
           sa.Column("maker_id", sa.Integer(), nullable=True), sa.Column("approvals_json", sa.Text(), nullable=False, server_default="[]"),
           sa.Column("dispute_note", sa.Text(), nullable=False, server_default=""), sa.Column("payout_ref", sa.String(60), nullable=False, server_default=""),
           sa.Column("paid_at", sa.DateTime(), nullable=True), sa.Column("created_at", sa.DateTime(), nullable=False),
           sa.UniqueConstraint("period_id", "payee_id", name="uq_pi_statements"))
    op.create_index("ix_pi_statements_number", "pi_statements", ["number"])
    op.create_index("ix_pi_statements_period_id", "pi_statements", ["period_id"])
    op.create_index("ix_pi_statements_payee_id", "pi_statements", ["payee_id"])

    # ---------------- the licence product, on a platform that already has a catalog
    from app import brt_id
    from app.crm_core.subscription_service import DEFAULT_PRODUCTS

    bind = op.get_bind()
    codes = {r.code for r in bind.execute(sa.select(_products.c.code))}
    if codes and "performance_incentives" not in codes:
        p = next(x for x in DEFAULT_PRODUCTS if x["code"] == "performance_incentives")
        now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
        order = next(i for i, x in enumerate(DEFAULT_PRODUCTS) if x["code"] == "performance_incentives")
        bind.execute(_products.insert().values(
            code=p["code"], name=p["name"], kind=p["kind"], unit=p["unit"], unit_label=p["unit_label"], description=p["description"],
            features=p["features"], modules=p["modules"], prices=p["prices"], annual_discount_pct=p["annual_discount_pct"], min_quantity=1,
            max_quantity=None, requires=p["requires"], limits={}, trial_days=0, is_active=True, sort_order=order, created_at=now, updated_at=now,
            brt_id=brt_id.mint(bind, "license_products")[0]))


def downgrade() -> None:
    op.execute("DELETE FROM license_products WHERE code = 'performance_incentives'")
    for name in ("pi_statements", "pi_measures", "pi_scores", "pi_periods", "pi_members", "pi_schemes", "pi_payees",
                 "geo_settings", "geo_stamps", "geo_sites", "geo_routes", "geo_points", "geo_zones"):
        op.drop_table(name)
