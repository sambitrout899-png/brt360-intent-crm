"""Capability registry: what the platform can do, looked up by name.

Each module that carries out intents lists them in its own BUILDERS
({intent code: step builder}); the intent API, Flow Studio, the agent and
the function map ask this registry instead of importing those modules.
When a module later moves into a service of its own, its entries become
calls to that service and none of the callers change.

A code listed by two modules is an error at start, not a silent overwrite.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from typing import Any

StepBuilder = Callable[..., list[Any]]  # (db, tenant_id, execution_id, entities) -> [SagaStep]

# Modules that provide intents. A new actions module is added here.
PROVIDERS = (
    "app.orchestration.actions",
    "app.orchestration.actions_l2q",
    "app.orchestration.actions_o2a",
    "app.orchestration.actions_t2r",
    "app.orchestration.actions_identity",
    "app.orchestration.actions_site",
    "app.orchestration.actions_prospect",
    "app.orchestration.actions_feasibility",
    "app.orchestration.actions_fulfillment",
    "app.orchestration.actions_lifecycle",
    "app.orchestration.actions_c360",
    "app.orchestration.actions_sales",
    "app.orchestration.actions_config",
    "app.orchestration.actions_configurator",
    "app.orchestration.actions_om",
    "app.orchestration.actions_comm",
    "app.orchestration.actions_pages",
    "app.orchestration.actions_b2c",
    "app.orchestration.fulfillment_engine",
    "app.orchestration.actions_inventory",
    "app.orchestration.actions_mobile",
    "app.orchestration.actions_bulk",
    "app.orchestration.actions_records",
    "app.orchestration.actions_product_master",
    "app.orchestration.actions_svcops",
    "app.orchestration.actions_revision",
    "app.orchestration.actions_materials",
    "app.orchestration.actions_performance",
)

# Named services one module offers the others - looked up here, not imported (module:function).
SERVICES = {
    # where a customer stands in the sales chain (lead, opportunity, quote, order and their stages) - the agent's goal planner
    "crm.sales_world": "app.crm_core.sales_world:world",
    # what an action sets off - for the end-to-end check of an action run on its own (orchestration/journey_check.py)
    "flows.after_intent": "app.orchestration.flow_engine:flows_for_intent",
    "fulfillment.started_by": "app.orchestration.fulfillment_engine:started_by_intents",
    # the sample map's network, served by the simulated GIS in the Integration Hub
    "gis.sample_network": "app.crm_core.gis_service:sample_network",
    # the command bar's catalog: the phrasings the model is trained on, and what questions it answers
    "training.command_examples": "app.crm_core.training_reasoning:catalog_examples",
    "answers.vocabulary": "app.analytics.answers:vocabulary",
    # and after the sale: orders, installed services, mobile lines, open tickets and work orders, unpaid invoices
    "telecom.service_world": "app.crm_core.service_world:world",
    # a question answered from the tenant's data, KPIs, predictions and telecom knowledge (Ask anything)
    "answers.answer": "app.analytics.answers:answer",
    # the same question, read for the records it is about - every one of them (the autopilot acts on each)
    "answers.targets": "app.analytics.answers:targets",
    # Flow Studio's Call external API steps (the Integration Hub)
    "hub.flow_call": "app.hub.outbound:flow_call",
    "hub.flow_wait": "app.hub.outbound:flow_wait",
    "hub.operations": "app.hub.outbound:operations",
    "hub.flow_messages": "app.hub.outbound:flow_messages",  # the calls a flow run made, for its story
    "hub.flow_assist": "app.hub.flow_assist:suggest",  # Flow Studio's integration assistant: operation, mapping, reply
    "hub.flow_assist_create": "app.hub.flow_assist:create_operation",
    # the flow run log (orchestration/flow_logs.py) - read by the audit trail
    "flow.audit_rows": "app.orchestration.flow_logs:audit_rows",
    "flow.run_story": "app.orchestration.flow_logs:run_story",
    "flow.runs_of": "app.orchestration.flow_logs:runs_of",
    "flow.audit_chain_source": "app.orchestration.flow_logs:chain_source",
    # change control (orchestration/change_control.py) for objects edited outside Flow Studio - the Page Designer's pages
    "change.working": "app.orchestration.change_control:working",
    "change.save": "app.orchestration.change_control:save",
    "change.check_free": "app.orchestration.change_control:check_free",
    "change.lock_of": "app.orchestration.change_control:lock_of",
    # Material Management (a module of its own) in the order journeys: the automatic hooks (reserve / issue / install / release),
    # the fulfilment plan's material steps, the order's Materials panel (crm_core/material_orders.py)
    "materials.order_event": "app.crm_core.material_orders:order_event",
    "materials.fulfillment_step": "app.crm_core.material_orders:fulfillment_step",
    "materials.order_view": "app.crm_core.material_orders:order_view",
    # whether a party has orders - INT-29 won't change the prospect type of a party that has them
    "orders.party_has_orders": "app.crm_core.order_service:party_has_orders",
    # whether a user may run an intent on a record (None) or why not - Customer 360's next best actions
    "intents.availability": "app.intent_engine.intent_registry:availability",
    # every intent of the tenant (built-in and its own flows) - the Page Designer's buttons for a record
    "intents.all": "app.intent_engine.intent_registry:all_intents",
    # the tenant's price lists as {id: name} - Admin -> Master data picks a customer's price list from them
    "pricing.price_list_names": "app.crm_core.process_service:price_list_names",
    # the service duration a customer asked for on a quote (else its opportunity), in months - the order's contract term
    "sales.service_term": "app.crm_core.process_service:service_term_of",
    # a process switch as the Functional Map in use sets it (None = not set) - the B2C sales path
    "map.process_option": "app.orchestration.function_map:process_option",
    # the fields an intent takes - the CSR desk fills those it knows about the caller
    "flow.intent_inputs": "app.orchestration.flow_schema:intent_inputs",
    # a call to a simulated outside system, logged in the Integration Hub - the Product Master publishes to Billing and Provisioning
    "stub.exchange": "app.integration.stub_systems:exchange",
    "stub.keep_failure": "app.integration.stub_systems:keep_failure",
    # the Product Master's catalog sync: a real system through an Integration Hub operation, and BRT 360's own Inventory
    "hub.call": "app.hub.outbound:call",
    "inventory.catalog_types": "app.crm_core.inventory_service:catalog_types",
    "inventory.catalog_type": "app.crm_core.inventory_service:catalog_type",
    # run a structured intent through the whole pipeline (permissions, flows, audit) - a page's change made as its intent
    "intents.run": "app.experience.routes_intent:run_structured",
    # quote and order revisions (crm_core/deal_revision.py): a quote's next version, what the sales steps report back,
    # the number every version of a quote shares
    "revision.revise_quote": "app.crm_core.deal_revision:revise_quote",
    "revision.on_quote_decided": "app.crm_core.deal_revision:on_quote_decided",
    "revision.on_presales": "app.crm_core.deal_revision:on_presales",
    "revision.label": "app.crm_core.deal_revision:label",
    "revision.buttons": "app.crm_core.deal_revision:buttons",
    "revision.prefill": "app.crm_core.deal_revision:prefill",
    # whether a user may open a home dashboard (analytics/role_dashboards.py) - the sales dashboard's own API asks it
    "dashboards.allowed": "app.analytics.role_dashboards:allowed",
    # INT-13's identity check through the connected KYC provider (crm_core/kyc_service.py) - None when there is none
    "kyc.provider_check": "app.crm_core.kyc_service:provider_check",
}


def service(name: str) -> Callable[..., Any]:
    module, _, fn = SERVICES[name].partition(":")
    return getattr(importlib.import_module(module), fn)


_steps: dict[str, StepBuilder] = {}
_provider_of: dict[str, str] = {}


def _load() -> dict[str, StepBuilder]:
    if not _steps:
        steps: dict[str, StepBuilder] = {}
        for name in PROVIDERS:
            for code, builder in importlib.import_module(name).BUILDERS.items():
                if code in steps:
                    raise RuntimeError(f"{code} is provided by both {_provider_of[code]} and {name}")
                steps[code] = builder
                _provider_of[code] = name
        _steps.update(steps)
    return _steps


def step_builder(code: str | None) -> StepBuilder | None:
    """The function that builds this intent's steps, or None if no module
    carries it out (it may still be a Flow Studio flow)."""
    return _load().get(code or "")


def has_steps(code: str | None) -> bool:
    return step_builder(code) is not None


def intent_codes() -> frozenset[str]:
    return frozenset(_load())


def provider_of(code: str) -> str | None:
    """The module that carries out this intent."""
    _load()
    return _provider_of.get(code)
