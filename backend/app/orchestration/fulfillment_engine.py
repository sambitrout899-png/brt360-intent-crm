"""Fulfillment engine - layered COM / SOM / TOM order orchestration (see models/fulfillment_orders.py).

  design   validate_graph / preview / standard_graph - what the pattern designer uses
  receive  a CRM order -> the matching fulfillment pattern -> its COM order
  plan     each layer's orchestration plan: the designed one (deterministic) or
           one an LLM chose from the designed functions (llm), validated, with
           the designed plan as the fallback
  run      advance(): every task whose dependencies are done runs, under its own
           savepoint; a task may wait - for its child order (route to SOM / TOM),
           an engineer closing a work order, or an inventory response
  return   a child order completing completes the parent's routing task, so the
           order moves back up: TOM -> SOM -> COM
  fallout  a failed task holds its order in fallout until someone retries it,
           skips it or completes it by hand (resolve)
"""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy.orm import Session

from app.models.fulfillment_orders import LAYERS, PLAN_MODES, FulfillmentOrder, FulfillmentPattern, FulfillmentTask
from app.orchestration import flow_errors
from app.orchestration import fulfillment_functions as fx
from app.timeutils import utcnow

DONE = ("completed", "skipped")
OPERATORS = ("eq", "ne", "gt", "gte", "lt", "lte", "contains", "in", "empty", "not_empty")


def _j(text: str | None, default: Any) -> Any:
    try:
        value = json.loads(text) if text else default
    except ValueError:
        return default
    return default if value is None else value


# ================================================================== design


def load_graph(pattern: FulfillmentPattern) -> dict[str, Any]:
    graph = _j(pattern.graph_json, {})
    graph.setdefault("nodes", [])
    graph.setdefault("edges", [])
    return graph


def lane(graph: dict[str, Any], layer: str) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    """A layer's nodes and, per node, the nodes it waits for."""
    nodes = [n for n in graph.get("nodes") or [] if n.get("layer") == layer]
    ids = {n["id"] for n in nodes}
    deps: dict[str, list[str]] = {n["id"]: [] for n in nodes}
    for e in graph.get("edges") or []:
        if e.get("source") in ids and e.get("target") in ids:
            deps[e["target"]].append(e["source"])
    return nodes, deps


def topo(nodes: list[dict[str, Any]], deps: dict[str, list[str]]) -> list[str] | None:
    """Node ids in an order that respects the dependencies (left to right on ties); None if they loop."""
    pos = {n["id"]: (n.get("x", 0), n.get("y", 0)) for n in nodes}
    remaining = {k: set(v) for k, v in deps.items()}
    ordered: list[str] = []
    while remaining:
        ready = sorted((k for k, v in remaining.items() if not v), key=lambda k: pos.get(k, (0, 0)))
        if not ready:
            return None
        nxt = ready[0]
        ordered.append(nxt)
        remaining.pop(nxt)
        for v in remaining.values():
            v.discard(nxt)
    return ordered


def known_resources(db: Session, tenant_id: int) -> set[str]:
    """Resource types a step may ask inventory for: the standard ones and the tenant's own (Inventory item types)."""
    from app.crm_core import inventory_service
    from app.integration import inventory_adapter

    return set(inventory_adapter.LOGICAL_RESOURCES) | set(inventory_adapter.PHYSICAL_RESOURCES) | set(inventory_service.resource_types(db, tenant_id))


def validate_graph(graph: dict[str, Any], resources: set[str] | None = None) -> list[str]:
    from app.integration import inventory_adapter

    errors: list[str] = []
    nodes = graph.get("nodes") or []
    ids = [n.get("id") for n in nodes]
    if len(set(ids)) != len(ids) or not all(ids):
        errors.append("Every step needs its own id")
    by_id = {n.get("id"): n for n in nodes}
    known_resources = resources or (set(inventory_adapter.LOGICAL_RESOURCES) | set(inventory_adapter.PHYSICAL_RESOURCES))
    for n in nodes:
        name = n.get("label") or n.get("id")
        spec = fx.FUNCTIONS.get(n.get("function"))
        if n.get("layer") not in LAYERS:
            errors.append(f"'{name}' is in no lane - put it in COM, SOM or TOM")
            continue
        if spec is None:
            errors.append(f"'{name}' has an unknown function '{n.get('function')}'")
            continue
        if spec["layer"] not in ("*", n["layer"]):
            errors.append(f"'{name}' ({spec['label']}) belongs in the {spec['layer']} lane, not {n['layer']}")
        config = n.get("config") or {}
        if config.get("when_field") and (config.get("when_operator") or "eq") not in OPERATORS:
            errors.append(f"'{name}': unknown condition operator '{config.get('when_operator')}'")
        if n.get("function") == "provision_network" and config.get("element") not in fx.NETWORK_ELEMENTS:
            errors.append(f"'{name}': network element must be one of {', '.join(fx.NETWORK_ELEMENTS)}")
        if n.get("function") == "field_work_order" and (config.get("kind") or "installation") not in fx.WORK_ORDER_KINDS:
            errors.append(f"'{name}': work order kind must be one of {', '.join(fx.WORK_ORDER_KINDS)}")
        if spec.get("inventory") and config.get("resources"):
            raw = config["resources"] if isinstance(config["resources"], list) else str(config["resources"]).split(",")
            unknown = [r.strip() for r in raw if r.strip() and r.strip() not in known_resources]
            if unknown:
                errors.append(f"'{name}': unknown resource type(s) {', '.join(unknown)} - known: {', '.join(sorted(known_resources))}")
        if config.get("response") not in (None, "", "sync", "async"):
            errors.append(f"'{name}': response must be sync or async")
    for e in graph.get("edges") or []:
        a, b = by_id.get(e.get("source")), by_id.get(e.get("target"))
        if a is None or b is None:
            errors.append(f"Dependency {e.get('id')} points at a missing step")
        elif a.get("layer") != b.get("layer") and (
                {a.get("layer"), b.get("layer")} != {"SOM", "TOM"}
                or a.get("function", "").startswith("route_") or b.get("function", "").startswith("route_")):
            errors.append(f"'{a.get('label') or a['id']}' -> '{b.get('label') or b['id']}' crosses lanes - a lane hands over "
                          "through its Route step; only non-routing SOM and TOM tasks may depend on each other")
        elif a["id"] == b["id"]:
            errors.append(f"'{a.get('label') or a['id']}' can't wait for itself")
    for layer in LAYERS:
        lane_nodes, deps = lane(graph, layer)
        if lane_nodes and topo(lane_nodes, deps) is None:
            errors.append(f"The {layer} lane's dependencies go round in a circle")
    com = [n for n in nodes if n.get("layer") == "COM"]
    if not com:
        errors.append("The COM lane needs at least one step - customer order management receives the CRM order")
    for router, child, parent in (("route_to_som", "SOM", "COM"), ("route_to_tom", "TOM", "SOM")):
        count = sum(1 for n in nodes if n.get("function") == router)
        has_child = any(n.get("layer") == child for n in nodes)
        if has_child and count != 1:
            errors.append(f"The {child} lane has steps - the {parent} lane needs exactly one '{fx.FUNCTIONS[router]['label']}' step")
        if count and not has_child:
            errors.append(f"'{fx.FUNCTIONS[router]['label']}' routes to an empty {child} lane")
    # Model the start and completion of routing separately. A child may signal
    # its parent before it finishes, but cannot wait for its own route to finish.
    expanded = [{"id": i} for i in ids if i]
    waits = {i: [] for i in ids if i}
    for e in graph.get("edges") or []:
        if e.get("source") in waits and e.get("target") in waits:
            waits[e["target"]].append(e["source"])
    for n in nodes:
        child = (fx.FUNCTIONS.get(n.get("function")) or {}).get("route")
        if not child or not n.get("id"):
            continue
        start = f"__start__{n['id']}"
        while start in waits:
            start += "_"
        expanded.append({"id": start})
        waits[start] = waits[n["id"]]
        children = [c["id"] for c in nodes if c.get("layer") == child]
        waits[n["id"]] = [start, *children]
        for c in children:
            waits[c].append(start)
    if topo(expanded, waits) is None:
        errors.append("Dependencies would deadlock across the routing and task steps")
    return errors


def activate_after_install(graph: dict[str, Any]) -> dict[str, Any]:
    """Network activation once the installation is done and before the connectivity test (eTOM: Allocate & Install
    Resource -> Configure & Activate Resource -> Test Resource): the SOM activation step leaves the SOM chain (its
    neighbours link up) and waits for TOM's installation; TOM's tests wait for the activation. A plan without an
    installation or an activation is left as it is."""
    nodes = graph["nodes"]
    act = next((n["id"] for n in nodes if n["function"] == "activate_service" and n["layer"] == "SOM"), None)
    install = next((n["id"] for n in nodes if n["function"] == "field_work_order" and (n.get("config") or {}).get("kind") == "installation"), None)
    tests = [n["id"] for n in nodes if n["function"] == "field_work_order" and (n.get("config") or {}).get("kind") == "connectivity_test"]
    if act is None or install is None:
        return graph
    edges = graph["edges"]
    into = [e for e in edges if e["target"] == act]
    out = [e for e in edges if e["source"] == act]
    kept = [e for e in edges if e not in into and e not in out]
    kept += [{"id": f"e-{b['target']}", "source": a["source"], "target": b["target"]} for a in into for b in out]
    kept.append({"id": f"e-{act}-after-{install}", "source": install, "target": act})
    kept += [{"id": f"e-{t}-after-{act}", "source": act, "target": t} for t in tests]
    return {**graph, "edges": kept}


def standard_graph() -> dict[str, Any]:
    """The eTOM fixed-broadband pattern: COM registers billing and routes to SOM; SOM designs,
    assigns logical, reserves physical and routes to TOM; TOM installs, SOM activates the service in the
    network, TOM tests the connectivity and gets the acceptance signed; back in COM billing starts, assets
    are created, the order completes."""
    lanes = {
        "COM": [("c1", "sync_customer", {}), ("c2", "create_billing_account", {}), ("c3", "create_billing_profile", {}),
                ("c4", "route_to_som", {}), ("c5", "start_billing", {}), ("c6", "create_assets", {}), ("c7", "complete_order", {})],
        "SOM": [("s1", "design_service", {"resources": "service_id, circuit_id"}), ("s2", "assign_logical", {"resources": "ip_block, vlan"}),
                ("s3", "reserve_physical", {"resources": "port, ont"}), ("s4", "activate_service", {}), ("s5", "route_to_tom", {})],
        "TOM": [("t1", "field_work_order", {"kind": "installation", "subject": "Installation", "skills": "fiber_install", "duration_minutes": "180"}),
                ("t2", "field_work_order", {"kind": "connectivity_test", "subject": "Connectivity test", "duration_minutes": "60"}),
                ("t3", "field_work_order", {"kind": "acceptance", "subject": "Customer acceptance signing", "duration_minutes": "30"})],
    }
    return activate_after_install(_graph(lanes))


def mobile_graph(payment_type: str | None = None) -> dict[str, Any]:
    """The standard mobile activation (no field work - never an installation): COM registers billing and routes to SOM;
    SOM assigns the number (MSISDN) and pairs the SIM (ICCID / IMSI) from Inventory, provisions the subscriber in the
    HLR/HSS, an eSIM's profile on the SM-DP+, the plan's data policy on the PCRF/PCF and charging on the OCS (prepaid
    balance / postpaid credit limit), activates the line in the network and sends the welcome SMS; back in COM the asset
    is created - which brings the mobile line to life on the number and SIM reserved (comm_mobile.on_asset_installed) -
    billing starts and the order completes. With a payment type, the billing profile is set up prepaid / postpaid."""
    com: list[tuple[str, str, dict[str, Any]]] = [("c1", "sync_customer", {}), ("c2", "create_billing_account", {})]
    if payment_type:
        com.append(("c2b", "create_billing_profile", _profile_config(payment_type)))
    com += [("c3", "route_to_som", {}), ("c4", "create_assets", {}), ("c5", "start_billing", {}), ("c6", "complete_order", {})]
    return _graph({
        "COM": com,
        "SOM": [("s1", "assign_logical", {"resources": "phone_number"}), ("s2", "reserve_physical", {"resources": "sim"}),
                ("s3", "provision_network", {"element": "hlr_hss", "subject": "Provision subscriber in HLR/HSS"}),
                ("s4", "provision_network", {"element": "smdp", "subject": "Download eSIM profile (SM-DP+)",
                                             "when_field": "order.sim_type", "when_operator": "eq", "when_value": "esim"}),
                ("s5", "provision_network", {"element": "pcrf", "subject": "Provision data policy (PCRF/PCF)"}),
                ("s6", "provision_network", {"element": "ocs", "subject": "Set up charging (OCS)"}),
                ("s7", "activate_service", {}),
                ("s8", "provision_network", {"element": "welcome_sms", "subject": "Send welcome SMS"})],
    })


def _mobile_graph_2026_11_15(payment_type: str | None = None) -> dict[str, Any]:
    """The mobile plan as first shipped: number, SIM, activation."""
    com: list[tuple[str, str, dict[str, Any]]] = [("c1", "sync_customer", {}), ("c2", "create_billing_account", {})]
    if payment_type:
        com.append(("c2b", "create_billing_profile", _profile_config(payment_type)))
    com += [("c3", "route_to_som", {}), ("c4", "create_assets", {}), ("c5", "start_billing", {}), ("c6", "complete_order", {})]
    return _graph({"COM": com, "SOM": [("s1", "assign_logical", {"resources": "phone_number"}), ("s2", "reserve_physical", {"resources": "sim"}),
                                       ("s3", "activate_service", {})]})


def fwa_graph(segment: str, payment_type: str) -> dict[str, Any]:
    """5G / 4G fixed wireless access (home or office broadband over the radio network) - no fibre, no ONT, no exchange:
    COM registers the customer, billing account and a prepaid / postpaid billing profile and routes to SOM; SOM assigns
    radio capacity at the radio site serving the address and an IP and reserves the data SIM and the 5G / 4G router
    (CPE) from stock, then routes to TOM: a technician installs and positions the router (installation), SOM activates
    the SIM and the service on the radio network once it is installed, TOM tests the signal and speed (connectivity
    test) and the customer signs the acceptance - for a business and a consumer alike; back in COM billing starts,
    assets are created and the order completes."""
    lanes: dict[str, list[tuple[str, str, dict[str, Any]]]] = {
        "COM": [("c1", "sync_customer", {}), ("c2", "create_billing_account", {}), ("c3", "create_billing_profile", _profile_config(payment_type)),
                ("c4", "route_to_som", {}), ("c5", "start_billing", {}), ("c6", "create_assets", {}), ("c7", "complete_order", {})],
        "SOM": [("s1", "assign_logical", {"resources": "radio_capacity, ip_block"}), ("s2", "reserve_physical", {"resources": "sim, fwa_cpe"}),
                ("s3", "activate_service", {}), ("s4", "route_to_tom", {})],
        "TOM": [("t1", "field_work_order", {"kind": "installation", "subject": "5G/4G router installation", "skills": "wireless_install",
                                            "duration_minutes": "60"}),
                ("t2", "field_work_order", {"kind": "connectivity_test", "subject": "5G/4G signal and speed test", "skills": "wireless_install",
                                            "duration_minutes": "30"}),
                ("t3", "field_work_order", {"kind": "acceptance", "subject": "Customer acceptance signing", "duration_minutes": "15"})],
    }
    return activate_after_install(_graph(lanes))


def _fwa_graph_conditional(segment: str, payment_type: str, _as_shipped_2026_11_15: bool = False) -> dict[str, Any]:
    """The 5G / 4G plan as shipped 2026-11-15 and 2026-11-18: the field visit only when the configuration asked for a
    technician (a business unless it chose self-install, a consumer only when it chose a technician) and no acceptance."""
    # order.installation: "technician" / "self" / "" (not said) - installation_of(the configuration)
    visit = ({"when_field": "order.installation", "when_operator": "ne", "when_value": "self"} if segment == "B2B"
             else {"when_field": "order.installation", "when_operator": "eq", "when_value": "technician"})
    lanes: dict[str, list[tuple[str, str, dict[str, Any]]]] = {
        "COM": [("c1", "sync_customer", {}), ("c2", "create_billing_account", {}), ("c3", "create_billing_profile", _profile_config(payment_type)),
                ("c4", "route_to_som", {}), ("c5", "start_billing", {}), ("c6", "create_assets", {}), ("c7", "complete_order", {})],
        "SOM": [("s1", "assign_logical", {"resources": "radio_capacity, ip_block"}), ("s2", "reserve_physical", {"resources": "sim, fwa_cpe"}),
                ("s3", "activate_service", {}), ("s4", "route_to_tom", dict(visit))],
        "TOM": [("t1", "field_work_order", {"kind": "installation", "subject": "5G/4G router installation", "skills": "wireless_install",
                                            "duration_minutes": "60", **visit}),
                ("t2", "field_work_order", {"kind": "connectivity_test", "subject": "5G/4G signal and speed test", "skills": "wireless_install",
                                            "duration_minutes": "30", **visit})],
    }
    return _graph(lanes) if _as_shipped_2026_11_15 else activate_after_install(_graph(lanes))


# what each step of the change plan is for (order.change_operation - the asset-based operation of the change order)
_RECONFIGURE = "modify,product_change,relocate,number_portability,resume"
_BILLING_CHANGE = "modify,product_change,promotion_change,relocate,customer_transfer,number_portability"
_ENDING = "disconnect,terminate,port_out"


def change_graph() -> dict[str, Any]:
    """A change order of an installed service (asset-based ordering, INT-107): COM routes it to SOM; SOM changes the
    service in the network - an upgrade / downgrade, a product change, a move, a port-in, a resume - or gives its
    resources back (disconnect, terminate, port-out); a move sends a technician to install and test at the new site
    (TOM); back in COM billing takes the new monthly price and the order completes - which updates the installed asset
    (a new revision; a product change or a move closes it and installs its replacement). Suspend / resume / disconnect
    are told to the network and billing as the order completes."""
    som = [("s1", "release_resources", {"subject": "Release the service's resources", "when_field": "order.change_operation",
                                        "when_operator": "in", "when_value": _ENDING}),
           ("s2", "activate_service", {"subject": "Change the service in the network", "when_field": "order.change_operation",
                                       "when_operator": "in", "when_value": _RECONFIGURE}),
           ("s3", "route_to_tom", {"when_field": "order.change_operation", "when_operator": "eq", "when_value": "relocate"})]
    tom = [("t1", "field_work_order", {"kind": "installation", "subject": "Installation at the new site", "skills": "fiber_install",
                                       "duration_minutes": "120"}),
           ("t2", "field_work_order", {"kind": "connectivity_test", "subject": "Connectivity test", "duration_minutes": "30"})]
    return _graph({
        "COM": [("c1", "route_to_som", {}),
                ("c2", "start_billing", {"subject": "Update billing with the new price", "when_field": "order.change_operation",
                                         "when_operator": "in", "when_value": _BILLING_CHANGE}),
                ("c3", "complete_order", {})],
        "SOM": som,
        "TOM": tom,
    })


# the intents that make (or let go) a change order: Change an asset, Presales' feasible, the order from a change quote,
# the PO match, a revision, an AQ change quote ordered, a bulk change, Order Control approval
CHANGE_TRIGGERS = "INT-107, INT-159, INT-24, INT-40, INT-111, INT-115, INT-112, INT-25"


def _profile_config(payment_type: str) -> dict[str, Any]:
    if payment_type == "prepaid":  # paid up front: no bill run, a top-up / balance account
        return {"payment_type": "prepaid", "bill_media": "sms"}
    return {"payment_type": "postpaid", "frequency": "monthly", "payment_method": "bill_me", "bill_media": "email"}


def fixed_graph(segment: str, voip: bool, payment_type: str, _as_shipped_2026_11_13: bool = False) -> dict[str, Any]:
    """A fixed line (fibre broadband), with or without VoIP, for a business (B2B) or a consumer (B2C):
    COM registers the customer, billing account and a prepaid / postpaid billing profile and routes to SOM;
    SOM allocates in inventory (B2B also designs the service - service and circuit ids) - IP and VLAN, and for
    VoIP the phone number (and a SIP trunk for a business) - reserves the port and ONT and routes to TOM; TOM
    installs, SOM then activates the service in the network, TOM tests (the voice line too) and, for a business,
    gets the acceptance signed; back in COM billing starts, the assets are created and the order completes."""
    b2b = segment == "B2B"
    logical = "ip_block, vlan" + (", phone_number" if voip else "") + (", sip_trunk" if voip and b2b else "")
    som: list[tuple[str, str, dict[str, Any]]] = []
    if b2b:
        som.append(("s1", "design_service", {"resources": "service_id, circuit_id"}))
    som += [("s2", "assign_logical", {"resources": logical}), ("s3", "reserve_physical", {"resources": "port, ont"}),
            ("s4", "activate_service", {}), ("s5", "route_to_tom", {})]
    tom: list[tuple[str, str, dict[str, Any]]] = [
        ("t1", "field_work_order", {"kind": "installation", "subject": "Installation" + (" - fibre and voice" if voip else ""),
                                    "skills": "fiber_install", "duration_minutes": "180" if b2b else "120"})]
    if voip:
        tom.append(("t2", "field_work_order", {"kind": "connectivity_test", "subject": "Voice line test", "duration_minutes": "30"}))
    tom.append(("t3", "field_work_order", {"kind": "connectivity_test", "subject": "Connectivity test", "duration_minutes": "60" if b2b else "30"}))
    if b2b:
        tom.append(("t4", "field_work_order", {"kind": "acceptance", "subject": "Customer acceptance signing", "duration_minutes": "30"}))
    graph = _graph({
        "COM": [("c1", "sync_customer", {}), ("c2", "create_billing_account", {}), ("c3", "create_billing_profile", _profile_config(payment_type)),
                ("c4", "route_to_som", {}), ("c5", "start_billing", {}), ("c6", "create_assets", {}), ("c7", "complete_order", {})],
        "SOM": som,
        "TOM": tom,
    })
    return graph if _as_shipped_2026_11_13 else activate_after_install(graph)


# ================================================================== the out-of-the-box plans

SERVICE_TYPES = {"fixed": "Fixed line", "fixed_voip": "Fixed line with VoIP", "fixed_wireless": "5G/4G fixed wireless", "mobile": "Mobile"}
PAYMENT_TYPES = ("prepaid", "postpaid")
STANDARD_PRIORITY = 50  # below a tenant's own designs (100 by default): what a tenant designed itself still wins


def standard_patterns() -> list[dict[str, Any]]:
    """The fulfillment plans every tenant starts with: B2B / B2C fixed line, B2B / B2C fixed line with VoIP,
    and mobile - each prepaid and postpaid. Each fits its kind of service and payment for new orders; the
    admin edits, deactivates or replaces them like any other pattern (Admin -> Fulfillment)."""
    out = []
    for service in ("fixed", "fixed_voip"):
        for segment in ("B2B", "B2C"):
            for paid in PAYMENT_TYPES:
                voip = service == "fixed_voip"
                out.append({
                    "key": f"{segment.lower()}_{service}_{paid}", "name": f"{segment} {SERVICE_TYPES[service].lower()} - {paid}".replace("voip", "VoIP"),
                    "segment": segment, "service_type": service, "payment_type": paid,
                    "description": (f"Out-of-the-box plan for {segment} {SERVICE_TYPES[service].lower()} orders paid {paid}: billing registration "
                                    f"with a {paid} billing profile; " + ("service design, " if segment == "B2B" else "")
                                    + "IP / VLAN" + (", phone number" if voip else "") + (" and SIP trunk" if voip and segment == "B2B" else "")
                                    + " and port / ONT from inventory; installation in the field, then network activation, then"
                                    + (" voice line test," if voip else "") + " connectivity test" + (" and acceptance signing" if segment == "B2B" else "")
                                    + "; then billing starts, assets are created and the order completes.").replace("voip", "VoIP"),
                    "graph": fixed_graph(segment, voip, paid),
                })
    for segment in ("B2B", "B2C"):
        for paid in PAYMENT_TYPES:
            out.append({
                "key": f"{segment.lower()}_fixed_wireless_{paid}", "name": f"{segment} 5G/4G fixed wireless - {paid}", "segment": segment,
                "service_type": "fixed_wireless", "payment_type": paid,
                "description": f"Out-of-the-box plan for {segment} 5G / 4G fixed wireless (FWA) orders paid {paid}: billing registration with a "
                               f"{paid} billing profile; radio capacity at the radio site serving the address and an IP, the data SIM and the "
                               "5G / 4G router from stock - no fibre, no ONT; router installation in the field, then the SIM and service "
                               "activated on the radio network, then the signal and speed test and the customer's acceptance; then "
                               "billing starts, assets are created and the order completes.",
                "graph": fwa_graph(segment, paid)})
    for paid in PAYMENT_TYPES:
        out.append({"key": f"mobile_{paid}", "name": f"Mobile - {paid}", "segment": "", "service_type": "mobile", "payment_type": paid,
                    "description": f"Out-of-the-box plan for mobile orders paid {paid} (B2B and B2C): billing registration with a {paid} "
                                   "billing profile; the standard mobile activation - number and SIM paired from inventory, subscriber "
                                   "in the HLR/HSS, eSIM profile (SM-DP+) for an eSIM, data policy (PCRF/PCF), charging (OCS: prepaid "
                                   "balance / postpaid credit limit), network activation, welcome SMS - no installation or field work; "
                                   "the line becomes the asset, billing starts and the order completes.",
                    "graph": mobile_graph(paid)})
    out.append({"key": "change_installed_service", "name": "Change of an installed service", "segment": "", "service_type": "",
                "payment_type": "", "order_type": "change", "trigger_intents": CHANGE_TRIGGERS,
                "description": "Out-of-the-box plan for change orders of installed services (B2B and B2C, any service): an upgrade / "
                               "downgrade, product change, move, port-in or resume is changed in the network; a disconnect, "
                               "termination or port-out gives its resources back; a move gets an installation and a connectivity "
                               "test at the new site; billing takes the new price and the order completes, updating the installed "
                               "asset. Starts as soon as the change order is made (after Presales for a consumer's fixed-line move "
                               "or technical change, after the customer accepts a B2B change quote).",
                "graph": change_graph()})
    return out


def _apply_standard(p: FulfillmentPattern, spec: dict[str, Any]) -> None:
    p.name, p.description, p.segment = spec["name"], spec["description"], spec["segment"]
    p.service_type, p.payment_type, p.standard_key = spec["service_type"], spec["payment_type"], spec["key"]
    p.products, p.order_type, p.mode = "", spec.get("order_type", "new"), "deterministic"
    p.trigger_intents = spec.get("trigger_intents", "")
    p.priority = STANDARD_PRIORITY + (10 if spec["service_type"] == "mobile" else 0)
    p.graph_json = json.dumps(spec["graph"])


def ensure_standard(db: Session, tenant_id: int) -> int:
    """The out-of-the-box plans the tenant doesn't have yet - created active. One the admin changed is left as it is."""
    have = {k for (k,) in db.query(FulfillmentPattern.standard_key).filter(FulfillmentPattern.tenant_id == tenant_id,
                                                                            FulfillmentPattern.standard_key != "")}
    made = _upgrade_standard(db, tenant_id)
    for spec in standard_patterns():
        if spec["key"] in have:
            continue
        p = FulfillmentPattern(tenant_id=tenant_id, is_active=True)
        _apply_standard(p, spec)
        db.add(p)
        made += 1
    if made:
        db.flush()
    return made


def _steps(graph: dict[str, Any]) -> list[tuple[Any, ...]]:
    return sorted((n.get("id"), n.get("layer"), n.get("function"), json.dumps(n.get("config") or {}, sort_keys=True)) for n in graph.get("nodes") or [])


def _shape(graph: dict[str, Any]) -> tuple[Any, ...]:
    """A plan's steps and what waits for what - how an untouched out-of-the-box plan is recognised."""
    return (tuple(_steps(graph)), tuple(sorted((e.get("source"), e.get("target")) for e in graph.get("edges") or [])))


def _fwa_graph_2026_11_15(segment: str, payment_type: str) -> dict[str, Any]:
    """The 5G / 4G plan as first shipped: a consumer never got a technician, whatever the configuration said."""
    lanes: dict[str, list[tuple[str, str, dict[str, Any]]]] = {
        "COM": [("c1", "sync_customer", {}), ("c2", "create_billing_account", {}), ("c3", "create_billing_profile", _profile_config(payment_type)),
                ("c4", "route_to_som", {}), ("c5", "start_billing", {}), ("c6", "create_assets", {}), ("c7", "complete_order", {})],
        "SOM": [("s1", "assign_logical", {"resources": "radio_capacity, ip_block"}), ("s2", "reserve_physical", {"resources": "sim, fwa_cpe"}),
                ("s3", "activate_service", {})],
    }
    if segment == "B2B":
        lanes["SOM"].append(("s4", "route_to_tom", {}))
        lanes["TOM"] = [("t1", "field_work_order", {"kind": "installation", "subject": "5G/4G router set-up and signal test",
                                                    "skills": "wireless_install", "duration_minutes": "60"})]
    return _graph(lanes)


def _upgrade_standard(db: Session, tenant_id: int) -> int:
    """An out-of-the-box plan still exactly as an earlier release shipped it takes this release's version (a new
    version - orders already running keep theirs); one the admin changed is left as it is (Restore brings it)."""
    earlier: dict[str, list[Any]] = {}
    for s in ("B2B", "B2C"):
        for p in PAYMENT_TYPES:
            # 2026-11-19: the router is always installed, tested and accepted in the field
            earlier[f"{s.lower()}_fixed_wireless_{p}"] = [_shape(_fwa_graph_2026_11_15(s, p)), _shape(_fwa_graph_conditional(s, p, _as_shipped_2026_11_15=True)),
                                                          _shape(_fwa_graph_conditional(s, p))]
            for service, voip in (("fixed", False), ("fixed_voip", True)):  # 2026-11-18: network activation moved after the installation
                earlier[f"{s.lower()}_{service}_{p}"] = [_shape(fixed_graph(s, voip, p, _as_shipped_2026_11_13=True))]
    for p in PAYMENT_TYPES:
        earlier[f"mobile_{p}"] = [_shape(_mobile_graph_2026_11_15(p))]
    specs = {s["key"]: s for s in standard_patterns()}
    changed = 0
    for p in db.query(FulfillmentPattern).filter(FulfillmentPattern.tenant_id == tenant_id, FulfillmentPattern.standard_key.in_(list(earlier))):
        if _shape(_j(p.graph_json, {})) in earlier[p.standard_key] and _shape(_j(p.graph_json, {})) != _shape(specs[p.standard_key]["graph"]):
            _apply_standard(p, specs[p.standard_key])
            p.version += 1
            changed += 1
    if changed:
        db.flush()
    return changed


def restore_standard(db: Session, pattern: FulfillmentPattern) -> FulfillmentPattern:
    """An out-of-the-box plan back to how it came - a new version; orders already running keep theirs."""
    spec = next((s for s in standard_patterns() if s["key"] == pattern.standard_key), None)
    if spec is None:
        raise ValueError("This pattern isn't one of the out-of-the-box plans")
    _apply_standard(pattern, spec)
    pattern.version += 1
    db.flush()
    return pattern


def _graph(lanes: dict[str, list[tuple[str, str, dict[str, Any]]]]) -> dict[str, Any]:
    nodes, edges = [], []
    for row, (layer, steps) in enumerate(lanes.items()):
        for col, (node_id, function, config) in enumerate(steps):
            label = config.get("subject") or fx.FUNCTIONS[function]["label"]
            nodes.append({"id": node_id, "layer": layer, "function": function, "label": label, "x": 30 + col * 200, "y": 50 + row * 170,
                          "config": config, "mandatory": function.startswith("route_") or function == "complete_order"})
            if col:
                edges.append({"id": f"e-{node_id}", "source": steps[col - 1][0], "target": node_id})
    return {"nodes": nodes, "edges": edges}


# ================================================================== matching + order data


def order_data(db: Session, order) -> dict[str, Any]:
    """What a CRM order hands to orchestration: products, configuration, segment, site."""
    from app.crm_core import product_config_service as product_config
    from app.models.catalog import ProductOffering
    from app.models.crm import Party, Quote

    party = db.get(Party, order.party_id)
    products, technical, pricing = [], {}, {}
    for item in order.items:
        offering = db.get(ProductOffering, item.product_offering_id)
        products.append(offering.name if offering else f"#{item.product_offering_id}")
        attrs = product_config.order_item_attributes(db, item.id)
        if attrs is not None:
            pricing.update(attrs[0] or {})
            technical.update(attrs[1] or {})
    address = ""
    quote = db.get(Quote, order.quote_id) if order.quote_id else None
    if quote is not None and quote.opportunity is not None and quote.opportunity.config is not None:
        address = quote.opportunity.config.site_address or ""
    if not address:
        from app.models.order_mgmt import OmOrderDetail

        detail = db.query(OmOrderDetail).filter(OmOrderDetail.order_id == order.id).first()
        # a consumer order's site (where it is installed / served) - else where its equipment ships to
        address = getattr(detail, "installation_address", "") or getattr(detail, "ship_to_address", "") or ""
    segment = (order.profile.segment if order.profile else None) or (party.profile.segment if party and party.profile else None) or ""
    service_type = service_type_of(db, order)
    change = _change_of(db, order)
    return {"order": {"id": order.id, "type": order.order_type.value, "segment": segment, "monthly_price": order.monthly_price,
                      **change,
                      "contract_months": order.contract_months, "party_id": order.party_id, "party_name": party.name if party else "",
                      "service_account_id": order.service_account_id, "products": products, "technical": technical,
                      "pricing": pricing, "address": address, "service_type": service_type,
                      "installation": installation_of({**pricing, **technical}, products),
                      "sim_type": _sim_type_of(db, order),
                      "payment_type": payment_type_of(db, order, {**pricing, **technical}, service_type)}}


def _change_of(db: Session, order) -> dict[str, Any]:
    """A change order's asset-based change: its operation (modify, relocate, disconnect ...), whether it is an upgrade or a
    downgrade, the asset it changes and the order that installed that asset (whose resources a disconnect gives back)."""
    from app.models.abo import AssetChange
    from app.models.fulfillment import Asset
    from app.models.orders import OrderItem, OrderType

    if order.order_type != OrderType.change:
        return {}
    change = db.query(AssetChange).filter(AssetChange.order_id == order.id).order_by(AssetChange.id.desc()).first()
    if change is None:
        return {}
    asset = db.get(Asset, change.asset_id)
    source = db.get(OrderItem, asset.order_item_id) if asset is not None and asset.order_item_id else None
    return {"change_operation": change.operation, "change_direction": change.direction or "", "asset_id": change.asset_id,
            "installed_order_id": source.order_id if source is not None else None,
            "due_date": change.due_date.isoformat() if change.due_date else ""}


def _sim_type_of(db: Session, order) -> str:
    """physical / esim - what the consumer order chose ('' when it says nothing: a physical SIM)."""
    from app.models.order_mgmt import B2cJourney

    j = db.query(B2cJourney.sim_type).filter(B2cJourney.order_id == order.id).first()
    if j and j[0]:
        return j[0]
    # a line sold directly (INT-136): what it is to be activated with travels on the order line's configuration
    import json as _json

    from app.models.product_model import ProductInstance

    for (config,) in db.query(ProductInstance.configuration_json).filter(ProductInstance.context_type == "order",
                                                                          ProductInstance.context_id == order.id):
        try:
            sim = ((_json.loads(config or "{}") or {}).get("mobile") or {}).get("sim_type")
        except (ValueError, AttributeError):
            sim = None
        if sim:
            return str(sim).lower()
    return ""


_BY_TECHNICIAN = re.compile(r"technician|engineer|professional|installer|field|on[\s-]?site|home visit|assisted|expert", re.I)
_BY_SELF = re.compile(r"self|diy|do it yourself|plug|customer install|own install|no install", re.I)
_YES = {"yes", "y", "true", "1", "on", "required", "needed"}


def installation_of(attributes: dict[str, Any], products: list[str] | None = None) -> str:
    """How the order is installed, from its configuration: "technician" (an engineer visits - installation and test
    work orders), "self" (the customer sets it up), "" (not said). Read from any configured attribute about
    installation - "Installation: Technician visit", "Installation type: Self install", "Technician installation: yes" -
    or a product / option on the order named for it ("Professional installation")."""
    for key, value in (attributes or {}).items():
        k = str(key or "")
        if not re.search(r"install|set[\s-]?up|visit", k, re.I):
            continue
        v = str(value if not isinstance(value, dict) else value.get("value") or value.get("label") or "").strip()
        if isinstance(value, bool) or v.lower() in _YES | {"no", "n", "false", "0", "off", "not required"}:
            chosen = value is True or v.lower() in _YES
            if _BY_TECHNICIAN.search(k):
                return "technician" if chosen else "self"
            if _BY_SELF.search(k):
                return "self" if chosen else "technician"
            continue
        if _BY_SELF.search(v):
            return "self"
        if _BY_TECHNICIAN.search(v):
            return "technician"
    for name in products or []:
        if re.search(r"install|set[\s-]?up", name, re.I) and _BY_TECHNICIAN.search(name):
            return "technician"
    return ""


def service_type_of(db: Session, order) -> str:
    """mobile / fixed_wireless / fixed_voip / fixed - see service_type_for; '' = no products."""
    from app.models.catalog import ProductOffering

    offerings = [o for o in (db.get(ProductOffering, item.product_offering_id) for item in order.items) if o is not None]
    return _service_type(db, order.tenant_id, offerings)


def service_type_for(db: Session, tenant_id: int, product_names: list[str]) -> str:
    """The kind of service products are, by name (a deal's or a consumer order's products)."""
    from app.crm_core import product_model_service as pm

    return _service_type(db, tenant_id, [o for o in (pm.offering_of(db, tenant_id, n) for n in product_names if n) if o is not None])


_WIRELESS_WORDS = re.compile(r"(?<![a-z0-9])(?:5g|4g|lte|nr|fwa|fixed[\s-]*wireless|wireless\s+broadband|air\s*fiber|airfiber)(?![a-z0-9])", re.I)


def _wireless(db: Session, tenant_id: int, offerings: list, specs: set[str]) -> bool:
    """A 5G / 4G fixed-wireless product: its name, its composition or its child products (a "5G Home Router", a data SIM)
    say so - or a product line of that kind."""
    from app.models.product_model import ProductComponent

    texts = [o.name for o in offerings] + [o.composition or "" for o in offerings] + list(specs)
    names = [o.name for o in offerings]
    if names:
        texts += [c.name for c in db.query(ProductComponent).filter(ProductComponent.tenant_id == tenant_id, ProductComponent.offering_name.in_(names),
                                                                   ProductComponent.is_active.is_(True))]
    return any(_WIRELESS_WORDS.search(t or "") for t in texts)


def _service_type(db: Session, tenant_id: int, offerings: list) -> str:
    """mobile / fixed_wireless / fixed_voip / fixed - from the product lines its products are made of, or a mobile plan on
    it; a 5G / 4G home broadband (fixed wireless access) is fixed_wireless - a radio site, a data SIM and a router, never
    fibre or an ONT. An order whose products say nothing (no product line) is a fixed line - what the classic chain
    installs - so the out-of-the-box plans take it through COM / SOM / TOM rather than it bypassing them."""
    from app.models.catalog import ProductSpecification

    names: set[str] = set()
    for offering in offerings:
        names |= {n.strip() for n in (offering.composition or "").split(",") if n.strip()}
    lines = {s.product_line for s in db.query(ProductSpecification).filter(ProductSpecification.tenant_id == tenant_id,
                                                                            ProductSpecification.name.in_(names or {""}))}
    if "mobile" in lines:
        return "mobile"
    from app.crm_core import comm_mobile

    # a plan made in the Product Modeller on no mobile product line: mobile when it says so (name, parts, SIM / allowances)
    if offerings and not (lines & comm_mobile._INSTALLED_LINES) and all(
            comm_mobile.looks_mobile(db, tenant_id, o, [n.strip() for n in (o.composition or "").split(",") if n.strip()]) for o in offerings):
        return "mobile"
    mobile_extras = lines & {"mobile_addon", "mobile_vas", "roaming"}  # a "5G data pack" is a mobile extra, not a home line
    if lines & {"fwa", "fixed_wireless", "wireless"} or (offerings and not mobile_extras and _wireless(db, tenant_id, offerings, names)):
        return "fixed_wireless"
    if "voip" in lines:
        return "fixed_voip"
    if "connectivity" in lines:
        return "fixed"
    # only add-ons / equipment / mobile extras is no service a plan fulfils; products that say nothing are a fixed line
    extras = {"addon", "equipment", "device", "mobile_vas", "mobile_addon", "roaming"}
    return "fixed" if offerings and (not lines or lines - extras) else ""


_PAYMENT_KEYS = {"paymenttype", "billingtype", "prepaidpostpaid", "payment", "plantype"}


def payment_type_of(db: Session, order, attributes: dict[str, Any] | None = None, service_type: str = "") -> str:
    """prepaid / postpaid: what the order was configured with (a payment-type attribute), else the billing profile
    the order is billed on, else the mobile plan's, else the customer's primary billing profile - postpaid when
    nothing says otherwise."""
    import re

    from app.models.comms import CmBillingProfile

    for key, value in (attributes or {}).items():
        if re.sub(r"[^a-z]", "", str(key).lower()) in _PAYMENT_KEYS and value not in (None, ""):
            return "prepaid" if "pre" in str(value).lower() else "postpaid"
    billed_on = db.get(CmBillingProfile, order.billing_profile_id) if getattr(order, "billing_profile_id", None) else None
    if billed_on is not None:
        return "prepaid" if billed_on.payment_type == "prepaid" else "postpaid"
    if service_type == "mobile":
        from app.crm_core import comm_mobile
        from app.models.catalog import ProductOffering

        for item in order.items:
            offering = db.get(ProductOffering, item.product_offering_id)
            try:
                prof = comm_mobile.profile(db, order.tenant_id, offering.name) if offering else None
            except Exception:  # noqa: BLE001 - a product without a model says nothing about it
                prof = None
            if prof and prof.get("payment_type"):
                return prof["payment_type"]
    profile = (db.query(CmBillingProfile).filter(CmBillingProfile.tenant_id == order.tenant_id, CmBillingProfile.party_id == order.party_id)
                   .order_by(CmBillingProfile.is_primary.desc(), CmBillingProfile.id).first())
    return "prepaid" if profile is not None and profile.payment_type == "prepaid" else "postpaid"


APPROVAL_INTENT = "INT-25"  # Order Control approval - what starts a pattern that names no intents


def triggers(pattern: FulfillmentPattern) -> list[str]:
    """The intents that start the pattern (vanilla INT-n, custom FLOW-n)."""
    return [c.strip().upper() for c in (pattern.trigger_intents or "").split(",") if c.strip()] or [APPROVAL_INTENT]


def fits(pattern: FulfillmentPattern, data: dict[str, Any]) -> bool:
    """Do the pattern's products / segment / order type fit the order (order_data(...)["order"])?"""
    names = {p.lower() for p in data["products"]}
    wanted = {p.strip().lower() for p in (pattern.products or "").split(",") if p.strip()}
    if wanted and not (wanted & names):
        return False
    if pattern.segment and pattern.segment.lower() != (data["segment"] or "").lower():
        return False
    if pattern.service_type and pattern.service_type != data.get("service_type", ""):
        return False
    if pattern.payment_type and pattern.payment_type != data.get("payment_type", ""):
        return False
    return not (pattern.order_type and pattern.order_type != data["type"])


def matching_pattern(db: Session, tenant_id: int, order, intent: str | None = None) -> FulfillmentPattern | None:
    """The highest-priority active pattern that fits the order - and, given the intent that
    finished on it, one that intent starts. intent=None (sent by hand): any pattern that fits."""
    data = order_data(db, order)["order"]
    for pattern in (db.query(FulfillmentPattern).filter(FulfillmentPattern.tenant_id == tenant_id, FulfillmentPattern.is_active.is_(True))
                    .order_by(FulfillmentPattern.priority.desc(), FulfillmentPattern.id)):
        if (intent is None or intent.upper() in triggers(pattern)) and fits(pattern, data):
            return pattern
    return None


def field_visits(pattern: FulfillmentPattern) -> list[str]:
    """What the plan sends a technician out for (its TOM field work orders), in order - [] = no visit."""
    nodes, deps = lane(load_graph(pattern), "TOM")
    by_id = {n["id"]: n for n in nodes}
    return [str((by_id[i].get("config") or {}).get("subject") or by_id[i].get("label") or by_id[i].get("function") or "Field work")
            for i in topo(nodes, deps) or [n["id"] for n in nodes] if by_id[i].get("function") == "field_work_order"]


def plans_for_segment(db: Session, tenant_id: int, segment: str) -> list[dict[str, Any]]:
    """For a segment's new orders, per kind of service and payment: the plan the order would be fulfilled
    with (the highest-priority active one that fits, ignoring plans kept for named products) and its field
    visits; plan None = no plan fits, so the order takes the classic chain (installation work order)."""
    patterns = (db.query(FulfillmentPattern).filter(FulfillmentPattern.tenant_id == tenant_id, FulfillmentPattern.is_active.is_(True))
                .order_by(FulfillmentPattern.priority.desc(), FulfillmentPattern.id).all())
    out = []
    for service, label in SERVICE_TYPES.items():
        for paid in PAYMENT_TYPES:
            data = {"products": [], "segment": segment, "service_type": service, "payment_type": paid, "type": "new"}
            plan = next((p for p in patterns if not (p.products or "").strip() and APPROVAL_INTENT in triggers(p) and fits(p, data)), None)
            special = [p.name for p in patterns if (p.products or "").strip() and fits(p, {**data, "products": [x.strip() for x in p.products.split(",")]})]
            out.append({"service_type": service, "service": label, "payment_type": paid,
                        "plan": None if plan is None else {"id": plan.id, "name": plan.name, "standard": bool(plan.standard_key),
                                                           "visits": field_visits(plan)},
                        "product_plans": special})
    return out


# ================================================================== planning


class PlanUnusable(ValueError):
    pass


def _closure(node_id: str, deps: dict[str, list[str]], kept: set[str]) -> list[str]:
    """A kept node's dependencies once some designed steps are left out: it waits for what they waited for."""
    out: list[str] = []
    stack = list(deps.get(node_id, []))
    seen: set[str] = set()
    while stack:
        d = stack.pop()
        if d in seen:
            continue
        seen.add(d)
        if d in kept:
            out.append(d)
        else:
            stack.extend(deps.get(d, []))
    return sorted(set(out))


def _llm_plan(db: Session, tenant_id: int, layer: str, nodes: list[dict[str, Any]], deps: dict[str, list[str]],
              data: dict[str, Any]) -> tuple[list[str], dict[str, list[str]], str]:
    from app.crm_core import llm

    target = llm.resolve(db, tenant_id)
    if target is None:
        raise PlanUnusable("no AI model configured")
    functions = [{"id": n["id"], "function": n["function"], "label": n.get("label"), "mandatory": bool(n.get("mandatory")) or n["function"].startswith("route_")
                  or n["function"] == "complete_order", "what": fx.FUNCTIONS[n["function"]]["description"], "designed_depends_on": deps[n["id"]],
                  "config": n.get("config") or {}} for n in nodes]
    try:
        answer = llm.chat_json(
            target,
            "You plan telecom order fulfillment on eTOM, in customer / service / technical order layers. For ONE order layer you get the functions the tenant "
            "designed and the order. Decide which functions THIS order needs and what each waits for. Keep every mandatory "
            "function. Use only the given ids. Answer strictly as JSON "
            '{"include": ["id", ...], "depends_on": {"id": ["id", ...]}, "note": "one sentence why"}.',
            json.dumps({"layer": layer, "order": data.get("order"), "functions": functions}, default=str),
        )
    except Exception as exc:  # noqa: BLE001 - any model failure falls back to the designed plan
        raise PlanUnusable(f"AI unavailable ({type(exc).__name__})") from exc
    ids = {n["id"] for n in nodes}
    include = [i for i in answer.get("include") or [] if i in ids] if isinstance(answer, dict) else []
    mandatory = {f["id"] for f in functions if f["mandatory"]}
    if not include or not mandatory <= set(include):
        raise PlanUnusable("the AI plan dropped a mandatory step")
    kept = set(include)
    given = answer.get("depends_on") if isinstance(answer.get("depends_on"), dict) else {}
    plan_deps = {}
    for node_id in include:
        raw = given.get(node_id)
        plan_deps[node_id] = sorted({d for d in raw if d in kept and d != node_id}) if isinstance(raw, list) else _closure(node_id, deps, kept)
    if topo([n for n in nodes if n["id"] in kept], plan_deps) is None:
        raise PlanUnusable("the AI plan's dependencies loop")
    return include, plan_deps, str(answer.get("note") or "")[:500]


def plan_layer(db: Session, tenant_id: int, pattern: FulfillmentPattern, layer: str, data: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, list[str]], str, str]:
    """(nodes, depends_on, planned_by, note) for one layer of an order."""
    nodes, deps = lane(load_graph(pattern), layer)
    graph = load_graph(pattern)
    by_id = {n["id"]: n for n in graph["nodes"]}
    cross = [e for e in graph["edges"] if e["source"] in by_id and e["target"] in by_id
             and by_id[e["source"]]["layer"] != by_id[e["target"]]["layer"]]
    def with_cross(d: dict[str, list[str]]) -> dict[str, list[str]]:
        # what waits on the other lane (network activation after the installation) always does
        for e in cross:
            if e["target"] in d and e["source"] not in d[e["target"]]:
                d[e["target"]].append(e["source"])
        return d

    if pattern.mode != "llm" or not nodes:
        return nodes, with_cross(deps), "deterministic", "Designed dependencies between SOM and TOM are preserved." if cross else ""
    try:
        include, plan_deps, note = _llm_plan(db, tenant_id, layer, nodes, deps, data)
    except PlanUnusable as exc:
        return nodes, with_cross(deps), "llm_fallback", f"Designed plan used: {exc}"
    # the AI plans this lane, but never drops a step another lane waits on (the installation activation waits for)
    pinned = {e["source"] for e in cross}
    added = [n["id"] for n in nodes if n["id"] in pinned and n["id"] not in include]
    include = [*include, *added]
    for node_id in added:
        plan_deps[node_id] = [d for d in deps.get(node_id, []) if d in include]
    left_out = [n.get("label") or n["id"] for n in nodes if n["id"] not in include]
    note = note + (f" Left out: {', '.join(left_out)}." if left_out else "")
    return [n for n in nodes if n["id"] in include], with_cross(plan_deps), "llm", note.strip()


# ================================================================== run


def _data(f_order: FulfillmentOrder) -> dict[str, Any]:
    return _j(f_order.data_json, {})


def _milestone(db: Session, f_order: FulfillmentOrder, code: str, label: str, detail: str = "") -> None:
    from app.orchestration import actions_sales

    actions_sales.milestone(db, f_order.crm_order_id, code, label, detail)


def _open(db: Session, tenant_id: int, layer: str, crm_order, pattern: FulfillmentPattern, data: dict[str, Any],
          parent: FulfillmentOrder | None = None, parent_task: FulfillmentTask | None = None, execution_id: int | None = None) -> FulfillmentOrder:
    nodes, deps, planned_by, note = plan_layer(db, tenant_id, pattern, layer, data)
    f_order = FulfillmentOrder(tenant_id=tenant_id, layer=layer, crm_order_id=crm_order.id, parent_id=parent.id if parent else None,
                   parent_task_id=parent_task.id if parent_task else None, pattern_id=pattern.id, pattern_version=pattern.version,
                   planned_by=planned_by, plan_note=note, status="in_progress",
                   data_json=fx.dumps({**data, "execution_id": execution_id}))
    db.add(f_order)
    db.flush()
    f_order.number = f"{layer}-{f_order.id}"
    local_ids = {n["id"] for n in nodes}
    order = topo(nodes, {k: [d for d in v if d in local_ids] for k, v in deps.items()}) or [n["id"] for n in nodes]
    by_id = {n["id"]: n for n in nodes}
    for seq, node_id in enumerate(order, start=1):
        n = by_id[node_id]
        db.add(FulfillmentTask(tenant_id=tenant_id, fulfillment_order_id=f_order.id, node_id=node_id, function=n["function"],
                       label=n.get("label") or fx.FUNCTIONS[n["function"]]["label"], sequence=seq,
                       depends_on_json=fx.dumps(deps.get(node_id, [])), config_json=fx.dumps(n.get("config") or {})))
    db.flush()
    labels = {"COM": "Customer order received (COM)", "SOM": "Service order opened (SOM)", "TOM": "Technical order opened (TOM)"}
    _milestone(db, f_order, f"fulfillment_{layer.lower()}_opened", labels[layer], f"{f_order.number} · {pattern.name}" + (f" · planned by AI" if planned_by == "llm" else ""))
    advance(db, f_order)
    return f_order


def failed_tasks(db: Session, f_order: FulfillmentOrder) -> list[FulfillmentTask]:
    """The failed tasks (fallout) anywhere in this order's tree, layer by layer."""
    root = top_of(db, f_order)
    ids, frontier = [root.id], [root.id]
    while frontier:
        frontier = [c.id for c in db.query(FulfillmentOrder).filter(FulfillmentOrder.parent_id.in_(frontier)).all()]
        ids += frontier
    return (db.query(FulfillmentTask).filter(FulfillmentTask.fulfillment_order_id.in_(ids), FulfillmentTask.status == "failed")
            .order_by(FulfillmentTask.fulfillment_order_id, FulfillmentTask.sequence).all())


def receive(db: Session, tenant_id: int, crm_order, execution_id: int | None = None, pattern: FulfillmentPattern | None = None) -> FulfillmentOrder:
    """COM receives a CRM order from the intent CRM."""
    from app.models.orders import OrderStatus

    existing = (db.query(FulfillmentOrder).filter(FulfillmentOrder.tenant_id == tenant_id, FulfillmentOrder.crm_order_id == crm_order.id, FulfillmentOrder.layer == "COM",
                                          FulfillmentOrder.status != "cancelled").first())
    if existing is not None:
        raise ValueError(f"Order {crm_order.id} is already being fulfilled ({existing.number}, {existing.status.replace('_', ' ')})")
    from app.models.order_mgmt import OmOrderDetail

    detail = db.query(OmOrderDetail).filter(OmOrderDetail.order_id == crm_order.id).first()
    if detail is not None and detail.hold:
        # e.g. waiting for Presales' feasibility check (a B2C fixed-line order) - fulfilment starts once it is released
        raise ValueError(f"Order {detail.order_number or crm_order.id} is on hold ({detail.hold_reason}) - release it before fulfilment")
    pattern = pattern or matching_pattern(db, tenant_id, crm_order)
    if pattern is None:
        raise ValueError(f"No active fulfillment pattern fits order {crm_order.id} - design one under Admin -> Fulfillment")
    errors = validate_graph(load_graph(pattern), known_resources(db, tenant_id))
    if errors:
        raise ValueError(f"Fulfillment pattern '{pattern.name}' is invalid: {'; '.join(errors)}")
    if crm_order.status.value in ("created", "pending_approval"):
        crm_order.status = OrderStatus.activating
    from app import capabilities

    # Material Management (when the organization uses it): the order's materials are set aside as fulfilment starts
    capabilities.service("materials.order_event")(db, tenant_id, crm_order, "received", source="fulfilment received")
    return _open(db, tenant_id, "COM", crm_order, pattern, order_data(db, crm_order), execution_id=execution_id)


def advance(db: Session, f_order: FulfillmentOrder) -> None:
    """Advance this order tree until stable, including signals between SOM and TOM."""
    if db.info.get("fulfillment_advancing"):
        return
    root = f_order
    while root.parent_id:
        root = db.get(FulfillmentOrder, root.parent_id)
    if root.status in ("completed", "cancelled"):
        return
    db.info["fulfillment_advancing"] = True
    try:
        while True:
            orders, frontier = [root], [root.id]
            while frontier:
                children = db.query(FulfillmentOrder).filter(
                    FulfillmentOrder.tenant_id == root.tenant_id,
                    FulfillmentOrder.parent_id.in_(frontier)).all()
                orders.extend(children)
                frontier = [c.id for c in children]
            ids = [o.id for o in orders]
            tasks = db.query(FulfillmentTask).filter(FulfillmentTask.fulfillment_order_id.in_(ids)).all()
            before = sorted((t.id, t.status) for t in tasks)
            done = {t.node_id for t in tasks if t.status in DONE}
            done |= _never_opened(db, root, tasks)
            for order in orders:
                _advance_order(db, order, done)
            db.flush()
            after = sorted((t.id, t.status) for t in db.query(FulfillmentTask).filter(
                FulfillmentTask.fulfillment_order_id.in_(ids)).all())
            # Opening a child also changes a routing task's status, so the next
            # pass discovers newly opened child orders before declaring stability.
            if before == after:
                break
    finally:
        db.info.pop("fulfillment_advancing", None)


def _never_opened(db: Session, root: FulfillmentOrder, tasks: list[FulfillmentTask]) -> set[str]:
    """The steps of a lane whose route was skipped (a self-installed router: no TOM order) - nothing to wait for,
    so a step that waits on one of them (network activation after the installation) goes ahead."""
    lanes = {fx.FUNCTIONS[t.function]["route"] for t in tasks if t.status == "skipped" and (fx.FUNCTIONS.get(t.function) or {}).get("route")}
    if not lanes:
        return set()
    pattern = db.get(FulfillmentPattern, root.pattern_id) if root.pattern_id else None
    return {n["id"] for n in (load_graph(pattern)["nodes"] if pattern is not None else []) if n.get("layer") in lanes}


def _advance_order(db: Session, f_order: FulfillmentOrder, tree_done: set[str]) -> None:
    """Runs every task whose dependencies are done, until nothing more can run now."""
    if f_order.status in ("completed", "cancelled"):
        return
    if f_order.parent_id:
        parent_data = _data(db.get(FulfillmentOrder, f_order.parent_id))
        if "resources" in parent_data:
            data = _data(f_order)
            data["resources"] = parent_data["resources"]
            f_order.data_json = fx.dumps(data)
    while True:
        tasks = db.query(FulfillmentTask).filter(FulfillmentTask.fulfillment_order_id == f_order.id).order_by(FulfillmentTask.sequence).all()
        done = tree_done | {t.node_id for t in tasks if t.status in DONE}
        runnable = next((t for t in tasks if t.status == "pending" and set(_j(t.depends_on_json, [])) <= done), None)
        if runnable is None:
            break
        _run(db, f_order, runnable)
        if f_order.status in ("completed", "cancelled"):
            return
    _settle(db, f_order)


def _when_ok(config: dict[str, Any], data: dict[str, Any]) -> bool:
    if not config.get("when_field"):
        return True
    from app.orchestration import flow_engine

    outcome, _ = flow_engine.evaluate_condition(
        {"field": f"record.{str(config['when_field']).removeprefix('record.')}", "operator": config.get("when_operator") or "eq",
         "value": config.get("when_value")}, {"record": data})
    return outcome


def _run(db: Session, f_order: FulfillmentOrder, task: FulfillmentTask) -> None:
    config = _j(task.config_json, {})
    data = _data(f_order)
    if not _when_ok(config, data):
        task.status, task.completed_at = "skipped", utcnow()
        task.note = f"Not needed for this order ({config.get('when_field')} {config.get('when_operator') or 'eq'} {config.get('when_value') or ''})".strip()
        db.flush()
        return
    task.status, task.started_at, task.attempts = "running", utcnow(), task.attempts + 1
    before = f_order.data_json
    savepoint = db.begin_nested()
    try:
        outcome = fx.IMPLEMENTATIONS[task.function](fx.Runtime(db, f_order.tenant_id, f_order, task, config, data, data.get("execution_id")))
        savepoint.commit()
    except Exception as exc:  # noqa: BLE001 - a failed task is fallout, classified, for someone to resolve
        if savepoint.is_active:
            savepoint.rollback()
        from app.integration import stub_systems

        stub_systems.keep_failure(db, exc)  # a simulated system's failed answer stays in the message log
        err = flow_errors.classify(exc)
        err.node_id, err.node_label, err.node_type = task.node_id, task.label, task.function
        task.status, task.error_json, f_order.data_json = "failed", fx.dumps(err.as_dict()), before
        task.note = err.message
        _milestone(db, f_order, "fulfillment_fallout", f"Fallout in {f_order.number}: {task.label}", err.message)
        db.flush()
        return
    task.request_json, task.response_json = fx.dumps(outcome.request), fx.dumps(outcome.response)
    task.external_ref = outcome.external_ref or task.external_ref
    task.work_order_id = outcome.work_order_id or task.work_order_id
    task.note, task.error_json = outcome.note, ""
    f_order.data_json = fx.dumps(data)
    if outcome.child_layer:
        task.status = "waiting"
        db.flush()
        pattern = db.get(FulfillmentPattern, f_order.pattern_id)
        child = _open(db, f_order.tenant_id, outcome.child_layer, _crm_order(db, f_order), pattern, data,
                      parent=f_order, parent_task=task, execution_id=data.get("execution_id"))
        task.child_order_id = child.id
        db.flush()
        return
    if outcome.status == "waiting":
        task.status = "waiting"
    else:
        task.status, task.completed_at = "completed", utcnow()
    db.flush()


def _crm_order(db: Session, f_order: FulfillmentOrder):
    from app.models.orders import Order

    return db.get(Order, f_order.crm_order_id)


def _settle(db: Session, f_order: FulfillmentOrder) -> None:
    tasks = db.query(FulfillmentTask).filter(FulfillmentTask.fulfillment_order_id == f_order.id).all()
    statuses = [t.status for t in tasks]
    if all(s in DONE for s in statuses):
        if f_order.status != "completed":
            f_order.status, f_order.completed_at = "completed", utcnow()
            _milestone(db, f_order, f"fulfillment_{f_order.layer.lower()}_completed", f"{f_order.number} completed")
            db.flush()
            _return_to_parent(db, f_order)
        return
    f_order.status = "fallout" if "failed" in statuses else "waiting" if any(s in ("waiting", "running") for s in statuses) else "in_progress"
    db.flush()


def _return_to_parent(db: Session, child: FulfillmentOrder) -> None:
    """A completed child order completes the parent's route task, with what it collected."""
    if not child.parent_task_id:
        return
    task = db.get(FulfillmentTask, child.parent_task_id)
    parent = db.get(FulfillmentOrder, child.parent_id)
    if task is None or parent is None or task.status != "waiting":
        return
    child_data, parent_data = _data(child), _data(parent)
    for key in ("resources", "work"):
        if child_data.get(key):
            parent_data[key] = child_data[key]
    parent.data_json = fx.dumps(parent_data)
    task.status, task.completed_at = "completed", utcnow()
    task.response_json = fx.dumps({"order": child.number, "status": child.status, "resources": child_data.get("resources", []),
                                   "work": child_data.get("work", {})})
    task.note = f"{child.number} completed"
    db.flush()
    advance(db, parent)


def _complete_waiting(db: Session, task: FulfillmentTask, response: dict[str, Any], note: str = "") -> None:
    f_order = db.get(FulfillmentOrder, task.fulfillment_order_id)
    data = _data(f_order)
    if task.function == "field_work_order":
        kind = _j(task.config_json, {}).get("kind") or "installation"
        data.setdefault("work", {})[kind] = response
        _milestone(db, f_order, f"wo_{kind}_closed", f"{task.label} done", response.get("signature") or response.get("technician") or "")
    f_order.data_json = fx.dumps(data)
    task.response_json = fx.dumps({**_j(task.response_json, {}), **response})
    task.status, task.completed_at, task.note, task.error_json = "completed", utcnow(), note or task.note, ""
    db.flush()
    advance(db, f_order)


# ================================================================== responses from outside


def on_work_order_closed(db: Session, work_order) -> dict[str, Any] | None:
    """Field Service closed a TOM work order - its task is done and the order moves on."""
    task = (db.query(FulfillmentTask).filter(FulfillmentTask.tenant_id == work_order.tenant_id, FulfillmentTask.work_order_id == work_order.id,
                                     FulfillmentTask.status == "waiting").first())
    if task is None:
        return None
    if (_j(task.config_json, {}).get("kind") or "installation") == "installation":
        from app import capabilities
        from app.models.orders import Order

        # Material Management: what went out with the job is installed
        capabilities.service("materials.order_event")(db, work_order.tenant_id, db.get(Order, work_order.order_id) if work_order.order_id else None,
                                                      "installed", source=f"WO-{work_order.id} closed", work_order_id=work_order.id)
    _complete_waiting(db, task, fx.work_order_response(db, work_order), f"Work order {work_order.id} closed")
    f_order = db.get(FulfillmentOrder, task.fulfillment_order_id)
    return {"fulfillment_order": f_order.number, "task": task.label, "fulfillment_status": f_order.status}


def on_materials_ready(db: Session, tenant_id: int, order_id: int) -> int:
    """Material Management has every material of the order: a "Reserve materials (wait for stock)" step goes on."""
    from app.models.fulfillment_orders import FulfillmentOrder as FO

    tasks = (db.query(FulfillmentTask).join(FO, FO.id == FulfillmentTask.fulfillment_order_id)
             .filter(FulfillmentTask.tenant_id == tenant_id, FO.crm_order_id == order_id, FulfillmentTask.function == "reserve_materials",
                     FulfillmentTask.status == "waiting").all())
    for task in tasks:
        _complete_waiting(db, task, {"materials": "all in stock"}, "Every material is in stock and set aside")
    return len(tasks)


def on_work_order_cancelled(db: Session, work_order) -> None:
    task = (db.query(FulfillmentTask).filter(FulfillmentTask.tenant_id == work_order.tenant_id, FulfillmentTask.work_order_id == work_order.id,
                                     FulfillmentTask.status == "waiting").first())
    if task is None:
        return
    f_order = db.get(FulfillmentOrder, task.fulfillment_order_id)
    err = flow_errors.FlowError("ACTION_FAILED", f"Work order {work_order.id} was cancelled in Field Service")
    err.node_id, err.node_label, err.node_type = task.node_id, task.label, task.function
    task.status, task.error_json, task.note = "failed", fx.dumps(err.as_dict()), err.message
    _milestone(db, f_order, "fulfillment_fallout", f"Fallout in {f_order.number}: {task.label}", err.message)
    db.flush()
    _settle(db, f_order)


def inventory_callback(db: Session, tenant_id: int, request_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """The inventory system answers an asynchronous technical action:
    {"status": "completed" | "failed", "resources": [{"type", "identifier", "kind"?, "status"?}], "message"?}"""
    from app.integration import inventory_adapter

    task = (db.query(FulfillmentTask).filter(FulfillmentTask.tenant_id == tenant_id, FulfillmentTask.external_ref == str(request_id),
                                     FulfillmentTask.status == "waiting").first())
    if task is None:
        raise ValueError(f"No orchestration task is waiting for inventory request '{request_id}'")
    f_order = db.get(FulfillmentOrder, task.fulfillment_order_id)
    if str(payload.get("status") or "completed") == "failed":
        err = flow_errors.FlowError("ACTION_FAILED", f"Inventory refused: {payload.get('message') or 'no reason given'}")
        err.node_id, err.node_label, err.node_type = task.node_id, task.label, task.function
        task.status, task.error_json, task.note = "failed", fx.dumps(err.as_dict()), err.message
        _milestone(db, f_order, "fulfillment_fallout", f"Fallout in {f_order.number}: {task.label}", err.message)
        db.flush()
        _settle(db, f_order)
        return view(db, f_order)
    resources = []
    for raw in payload.get("resources") or []:
        if not isinstance(raw, dict) or not raw.get("type") or not raw.get("identifier"):
            raise ValueError("Each resource needs a type and an identifier")
        rtype = str(raw["type"])
        kind = raw.get("kind") or ("physical" if rtype in inventory_adapter.PHYSICAL_RESOURCES else "logical")
        resources.append({"type": rtype, "kind": kind, "identifier": str(raw["identifier"]), "status": str(raw.get("status") or "reserved")})
    data = _data(f_order)
    rt = fx.Runtime(db, tenant_id, f_order, task, _j(task.config_json, {}), data)
    from app.crm_core import inventory_service

    inventory_service.register_answer(db, tenant_id, resources, fx.inventory_context(rt))  # what it handed out, held for the order here too
    activation = ""
    if fx.FUNCTIONS[task.function].get("inventory") == "activate":
        from app.integration import network_activation_adapter

        activation = network_activation_adapter.activate_connection(fx.inventory_context(rt)["order_item_id"], **fx.trace(rt))
    fx.record_resources(rt, resources, activation)
    f_order.data_json = fx.dumps(data)
    _complete_waiting(db, task, {"request_id": request_id, "resources": resources, **({"network_activation_ref": activation} if activation else {})},
                      f"Inventory answered {request_id}")
    return view(db, f_order)


def resolve(db: Session, tenant_id: int, task_id: int, action: str, note: str = "", response: dict[str, Any] | None = None) -> dict[str, Any]:
    """Fallout management: retry a failed task, skip it, or complete a failed / waiting one by hand."""
    task = db.get(FulfillmentTask, task_id)
    if task is None or task.tenant_id != tenant_id:
        raise ValueError(f"Orchestration task {task_id} not found")
    f_order = db.get(FulfillmentOrder, task.fulfillment_order_id)
    if f_order.status in ("completed", "cancelled"):
        raise ValueError(f"{f_order.number} is {f_order.status} - nothing to resolve")
    routes = task.function.startswith("route_")
    if action == "retry":
        if task.status != "failed":
            raise ValueError(f"'{task.label}' is {task.status} - only a failed step can be retried")
        task.status, task.error_json, task.note = "pending", "", note or "Retried"
        # fallout correction: a fix made on the CRM order (site address, configuration) is picked up
        data = _data(f_order)
        data["order"] = order_data(db, _crm_order(db, f_order))["order"]
        f_order.data_json = fx.dumps(data)
        f_order.status = "in_progress"
        db.flush()
        advance(db, f_order)
    elif action in ("skip", "complete"):
        if task.status in DONE:
            raise ValueError(f"'{task.label}' is already {task.status}")
        if routes:
            raise ValueError(f"'{task.label}' completes with its {fx.FUNCTIONS[task.function]['route']} order - resolve that order instead")
        if task.status == "pending":
            raise ValueError(f"'{task.label}' hasn't run yet - only a failed or waiting step can be {action}ped" if action == "skip"
                             else f"'{task.label}' hasn't run yet - only a failed or waiting step can be completed by hand")
        if action == "skip":
            task.status, task.completed_at, task.error_json = "skipped", utcnow(), ""
            task.note = f"Skipped by hand{': ' + note if note else ''}"
            db.flush()
            advance(db, f_order)
        else:
            _complete_waiting(db, task, {**(response or {}), "completed_by_hand": True}, f"Completed by hand{': ' + note if note else ''}")
    else:
        raise ValueError("Use retry, skip or complete")
    db.refresh(f_order)
    return view(db, top_of(db, f_order))


def top_of(db: Session, f_order: FulfillmentOrder) -> FulfillmentOrder:
    while f_order.parent_id:
        f_order = db.get(FulfillmentOrder, f_order.parent_id)
    return f_order


# ================================================================== intents (INT-117 / INT-118 / INT-119, and the intent triggers)

# These decide fulfillment themselves - their completion never starts a pattern again.
_SELF_ROUTING = (APPROVAL_INTENT, "INT-117", "INT-118", "INT-119")


def started_by_intents(db: Session, tenant_id: int, intent_type: str | None) -> list[FulfillmentPattern]:
    """The active patterns this intent starts (it names them in their trigger intents)."""
    code = (intent_type or "").upper()
    if not code or code in _SELF_ROUTING:
        return []
    candidates = (db.query(FulfillmentPattern).filter(FulfillmentPattern.tenant_id == tenant_id, FulfillmentPattern.is_active.is_(True),
                                                      FulfillmentPattern.trigger_intents.ilike(f"%{code}%")).all())
    return [p for p in candidates if code in triggers(p)]  # (FLOW-1 is in "FLOW-12" - the LIKE only narrows)


def _not_yet(db: Session, order) -> bool:
    """An order an intent's completion must not start: on hold (e.g. waiting for Presales - it starts once released), not
    in progress (cancelled, completed, waiting for approval), or a change due on a later date (sent then, e.g. INT-117)."""
    from app.models.abo import AssetChange
    from app.models.order_mgmt import OmOrderDetail
    from app.models.orders import OrderStatus, OrderType

    if order.order_type != OrderType.change:
        return False
    detail = db.query(OmOrderDetail).filter(OmOrderDetail.order_id == order.id).first()
    if detail is not None and detail.hold:
        return True
    if order.status != OrderStatus.activating:
        return True
    change = db.query(AssetChange).filter(AssetChange.order_id == order.id).order_by(AssetChange.id.desc()).first()
    return change is None or change.status != "submitted" or (change.due_date is not None and change.due_date > utcnow().date())


def on_intent(db: Session, tenant_id: int, execution_id: int, intent_type: str, entities: dict[str, Any],
              result: dict[str, Any]) -> dict[str, Any]:
    """An intent - vanilla or custom - finished: each order it acted on goes to the active pattern
    that intent starts and that fits the order, unless the order is already being fulfilled."""
    from app.crm_core import lifecycle_service
    from app.models.orders import Order

    if not started_by_intents(db, tenant_id, intent_type):
        return {}
    code = intent_type.upper()
    order_ids: list[int] = []
    for raw in (entities.get("order_id"), result.get("order_id")):
        if str(raw or "").isdigit() and int(raw) not in order_ids:
            order_ids.append(int(raw))
    order_ids += [i for t, i in lifecycle_service.records_in_result(result) if t == "order" and i not in order_ids]
    started = []
    for order_id in order_ids:
        order = db.get(Order, order_id)
        if order is None or order.tenant_id != tenant_id:
            continue
        busy = (db.query(FulfillmentOrder.id).filter(FulfillmentOrder.tenant_id == tenant_id, FulfillmentOrder.crm_order_id == order.id,
                                                     FulfillmentOrder.layer == "COM", FulfillmentOrder.status != "cancelled").first())
        if busy is not None or _not_yet(db, order):
            continue
        pattern = matching_pattern(db, tenant_id, order, code)
        if pattern is None:
            continue
        com = receive(db, tenant_id, order, execution_id, pattern)
        started.append({"order_id": order.id, "fulfillment_order": com.number, "fulfillment_status": com.status,
                        "fulfillment_pattern": pattern.name, "planned_by": com.planned_by})
    return {"fulfillment_started": started} if started else {}


def build_int119_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]):
    """INT-119 - Design a fulfillment process: the description, drafted (by the tenant's model or the
    built-in reader) into a fulfillment pattern - saved as a DRAFT for the admin to review and activate."""
    from app.orchestration import fulfillment_ai
    from app.orchestration.orchestrator import SagaStep

    def step() -> dict[str, Any]:
        text = str(entities.get("process_description") or "").strip()
        if len(text) < 10:
            raise ValueError("Describe the fulfillment process - e.g. register the customer in billing, reserve a port and an ONT, "
                             "install, test, then start billing")
        draft = fulfillment_ai.generate(db, tenant_id, text)
        spec = draft["pattern"]
        if draft["validation_errors"]:
            raise ValueError(f"The drafted pattern is not valid: {'; '.join(draft['validation_errors'])}")
        pattern = FulfillmentPattern(tenant_id=tenant_id, name=str(entities.get("pattern_name") or spec["name"]).strip()[:150],
                                     description=spec["description"], products=spec["products"], segment=spec["segment"],
                                     order_type=spec["order_type"], priority=spec["priority"], mode=spec["mode"],
                                     trigger_intents=spec["trigger_intents"], graph_json=json.dumps(spec["graph"]), is_active=False)
        db.add(pattern)
        db.flush()
        graph = spec["graph"]
        return {"fulfillment_pattern_id": pattern.id, "fulfillment_pattern": pattern.name, "pattern_status": "draft",
                "steps": {layer: [n["label"] for n in lane(graph, layer)[0]] for layer in LAYERS},
                "products": pattern.products or "any", "started_by": ", ".join(triggers(pattern)),
                "drafted_by": draft["model"] or "built-in reader", "notes": draft["notes"], "fixes": draft["fixes"],
                "next": "Review it under Admin -> Fulfillment, then Activate"}

    return [SagaStep("design_fulfillment_pattern", step)]


def build_int117_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]):
    """INT-117 - Send an order to Fulfillment."""
    from app.models.orders import Order
    from app.orchestration.orchestrator import SagaStep

    def step() -> dict[str, Any]:
        order = db.get(Order, int(entities["order_id"]))
        if order is None or order.tenant_id != tenant_id:
            raise ValueError(f"Order {entities['order_id']} not found")
        pattern = None
        if entities.get("fulfillment_pattern"):
            pattern = (db.query(FulfillmentPattern).filter(FulfillmentPattern.tenant_id == tenant_id, FulfillmentPattern.is_active.is_(True),
                                                   FulfillmentPattern.name.ilike(str(entities["fulfillment_pattern"]).strip())).first())
            if pattern is None:
                raise ValueError(f"No active fulfillment pattern called '{entities['fulfillment_pattern']}'")
        com = receive(db, tenant_id, order, execution_id, pattern)
        return {"order_id": order.id, "fulfillment_order": com.number, "fulfillment_status": com.status, "planned_by": com.planned_by,
                "fulfillment_pattern": db.get(FulfillmentPattern, com.pattern_id).name, "summary": summary(db, com)}

    return [SagaStep("send_to_orchestration", step)]


def build_int118_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]):
    """INT-118 - Resolve an orchestration fallout on an order."""
    from app.orchestration.orchestrator import SagaStep

    def step() -> dict[str, Any]:
        orders = db.query(FulfillmentOrder).filter(FulfillmentOrder.tenant_id == tenant_id, FulfillmentOrder.crm_order_id == int(entities["order_id"])).all()
        failed = [t for o in sorted(orders, key=lambda o: LAYERS.index(o.layer))
                  for t in db.query(FulfillmentTask).filter(FulfillmentTask.fulfillment_order_id == o.id, FulfillmentTask.status == "failed").order_by(FulfillmentTask.sequence)]
        if not failed:
            raise ValueError(f"Order {entities['order_id']} has no orchestration fallout")
        wanted = str(entities.get("step") or "").strip().lower()
        task = next((t for t in failed if wanted and (wanted in t.label.lower() or wanted == t.node_id.lower())), None) if wanted else failed[0]
        if task is None:
            raise ValueError(f"No failed step '{entities['step']}' - failed: {', '.join(t.label for t in failed)}")
        action = str(entities.get("fallout_action") or "retry")
        out = resolve(db, tenant_id, task.id, action, str(entities.get("note") or ""))
        db.refresh(task)
        return {"order_id": int(entities["order_id"]), "fulfillment_order": out["number"], "step": task.label, "action": action,
                "step_status": task.status, "fulfillment_status": out["status"]}

    return [SagaStep("resolve_orchestration_fallout", step)]


# ================================================================== views


def task_out(t: FulfillmentTask) -> dict[str, Any]:
    spec = fx.FUNCTIONS.get(t.function, {})
    return {"id": t.id, "node_id": t.node_id, "function": t.function, "label": t.label, "sequence": t.sequence, "status": t.status,
            "depends_on": _j(t.depends_on_json, []), "config": _j(t.config_json, {}), "request": _j(t.request_json, {}),
            "response": _j(t.response_json, {}), "error": _j(t.error_json, None), "work_order_id": t.work_order_id,
            "external_ref": t.external_ref, "child_order_id": t.child_order_id, "attempts": t.attempts, "note": t.note,
            "etom": spec.get("etom"), "started_at": t.started_at, "completed_at": t.completed_at}


def view(db: Session, f_order: FulfillmentOrder, children: bool = True) -> dict[str, Any]:
    pattern = db.get(FulfillmentPattern, f_order.pattern_id) if f_order.pattern_id else None
    data = _data(f_order)
    out = {"id": f_order.id, "number": f_order.number, "layer": f_order.layer, "status": f_order.status, "crm_order_id": f_order.crm_order_id,
           "parent_id": f_order.parent_id, "pattern": pattern.name if pattern else None, "pattern_id": f_order.pattern_id,
           "pattern_version": f_order.pattern_version, "planned_by": f_order.planned_by, "plan_note": f_order.plan_note,
           "created_at": f_order.created_at, "completed_at": f_order.completed_at,
           "billing": data.get("billing", {}), "resources": data.get("resources", []), "work": data.get("work", {}),
           "order": data.get("order", {}),
           "tasks": [task_out(t) for t in db.query(FulfillmentTask).filter(FulfillmentTask.fulfillment_order_id == f_order.id).order_by(FulfillmentTask.sequence)]}
    if children:
        out["children"] = [view(db, c) for c in db.query(FulfillmentOrder).filter(FulfillmentOrder.parent_id == f_order.id).order_by(FulfillmentOrder.id)]
    return out


def summary(db: Session, f_order: FulfillmentOrder) -> dict[str, Any]:
    tasks = db.query(FulfillmentTask).filter(FulfillmentTask.fulfillment_order_id == f_order.id).all()
    fallout = [t.label for t in tasks if t.status == "failed"]
    waiting = [t.label for t in tasks if t.status == "waiting"]
    deepest = f_order
    for child in db.query(FulfillmentOrder).filter(FulfillmentOrder.crm_order_id == f_order.crm_order_id, FulfillmentOrder.id != f_order.id).all():
        if child.status in ("fallout",):
            fallout.append(f"{child.number}")
        if child.status not in ("completed", "cancelled") and LAYERS.index(child.layer) > LAYERS.index(deepest.layer):
            deepest = child
    return {"id": f_order.id, "number": f_order.number, "status": f_order.status, "crm_order_id": f_order.crm_order_id, "created_at": f_order.created_at,
            "completed_at": f_order.completed_at, "pattern": (db.get(FulfillmentPattern, f_order.pattern_id).name if f_order.pattern_id else None),
            "planned_by": f_order.planned_by, "stage": deepest.layer, "stage_status": deepest.status, "fallout": fallout, "waiting": waiting,
            "tasks_done": sum(1 for t in tasks if t.status in DONE), "tasks_total": len(tasks)}


def preview(db: Session, tenant_id: int, pattern: FulfillmentPattern, crm_order=None) -> dict[str, Any]:
    """The orchestration plan the pattern makes - for an order, with the steps its conditions leave out.
    Read-only: nothing is created."""
    graph = load_graph(pattern)
    data = order_data(db, crm_order) if crm_order is not None else {"order": {}}
    layers = []
    for layer in LAYERS:
        nodes, deps = lane(graph, layer)
        ordered = topo(nodes, deps) or []
        for edge in graph["edges"]:
            if edge.get("target") in deps and edge.get("source") not in deps:
                deps[edge["target"]].append(edge["source"])
        by_id = {n["id"]: n for n in nodes}
        layers.append({"layer": layer, "steps": [
            {"id": i, "label": by_id[i].get("label"), "function": by_id[i]["function"], "depends_on": deps[i],
             "etom": fx.FUNCTIONS[by_id[i]["function"]]["etom"],
             "runs": crm_order is None or _when_ok(by_id[i].get("config") or {}, data)} for i in ordered]})
    return {"pattern": pattern.name, "mode": pattern.mode, "errors": validate_graph(graph), "layers": layers,
            "order": data.get("order"),
            "note": "In AI mode the model picks, per order and per layer, which of these steps run and in what order - "
                    "within this design; mandatory steps always run." if pattern.mode == "llm" else ""}


# The intents this module carries out (app/capabilities.py).
BUILDERS = {
    "INT-117": build_int117_steps,
    "INT-118": build_int118_steps,
    "INT-119": build_int119_steps,
}
