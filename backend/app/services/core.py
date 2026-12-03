"""The core service: what isn't split out - sign-in and users, organization and
access, CRM, Customer 360, orders, fulfilment, inventory, field service,
communications, analytics, admin settings and licensing (telecom-core, in
the plan's words: split further only where load or a team needs it).

In production the api container runs it like any other service
(BRT_SERVICE=core, app/services/split_app.py) and the web container sends it
every /api path no other service claims. app/main.py - everything in one
app - is for development and the tests.
"""

from __future__ import annotations

from fastapi import APIRouter


def routers() -> list[APIRouter]:
    from app.experience import (
        routes_admin,
        routes_analytics,
        routes_architecture,
        routes_auth,
        routes_c360,
        routes_campaigns,
        routes_comms,
        routes_crm,
        routes_csr,
        routes_field_app,
        routes_field_service,
        routes_fulfillment,
        routes_gis,
        routes_kyc,
        routes_lead_tracking,
        routes_performance,
        routes_inventory,
        routes_inventory_sync,
        routes_licensing,
        routes_master_data,
        routes_mobile,
        routes_modules,
        routes_order_mgmt,
        routes_org,
        routes_portal,
        routes_report_design,
        routes_security_tests,
        routes_svcops,
        routes_revisions,
        routes_tenants,
    )

    return [
        routes_auth.router, routes_crm.router, routes_admin.router, routes_tenants.router,
        routes_org.router, routes_org.access_router, routes_c360.router, routes_c360.admin_router,
        routes_field_service.router, routes_order_mgmt.router, routes_order_mgmt.admin_router,
        routes_fulfillment.router, routes_fulfillment.admin_router, routes_inventory.router, routes_inventory.presales_router,
        routes_comms.router, routes_comms.admin_router, routes_analytics.router, routes_inventory_sync.router, routes_modules.router,
        routes_licensing.platform_router, routes_licensing.router, routes_mobile.router, routes_report_design.router,
        routes_security_tests.router, routes_master_data.router, routes_campaigns.router, routes_architecture.router,
        routes_portal.router, routes_portal.admin_router, routes_csr.router, routes_svcops.router, routes_revisions.router,
        routes_gis.router, routes_lead_tracking.router, routes_performance.router,  # Performance & Incentives: its own licence, served by the core container
        routes_kyc.router,  # KYC from the provider: Add a prospect / Add a consumer filled from a KYC lookup
        routes_field_app.router,  # the mobile app (/m) for sales executives and field delivery agents
    ]
