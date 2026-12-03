"""Internal adapter representing the actual "command to network" that
activates a connection at the core-network level (TMF640 Service
Activation territory) - distinct from provisioning_adapter.py (which
confirms a network element was *configured*) and orchestration_adapter.py
(the order-workflow handoff): this is the final activation trigger, fired
once the installation is done and before the connectivity test.
Simulated (stub_systems): answers like an OSS's TMF640 API, and - given a
session - each exchange is recorded in the Integration Hub's message log.
"""

from __future__ import annotations

from typing import Any

from app.integration import stub_systems as stub


def activate_connection(order_item_id: int, **trace: Any) -> str:
    return stub.exchange("stub_network", "POST", "/ServiceActivationAndConfiguration/v4/service",
                         {"externalId": f"OI-{order_item_id}", "state": "active", "serviceSpecification": {"id": "CFS-BROADBAND"},
                          "@type": "Service"},
                         lambda _r: stub.network_activation(order_item_id), **trace)["id"]


def change_service(asset_id: int, state: str, **trace: Any) -> str:
    """A live fixed service suspended, resumed or terminated on the network (TMF640 service state change)."""
    target = {"suspend": "inactive", "resume": "active", "terminate": "terminated"}[state]
    return stub.exchange("stub_network", "PATCH", f"/ServiceActivationAndConfiguration/v4/service/AS-{asset_id}",
                         {"state": target, "@type": "Service"},
                         lambda r: {**stub.network_activation(asset_id), "externalId": f"AS-{asset_id}", "state": target,
                                    "operatingStatus": "stopped" if target != "active" else "running"}, status=200, **trace)["id"]


# a mobile line's network elements - the standard activation provisions each
MOBILE_ELEMENTS: dict[str, str] = {"hlr_hss": "HSS", "smdp": "SMDP", "pcrf": "PCF", "ocs": "OCS", "welcome_sms": "SMSC"}


# a change to a live line -> the network elements that must apply it (what a real mediation layer would fan out)
LINE_CHANGES: dict[str, tuple[str, ...]] = {
    "barred": ("hlr_hss",), "unbarred": ("hlr_hss",), "roaming_on": ("hlr_hss",), "roaming_off": ("hlr_hss",),
    "sim_swapped": ("hlr_hss", "smdp"), "number_changed": ("hlr_hss", "ocs"), "ported_in": ("hlr_hss",),
    "suspended": ("hlr_hss", "pcrf", "ocs"), "resumed": ("hlr_hss", "pcrf", "ocs"), "terminated": ("hlr_hss", "pcrf", "ocs"),
    "plan_changed": ("pcrf", "ocs"), "migrated": ("pcrf", "ocs"), "renewed": ("ocs",), "recharged": ("ocs",),
    "emergency_credit": ("ocs",), "pack_added": ("pcrf", "ocs"), "pack_removed": ("pcrf", "ocs"), "credit_limit": ("ocs",),
    "spend_limit": ("ocs",), "validity": ("ocs",),
}


def line_change(action: str, msisdn: str, detail: dict | None = None, **trace: Any) -> list[str]:
    """A change to a live mobile line applied on each network element it concerns - their references.
    An action no element cares about (a note, an alert) sends nothing."""
    refs = []
    for element in LINE_CHANGES.get(action, ()):
        label = MOBILE_ELEMENTS[element]
        body = {"element": label, "msisdn": msisdn, "operation": action, **{k: v for k, v in (detail or {}).items() if isinstance(v, (str, int, float, bool))}}
        refs.append(stub.exchange("stub_elements", "PATCH", f"/{label.lower()}/v1/subscribers/{msisdn}", body,
                                  lambda r, label=label: stub.element_update(label, msisdn, action, r), status=200, **trace)["id"])
    return refs


def provision(element: str, payload: dict, **trace: Any) -> str:
    """Provisions a mobile subscriber on one network element (HLR/HSS, SM-DP+, PCRF/PCF, OCS, SMSC) - the element's
    reference for it."""
    label = MOBILE_ELEMENTS.get(element, "NE")
    return stub.exchange("stub_elements", "POST", f"/{label.lower()}/v1/subscribers", {"element": label, **(payload or {})},
                         lambda r: stub.element_provision(element, label, r), **trace)["id"]
