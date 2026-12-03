"""Material Management intents (crm_core/material_service.py and material_orders.py do the work,
orchestration/actions_materials.py builds the steps). A module of its own - licence "material_management"
(app/licensing.py MATERIAL_INTENTS) - so a tenant without it never sees them.

  INT-182 Reserve an order's materials - its products' material lists, set aside at the warehouse serving the site;
          what isn't in stock raises a purchase requisition
  INT-183 Issue an order's materials - out of the store with the engineer, or shipped to the customer
  INT-184 Release an order's materials - reservations back, what went out and wasn't installed returned
  INT-185 Receive goods - against a purchase order, or a material straight into a location; fills the orders waiting
  INT-186 Raise a purchase requisition - a material, how many, delivered where

Recognised by phrase rules that need the word "material(s)" (with an order number), "goods receipt" / a PO number,
"requisition", or a material code in capitals - never a number / SIM reservation of the consumer journey (INT-162), an
equipment shipment or availability check of Order Management.
"""
from __future__ import annotations

import re
from typing import Any

CODES = ("INT-182", "INT-183", "INT-184", "INT-185", "INT-186")

SPECS: dict[str, tuple[str, str, str, str, str | None, list[str], list[str]]] = {
    "INT-182": ("Reserve an order's materials",
                "Material Management sets aside what the order needs - each product's material list, or its service type's "
                "(fixed, fixed wireless, mobile) for how it is installed - at the warehouse serving the site. What isn't in "
                "stock is short and, with requisitions on, a purchase requisition is raised for the order.",
                "materials", "📦", "order", ["order_id"],
                ["Reserve the materials for order 12", "Set aside the materials for order 12", "Check materials for order 12"]),
    "INT-183": ("Issue an order's materials",
                "The materials set aside for the order leave the store - with the engineer on the installation job (the pick "
                "list goes on the job sheet), or shipped to the customer. Serialised units are picked and recorded against "
                "the order.", "materials", "🚚", "order", ["order_id", "to", "work_order_id"],
                ["Issue the materials for order 12 to the engineer", "Ship the materials of order 12 to the customer"]),
    "INT-184": ("Release an order's materials",
                "Gives back what the order holds in Material Management: reservations return to stock, what went out and wasn't "
                "installed is returned, requisitions raised for its shortage and not ordered yet are cancelled.",
                "materials", "↩️", "order", ["order_id", "reason"],
                ["Release the materials of order 12", "Return the stock held for order 12 - the customer cancelled"]),
    "INT-185": ("Receive goods",
                "Goods in: against a purchase order (everything open on it), or a material straight into a location. The orders "
                "short of the material get it, oldest first - and a fulfilment plan waiting for its materials goes on.",
                "materials", "📥", None, ["purchase_order", "material", "location", "quantity", "serials", "reference"],
                ["Receive PO-000004", "Goods receipt: 50 ONT-GPON into WH-CENTRAL", "Received 20 SIM-USIM at WH-CENTRAL"]),
    "INT-186": ("Raise a purchase requisition",
                "Asks for a material to be bought: how many, delivered where, from which vendor. Approved by a manager when "
                "Material Management asks for approval (Setup), then ordered and received.",
                "materials", "🧾", None, ["material", "quantity", "location", "vendor", "note"],
                ["Raise a purchase requisition for 100 ONT-GPON", "Buy 50 more RTR-WIFI6 for WH-CENTRAL", "Replenish the stock"]),
}
LABELS: dict[str, str] = {code: spec[0] for code, spec in SPECS.items()}

LIB: dict[str, dict[str, Any]] = {
    "to": {"label": "Issue to", "type": "picklist", "values": ["engineer", "customer"], "default": "engineer",
           "help": "engineer: out with the installation job; customer: shipped (a SIM, a self-install router)"},
    "purchase_order": {"label": "Purchase order", "placeholder": "e.g. PO-000004", "help": "Blank: receive a material straight in"},
    "material": {"label": "Material", "placeholder": "Its code or name - e.g. ONT-GPON"},
    "location": {"label": "Location", "placeholder": "e.g. WH-CENTRAL", "help": "Blank: the default warehouse"},
    "serials": {"label": "Serial numbers", "type": "textarea", "help": "One per unit of a serialised material - separated by spaces, commas or lines"},
    "vendor": {"label": "Vendor", "help": "Blank: the material's own vendor"},
}
OVERRIDES: dict[tuple[str, str], dict[str, Any]] = {
    **{(code, key): LIB[key] for code, spec in SPECS.items() for key in spec[5] if key in LIB},
    ("INT-185", "quantity"): {"label": "Quantity", "type": "number", "default": None, "help": "Blank with a purchase order: all that is open"},
    ("INT-186", "quantity"): {"label": "Quantity", "type": "number", "default": None, "help": "Blank: replenish every material at its reorder point"},
    ("INT-184", "reason"): {"label": "Why", "type": "textarea"},
    ("INT-186", "note"): {"label": "Note", "type": "textarea"},
    ("INT-185", "reference"): {"label": "Reference", "placeholder": "e.g. the delivery note number"},
}
REQUIRED: dict[str, list[str]] = {"INT-182": ["order_id"], "INT-183": ["order_id"], "INT-184": ["order_id"], "INT-185": [], "INT-186": []}


def missing(code: str, entities: dict[str, Any]) -> list[str]:
    if code == "INT-185" and not entities.get("purchase_order") and not (entities.get("material") and entities.get("quantity")):
        return ["the purchase order - or the material and how many"]
    return []


# only "material(s)" - "check stock for order 12" is Order Management's availability check
_MAT = r"(?:materials?)"
_PO = r"\b(?:PO|PR)-?(\d{1,6})\b"
_CODE = r"([A-Z0-9][A-Z0-9._/-]{2,39})"  # a material / location code is written in capitals (ONT-GPON, WH-CENTRAL)
_CODED = r"\d+(?:\.\d+)?\s*(?:x\s*)?(?=[A-Z0-9._/-]*[A-Z])[A-Z0-9][A-Z0-9._/-]{2,}"
RULES: list[tuple[str, re.Pattern]] = [
    ("INT-185", re.compile(r"\b(?i:receive|received|goods\s+receipt|book\s+in|booked\s+in)\b[^.]{0,30}" + _PO
                           + r"|\b(?i:goods\s+(?:receipt|in))\b|\b(?i:received|receive)\s+" + _CODED + r"\s+(?i:at|into|in)\s+[A-Z]")),
    ("INT-186", re.compile(r"\b(?i:(?:raise|create|open)\s+(?:a\s+)?(?:purchase\s+)?requisition)\b|\b(?i:replenish\b[^.]{0,20}\bstock)\b"
                           r"|\b(?i:buy|purchase|reorder)\s+" + r"\d+(?:\.\d+)?\s+(?i:more\s+)?(?=[A-Z0-9._/-]*[A-Z])[A-Z0-9][A-Z0-9._/-]{2,}"
                           r"(?:\s+(?i:for|into|to)\s+[A-Z]{2,}[-\w]*)?\b(?!\s+(?i:for|to)\s+[a-z])")),
    ("INT-184", re.compile(r"\b(?:release|return|give\s+back|free)\b[^.]{0,25}\b" + _MAT + r"\b[^.]{0,30}\border\s*#?\s*\d+", re.I)),
    ("INT-183", re.compile(r"\b(?:issue|ship|send|pick)\b[^.]{0,25}\b" + _MAT + r"\b[^.]{0,30}\border\s*#?\s*\d+"
                           r"|\bpick\s+list\b[^.]{0,30}\border\s*#?\s*\d+", re.I)),
    ("INT-182", re.compile(r"\b(?:reserve|set\s+aside|allocate|check|hold)\b[^.]{0,25}\b" + _MAT + r"\b[^.]{0,30}\border\s*#?\s*\d+"
                           r"|\border\s*#?\s*\d+\b[^.]{0,30}\b(?:materials?\s+(?:reservation|availability)|reserve\s+(?:the\s+)?materials?)\b", re.I)),
]


def extract(code: str, text: str, fields: dict[str, Any], loose: dict[str, Any]) -> dict[str, Any]:
    e: dict[str, Any] = {k: fields[k] for k in SPECS[code][5] if fields.get(k) not in (None, "")}
    t = " ".join(str(text or "").split())
    if code in ("INT-182", "INT-183", "INT-184"):
        if "order_id" not in e and (m := re.search(r"\border\s*#?\s*(\d+)", t, re.I)):
            e["order_id"] = int(m.group(1))
        if code == "INT-183":
            if "to" not in e:
                e["to"] = "customer" if re.search(r"\b(?:ship|send)\b|\bto\s+the\s+customer\b|\bcustomer\b", t, re.I) and not re.search(r"\bengineer|technician|installer\b", t, re.I) else "engineer"
            if "work_order_id" not in e and (m := re.search(r"\b(?:work\s*order|WO)[-\s#]*(\d+)", t, re.I)):
                e["work_order_id"] = int(m.group(1))
        if code == "INT-184" and "reason" not in e and (m := re.search(r"(?:\s[-–—]\s|:\s|\bbecause\b\s*)(.+)$", t)):
            e["reason"] = m.group(1).strip()[:500]
        return e
    if code == "INT-185":
        if "purchase_order" not in e and (m := re.search(_PO, t, re.I)):
            e["purchase_order"] = f"PO-{int(m.group(1)):06d}"
        if "purchase_order" not in e:
            if (m := re.search(r"\b(\d+(?:\.\d+)?)\s*(?:x\s*)?" + _CODE + r"\s+(?:at|into|in|to)\s+" + _CODE, t)):
                e.setdefault("quantity", float(m.group(1)))
                e.setdefault("material", m.group(2))
                e.setdefault("location", m.group(3))
        if "serials" not in e and (m := re.search(r"\bserials?(?:\s+numbers?)?\s*[:=]?\s*([A-Za-z0-9][A-Za-z0-9,;\s-]+)$", t, re.I)):
            e["serials"] = m.group(1).strip()
        return e
    # INT-186
    if (m := re.search(r"\b(\d+(?:\.\d+)?)\s+(?:more\s+)?(?:x\s*)?" + _CODE + r"(?:\s+(?:for|into|to)\s+" + _CODE + r")?", t)):
        e.setdefault("quantity", float(m.group(1)))
        e.setdefault("material", m.group(2))
        if m.group(3):
            e.setdefault("location", m.group(3))
    if "vendor" not in e and (m := re.search(r"\bfrom\s+([A-Z][\w&. -]{1,60}?)(?:\s*$|[.,;])", t)):
        e["vendor"] = m.group(1).strip()
    return e


NEXT: dict[str, list[tuple[str, str]]] = {
    "INT-182": [("INT-183", "Issue the materials"), ("INT-186", "Raise a requisition for what is short")],
    "INT-183": [("INT-26", "Close the installation")],
    "INT-185": [("INT-182", "Reserve materials for an order")],
    "INT-186": [("INT-185", "Receive the goods")],
}

TRAINING: list[tuple[str, list[tuple[str, dict[str, Any]]]]] = [
    ("INT-182", [("Reserve the materials for order {id}", {"order_id": "{id}"}), ("Check materials for order {id}", {"order_id": "{id}"})]),
    ("INT-183", [("Issue the materials for order {id} to the engineer", {"order_id": "{id}", "to": "engineer"})]),
    ("INT-184", [("Release the materials of order {id}", {"order_id": "{id}"})]),
    ("INT-185", [("Receive PO-000004", {"purchase_order": "PO-000004"})]),
    ("INT-186", [("Raise a purchase requisition for 100 ONT-GPON", {"quantity": 100, "material": "ONT-GPON"})]),
]
FLOW_FIELDS: dict[str, list[str]] = {code: list(spec[5]) for code, spec in SPECS.items()}
RESULTS: dict[str, dict[str, list[str]]] = {
    "INT-182": {"status": ["ok", "short", "skipped"], "note": [], "requisitions": []},
    "INT-183": {"status": ["ok", "short", "skipped"], "note": [], "pick_list": []},
    "INT-184": {"status": ["ok", "skipped"], "note": []},
    "INT-185": {"purchase_order": [], "filled": []},
    "INT-186": {"purchase_order": [], "status": ["requested", "approved"]},
}
