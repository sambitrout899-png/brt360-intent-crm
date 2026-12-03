"""Module boundaries: which module every file belongs to, and which other
modules it may use.

The code is laid out by layer (crm_core = services, experience = routes,
models = tables); the services it will split into later are cut by
business area. This map is that cut. Each file belongs to exactly one
module (first matching pattern wins); a module may import itself, the
chassis and the modules in its `uses`. Everything else is a boundary
crossing - the work list for splitting the module out. Intents and Flow
Studio reach domains through app/capabilities.py, not by import.

tests/test_boundaries.py fails on a crossing that isn't in
tests/boundary_exceptions.txt, and on an entry there that is gone (so the
list only shrinks). After removing a crossing on purpose:

    python -m app.boundaries --write

Patterns are dotted paths under app/, matched with fnmatch.
"""

from __future__ import annotations

import ast
import fnmatch
import pathlib
import sys
from dataclasses import dataclass

APP = pathlib.Path(__file__).resolve().parent
EXCEPTIONS = APP.parent / "tests" / "boundary_exceptions.txt"


@dataclass(frozen=True)
class Module:
    name: str
    files: tuple[str, ...]
    uses: tuple[str, ...] = ()


# The future services (architecture plan, section "Target services"), in
# matching order: a file goes to the first module with a matching pattern.
MODULES: tuple[Module, ...] = (
    # What every service gets: settings, database, token checks, tenant
    # scope, ids, metrics, events out, licensing, the capability registry.
    Module("chassis", (
        "config", "db", "auth", "tenancy", "rls", "observability", "timeutils", "brt_id", "system_fields", "etom",
        "capabilities", "boundaries", "licensing", "service", "ratelimit", "services", "documents", "report_design", "experience.routes_report_design", "password_policy", "secret_box", "outbound_guard", "governance", "crm_core.contact_format", "crm_core.batch", "",
        "data_intelligence.event_bus", "data_intelligence", "models.auth", "models.tenant",
        "schemas", "experience", "orchestration", "intent_engine", "crm_core", "integration",
        "experience.routes_modules", "crm_core.subscription_service", "models.subscriptions",
    )),
    # Wires everything together - the one place allowed to import it all
    # (app.models gathers every table for the migrations).
    # The security assessment (orchestration/security_tests.py) serves the whole platform in its sandbox - so it is assembly too.
    Module("assembly", ("main", "seed", "scheduler", "models", "services.split_app", "services.training_app", "services.core",
                        "orchestration.security_tests", "orchestration.security_catalog", "experience.routes_security_tests", "models.security_tests",
                        "architecture", "models.architecture", "experience.routes_architecture")),
    Module("audit", ("data_intelligence.audit", "crm_core.audit_*", "models.audit_chain")),
    Module("ai", ("crm_core.llm", "crm_core.ai_settings_service", "models.ai_settings", "services.ai_*")),
    Module("notification", (
        "crm_core.notice_service", "crm_core.notification_*", "integration.notification_adapter", "experience.routes_notices",
        "models.notifications", "services.notification",
    ), uses=("audit", "identity", "metadata")),  # metadata: a record's owner, for "owner" audiences
    Module("identity", (
        "access", "crm_core.identity_service", "crm_core.login_*", "crm_core.access_service", "crm_core.org_policy",
        "models.identity", "models.org", "experience.routes_auth", "experience.routes_org",
        "experience.routes_tenants", "experience.routes_licensing", "schemas.auth", "schemas.org", "orchestration.actions_identity",
    ), uses=("audit",)),
    # Page Designer, custom records and fields, the generic record APIs,
    # record lifecycles and approvals.
    Module("metadata", (
        "crm_core.page_service", "crm_core.page_records", "crm_core.custom_record_service", "crm_core.custom_field_service",
        "crm_core.joined_fields", "crm_core.page_er", "crm_core.page_versions", "crm_core.page_assist", "crm_core.field_removal",
        "crm_core.attribute_service", "crm_core.record_*", "crm_core.lifecycle_service",
        "crm_core.approval_service", "crm_core.approval_setup", "models.pages", "models.custom_*", "models.attributes",
        "models.lifecycle", "models.approval", "experience.routes_pages", "experience.routes_custom_records",
        "experience.routes_records", "experience.routes_admin", "schemas.custom_records", "schemas.admin",
        "orchestration.actions_pages", "orchestration.actions_lifecycle", "orchestration.actions_records", "services.metadata",
    ), uses=("identity", "audit", "ai")),
    # Catalog, Product Modeller, configurator, pricing.
    Module("product", (
        "crm_core.catalog_service", "crm_core.catalog_sync", "crm_core.product_*", "crm_core.configurator", "crm_core.price_formula",
        "crm_core.model_lifecycle", "crm_core.model_guidance", "crm_core.instance_service", "models.catalog", "models.product_*",
        "experience.routes_catalog", "experience.routes_product_*", "experience.routes_configurator",
        "schemas.catalog", "orchestration.actions", "orchestration.actions_config",
        "orchestration.actions_configurator", "orchestration.actions_product_master", "integration.tmf620_adapter", "services.product",
    ), uses=("metadata", "audit", "ai", "identity")),  # identity: who may open the Catalog page (Admin -> Roles)
    # BRT Integration Manager: loads and the Integration Hub. A published service runs through the intent pipeline, and a
    # reply can continue a waiting flow - so it uses them; they reach it only through the capability registry.
    Module("bim", ("crm_core.bim_service", "models.bim", "experience.routes_bim", "services.bim", "hub", "hub.*", "models.integration_hub",
                   "experience.routes_hub", "experience.routes_gateway", "integration.stub_systems", "integration.stub_gis",
                   "integration.stub_kyc", "integration.stub_vendor"), uses=("product", "metadata", "ai", "intent", "flow", "identity", "audit", "crm")),
    # Material Management: materials, stock, purchasing - and the materials of the order journeys, which reach it only through
    # the capability registry (materials.order_event / fulfillment_step / order_view); it reads the orders it serves.
    Module("materials", (
        "crm_core.material_*", "models.materials", "experience.routes_materials",
        "orchestration.actions_materials", "services.materials",
    ), uses=("telecom", "crm", "product", "identity", "audit", "notification", "metadata", "ai", "intent", "bim")),  # bim: vendors through the Integration Hub
    # Performance & Incentives: one index per seller, engineer, partner and vendor, and pay on it. Reads the work the other
    # modules record (orders, quotes, tickets, job cards, geo-fence stamps, stock movements, invoices, surveys).
    Module("performance", (
        "crm_core.performance_*", "models.performance", "experience.routes_performance",
        "orchestration.actions_performance", "services.performance",
    ), uses=("telecom", "crm", "materials", "product", "identity", "audit", "notification", "metadata", "ai", "intent")),
    Module("training", (
        "crm_core.training_*", "models.training", "experience.routes_training*", "schemas.training", "services.training*",
    ), uses=("identity", "notification", "metadata", "ai")),
    # Leads, accounts, opportunities, quotes.
    Module("crm", (
        "crm_core.lead_service", "crm_core.account_service", "crm_core.quote_*", "crm_core.customer_overview", "crm_core.sales_world",
        "crm_core.dashboard_service", "models.crm", "models.accounts", "models.quote_docs",
        "experience.routes_crm", "schemas.crm", "orchestration.actions_l2q", "orchestration.actions_prospect",
        "orchestration.actions_sales", "integration.party_adapter", "integration.address_adapter",
        "integration.document_adapter",
        # KYC from the provider (through the Integration Hub): a prospect's / consumer's details filled from a lookup
        "crm_core.kyc_service", "experience.routes_kyc",
    ), uses=("identity", "metadata", "product", "audit", "notification", "ai", "bim")),  # bim: outside systems through the Integration Hub
    # Orders, fulfilment, inventory, field service, assets, tickets, SLAs,
    # communications billing - telecom-core until load or a team needs it split.
    Module("telecom", (
        "crm_core.campaign_service", "models.campaigns", "experience.routes_campaigns", "crm_core.portal_service", "crm_core.portal_selfcare", "models.portal", "experience.routes_portal", "crm_core.csr_service", "models.csr", "experience.routes_csr", "crm_core.order_service", "crm_core.om_service", "crm_core.b2c_order_service", "crm_core.abo_service", "crm_core.account_hierarchy", "crm_core.change_quote", "crm_core.master_data", "models.master_data",
        "experience.routes_master_data", "crm_core.service_world",
        # Service Management: network events, incidents, maintenance, problems, customer notifications
        "crm_core.svcops_*", "models.svcops", "experience.routes_svcops", "orchestration.actions_svcops",
        # Quote and order revisions: versions of a quote, changes found on site, reconciling the order in flight
        "crm_core.deal_revision", "models.revision", "experience.routes_revisions", "orchestration.actions_revision",
        # GIS & geo-fencing: zones, fibre routes, site positions, the field geo-fence
        "crm_core.gis_service", "models.gis", "experience.routes_gis",
        # Lead effort, cost and geography: who works a lead, for how long, at what cost, where it is
        "crm_core.lead_tracking_service", "models.lead_tracking", "experience.routes_lead_tracking",
        # the sales analyst on the pipeline and lead insights pages: insights, pivots and questions over every lead
        "crm_core.sales_analyst",
        # the mobile app for sales executives and field delivery agents (/m): leads, visits, jobs - offline-safe entries
        "crm_core.field_app", "models.field_app", "experience.routes_field_app",
        "crm_core.feasibility_service", "crm_core.b2c_journey", "crm_core.ponr_service", "crm_core.fs_*", "crm_core.field_service",
        "crm_core.inventory_*", "crm_core.network_guidance", "crm_core.sla_service", "crm_core.ticket_*", "crm_core.comm_*",
        "models.orders", "models.order_mgmt", "models.fulfillment*", "models.inventory", "models.field_service",
        "models.abo", "models.feasibility", "models.ponr", "models.sla", "models.assurance", "models.comms", "models.mobile",
        "experience.routes_order_mgmt", "experience.routes_fulfillment", "experience.routes_inventory*",
        "experience.routes_field_service", "experience.routes_comms", "experience.routes_mobile",
        "orchestration.actions_o2a", "orchestration.actions_t2r", "orchestration.actions_om",
        "orchestration.actions_b2c", "orchestration.actions_fulfillment", "orchestration.actions_inventory",
        "orchestration.actions_feasibility", "orchestration.actions_offering_order", "orchestration.actions_site",
        "orchestration.actions_comm", "orchestration.actions_mobile", "orchestration.fulfillment_*", "integration.*",
    ), uses=("crm", "product", "metadata", "identity", "audit", "notification", "ai", "bim")),  # bim: outside systems through the Integration Hub
    Module("c360", ("c360.*", "c360", "models.c360", "experience.routes_c360", "orchestration.actions_c360"),
           uses=("crm", "telecom", "product", "metadata", "identity", "ai")),
    Module("analytics", ("analytics.*", "analytics", "models.analytics", "experience.routes_analytics"),
           uses=("crm", "telecom", "product", "c360", "metadata", "identity", "ai")),
    # Flow Studio: flows, processes, the function map, test runs.
    Module("flow", (
        "orchestration.flow_*", "orchestration.process_*", "orchestration.function_map", "orchestration.use_cases", "orchestration.use_case_rollback", "models.use_cases",
        "crm_core.process_service", "crm_core.orchestration_mode_service", "crm_core.test_runner_service",
        "models.flows", "models.process", "models.orchestration_policy", "models.testing", "models.function_map",
        "models.change_control", "orchestration.change_control", "experience.routes_change",
        "orchestration.promotion", "experience.routes_promotion",
        "experience.routes_studio", "experience.routes_process", "experience.routes_function_map",
        "experience.routes_builder", "schemas.studio", "services.flow",
    ), uses=("metadata", "intent", "product", "identity", "audit", "notification", "ai")),  # product: a standing discount names its offering
    # The intent pipeline: understand, reason, plan, run (via the registry),
    # verify - and the agent and assistant built on it.
    Module("intent", (
        "intent_engine.*", "orchestration.*", "models.intent_*", "models.bulk_orders", "models.system_tests", "experience.routes_intent*", "experience.routes_bulk_orders",
        "experience.routes_system_tests",
        "experience.routes_agent", "experience.routes_assistant", "experience.routes_conflicts",
        "schemas.intent*", "services.intent",
    ), uses=("metadata", "identity", "audit", "notification", "ai")),
)

_BY_NAME = {m.name: m for m in MODULES}


def module_of(dotted: str) -> str | None:
    """'app.crm_core.bim_service' -> 'bim'."""
    rel = dotted.removeprefix("app.").removeprefix("app")
    for module in MODULES:
        if any(fnmatch.fnmatchcase(rel, pattern) for pattern in module.files):
            return module.name
    return None


def files() -> dict[str, pathlib.Path]:
    """Every module under app/, by dotted name."""
    out = {}
    for path in sorted(APP.rglob("*.py")):
        parts = path.relative_to(APP.parent).with_suffix("").parts
        if parts[-1] == "__init__":
            parts = parts[:-1]
        out[".".join(parts)] = path
    return out


def _imports(path: pathlib.Path, known: dict[str, pathlib.Path]) -> set[str]:
    """Every app.* module this file imports, at the top or inside functions.
    `from app.x import y` counts as app.x.y when that is a module."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
        if isinstance(node, ast.Import):
            found.update(a.name for a in node.names if a.name.startswith("app."))
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and (node.module or "").startswith("app"):
            for alias in node.names:
                sub = f"{node.module}.{alias.name}"
                found.add(sub if sub in known else node.module)
    return found


def allowed(src: str, dst: str) -> bool:
    return src == dst or dst == "chassis" or src == "assembly" or dst in _BY_NAME[src].uses


def crossings() -> tuple[set[str], list[str]]:
    """({"app.x.file -> module", ...} that cross a boundary, [unmapped files])."""
    found, unmapped = set(), []
    known = files()
    for dotted, path in known.items():
        src = module_of(dotted)
        if src is None:
            unmapped.append(dotted)
            continue
        for target in _imports(path, known):
            dst = module_of(target)
            if dst is not None and not allowed(src, dst):
                found.add(f"{dotted} -> {dst}")
    return found, unmapped


def recorded() -> set[str]:
    if not EXCEPTIONS.exists():
        return set()
    lines = EXCEPTIONS.read_text(encoding="utf-8").splitlines()
    return {line.strip() for line in lines if line.strip() and not line.startswith("#")}


def write() -> None:
    found, unmapped = crossings()
    if unmapped:
        sys.exit(f"Not in any module (add to MODULES): {', '.join(unmapped)}")
    header = (
        "# Boundary crossings that exist today (app/boundaries.py). Each line is a\n"
        "# file that imports a module it doesn't declare it uses. Remove lines by\n"
        "# removing the crossing; never add one by hand - rerun\n"
        "#   python -m app.boundaries --write\n"
    )
    EXCEPTIONS.write_text(header + "".join(f"{line}\n" for line in sorted(found)), encoding="utf-8")
    print(f"{len(found)} crossings written to {EXCEPTIONS}")


def summary() -> None:
    found, unmapped = crossings()
    pairs: dict[tuple[str, str], int] = {}
    for line in found:
        src_file, dst = line.split(" -> ")
        key = (module_of(src_file) or "?", dst)
        pairs[key] = pairs.get(key, 0) + 1
    for (src, dst), count in sorted(pairs.items(), key=lambda item: -item[1]):
        print(f"{src:>12} -> {dst:<12} {count:4} files")
    print(f"{len(found)} crossings; unmapped: {unmapped or 'none'}")


if __name__ == "__main__":
    write() if "--write" in sys.argv else summary()
