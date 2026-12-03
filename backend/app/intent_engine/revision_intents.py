"""Order revision intents (crm_core/deal_revision.py does the work, orchestration/actions_revision.py builds the steps).

  INT-180 Change an order in flight - a change found on site during installation (or asked for on the order desk):
          the engineer's own network parameters are applied at once; a change to the design goes to Presales; a price
          change is requoted (the next version of the same quote number) and, approved and accepted, reconciled into
          the order down to its work orders - or, past the point of no return, placed once the service is live
  INT-181 Withdraw a revision - the change is not going ahead: the previous quote version is current again and the
          order goes on exactly as ordered

Quote revisions themselves are INT-30 (Revise a quote). Recognised by phrase rules before any model runs.
"""
from __future__ import annotations

import re
from typing import Any

CODES = ("INT-180", "INT-181")

SPECS: dict[str, tuple[str, str, str, str, str | None, list[str], list[str]]] = {
    "INT-180": ("Change an order in flight",
                "A change found on site during installation (or asked for on the order) - without cancelling the order. "
                "The engineer's own network parameters are applied at once to the order, its work orders and fulfilment; "
                "a change to the design goes to Presales; a change to the price is requoted as the next version of the "
                "same quote, approved and (when the customer pays more) accepted by the customer - meanwhile only the "
                "installation waits - then reconciled into the order, its lines, work orders and provisioning. Past the "
                "point of no return the order finishes as ordered and the change is placed once the service is live.",
                "orders", "🔀", "order",
                ["order_id", "work_order_id", "pricing_attributes", "technical_attributes", "quantity", "offering_name",
                 "site_address", "strategy", "reason"],
                ["Site survey found the customer needs 200 Mbps on order 12", "Order 12: VLAN ID 340 instead of 120",
                 "Change order 12 in flight: CPE type Juniper, reason the rack has no space"]),
    "INT-181": ("Withdraw a revision",
                "The change is not going ahead: its quote version is cancelled, the previous version is current again and "
                "the order goes on exactly as ordered.", "orders", "↩️", "order",
                ["revision_ref", "reason"], ["Withdraw revision REV-000004", "Cancel the change REV-12 - the customer changed their mind"]),
}
LABELS: dict[str, str] = {code: spec[0] for code, spec in SPECS.items()}

LIB: dict[str, dict[str, Any]] = {
    "work_order_id": {"label": "Found on work order", "type": "record", "record_type": "work_order",
                      "help": "The installation (or survey) job where the change was found - blank when raised on the order"},
    "strategy": {"label": "How to apply a price change", "type": "picklist", "default": None, "values": ["in_flight", "after_activation"],
                 "help": "in_flight: requote, then reconcile the order as it goes (the installation waits); after_activation: "
                         "finish the order as ordered and change the service once it is live. Blank = your policy"},
    "revision_ref": {"label": "Revision", "placeholder": "e.g. REV-000004"},
    "reason": {"label": "What was found / why", "type": "textarea", "placeholder": "e.g. the customer's floor needs a 40 m cable run and a second CPE"},
    "site_address": {"label": "New site address", "help": "Only when the service has to move - blank keeps the site"},
}
OVERRIDES: dict[tuple[str, str], dict[str, Any]] = {
    **{(code, key): LIB[key] for code, spec in SPECS.items() for key in spec[5] if key in LIB},
    ("INT-180", "pricing_attributes"): {"label": "Options that change", "type": "attributes", "source": "@offering_attributes:pricing",
                                        "help": "Change only what differs from the order - a priced option is requoted"},
    ("INT-180", "technical_attributes"): {"label": "Technical parameters that change", "type": "attributes",
                                          "source": "@offering_attributes:technical",
                                          "help": "The engineer's own network parameters are applied at once; ones that change the "
                                                  "design go to Presales; ones that change the price are requoted"},
    ("INT-180", "quantity"): {"label": "New quantity", "type": "number", "default": None},
    ("INT-180", "offering_name"): {"label": "Change the product to", "type": "picklist", "source": "@offerings", "default": None},
    ("INT-181", "reason"): {"label": "Why", "type": "textarea"},
}
REQUIRED: dict[str, list[str]] = {"INT-180": ["order_id"], "INT-181": ["revision_ref"]}


def missing(code: str, entities: dict[str, Any]) -> list[str]:
    if code == "INT-180" and not any(entities.get(k) not in (None, "", {}, []) for k in
                                     ("pricing_attributes", "technical_attributes", "quantity", "offering_name", "site_address")):
        return ["what changes (options, technical parameters, quantity, product or site)"]
    return []


_REV = r"\bREV[-\s]?(\d{1,6})\b"
RULES: list[tuple[str, re.Pattern]] = [
    ("INT-181", re.compile(r"\b(?:withdraw|cancel|drop|abandon|undo)\b[^.]{0,30}(?:\brevision\b|\bchange\b)?[^.]{0,10}" + _REV, re.I)),
    ("INT-180", re.compile(r"\b(?:change|revise|amend|modify|update)\s+(?:the\s+)?order\s*#?\s*\d+\s+in[\s-]flight\b"
                           r"|\bin[\s-]flight\s+(?:order\s+)?change\b"
                           r"|\b(?:site\s+survey|on\s+site|during\s+(?:the\s+)?installation|installer|engineer)\b[^.]{0,40}\b(?:found|needs?|requires?|discovered)\b[^.]{0,80}\border\s*#?\s*\d+"
                           r"|\border\s*#?\s*\d+\b[^.]{0,40}\b(?:instead\s+of)\b", re.I)),
]


def extract(code: str, text: str, fields: dict[str, Any], loose: dict[str, Any]) -> dict[str, Any]:
    e: dict[str, Any] = {k: fields[k] for k in SPECS[code][5] if fields.get(k) not in (None, "")}
    t = " ".join(text.split())
    if code == "INT-181":
        if "revision_ref" not in e and (m := re.search(_REV, t, re.I)):
            e["revision_ref"] = f"REV-{int(m.group(1)):06d}"
        if "reason" not in e and (m := re.search(r"(?:\s[-–—]\s|:\s|\bbecause\b\s*)(.+)$", t)):
            e["reason"] = m.group(1).strip()[:1000]
        return e
    if "order_id" not in e and (m := re.search(r"\border\s*#?\s*(\d+)", t, re.I)):
        e["order_id"] = int(m.group(1))
    if "work_order_id" not in e and (m := re.search(r"\bwork\s*order\s*#?\s*(\d+)", t, re.I)):
        e["work_order_id"] = int(m.group(1))
    if "reason" not in e and (m := re.search(r"\b(?:reason|because)\b[:\s]+(.+)$", t, re.I)):
        e["reason"] = m.group(1).strip()[:1000]
    if "technical_attributes" not in e and "pricing_attributes" not in e:
        # "VLAN ID 340 instead of 120" / "needs 200 Mbps" / "CPE type: Juniper"
        found: dict[str, str] = {}
        for m in re.finditer(r"\b([A-Z][A-Za-z ]{1,30}?)\s*[:=]\s*([\w.\- ]{1,40}?)(?=,|;|\.|$|\s+(?:and|reason|because)\b)", t):
            if m.group(1).strip().lower() not in ("order", "reason", "work order"):
                found[m.group(1).strip()] = m.group(2).strip()
        if (m := re.search(r"\b([A-Z][A-Za-z ]{1,25}?)\s+(\S+(?:\s*(?:mbps|gbps|kbps|m|metres|meters))?)\s+instead\s+of\b", t, re.I)):
            found.setdefault(m.group(1).strip(), m.group(2).strip())
        if (m := re.search(r"\b(\d+(?:\.\d+)?\s*(?:mbps|gbps))\b", t, re.I)) and not any("bandwidth" in k.lower() for k in found):
            found["Bandwidth"] = m.group(1).replace(" ", " ")
        if found:
            e["technical_attributes"] = found  # each is checked against the product design - a priced one is requoted
    if "strategy" not in e:
        if re.search(r"\b(?:after|once)\s+(?:go[\s-]?live|activation|it\s+is\s+live|live)\b|\bdon'?t\s+(?:disturb|touch)\s+the\s+order\b", t, re.I):
            e["strategy"] = "after_activation"
    return e


NEXT: dict[str, list[tuple[str, str]]] = {
    "INT-180": [("INT-06", "Approve the requoted version"), ("INT-181", "Withdraw the change")],
    "INT-181": [("INT-26", "Close the installation as ordered")],
}

TRAINING: list[tuple[str, list[tuple[str, dict[str, Any]]]]] = [
    ("INT-180", [("Order {id}: VLAN ID 340 instead of 120", {"order_id": "{id}"}),
                 ("Change order {id} in flight: Bandwidth: 200 Mbps", {"order_id": "{id}"})]),
    ("INT-181", [("Withdraw revision REV-000004", {"revision_ref": "REV-000004"})]),
]
FLOW_FIELDS: dict[str, list[str]] = {code: list(spec[5]) for code, spec in SPECS.items()}
RESULTS: dict[str, dict[str, list[str]]] = {
    "INT-180": {"revision": [], "revision_status": ["draft", "presales", "approval", "customer", "scheduled", "applied"], "kind": [],
                "monthly_delta": [], "order_id": []},
    "INT-181": {"revision": [], "revision_status": ["withdrawn"]},
}
