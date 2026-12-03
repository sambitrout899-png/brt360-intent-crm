"""Product Master intents (crm_core/product_master.py does the work, orchestration/actions_product_master.py builds the steps).

  INT-166 Create or update a product master record - code, SID type, classification, descriptions, channels,
          billing data, provisioning data; a new product with a list price gets its draft sales offering
  INT-167 Enrich a product with AI - the tenant's model proposes descriptions, classification, billing and
          provisioning data and the service decomposition; from the command bar only empty fields are filled
  INT-168 Define a service or resource specification - a CFS, RFS or resource of the service catalog (or
          load the SID starter library)
  INT-169 Map a product to its services - product -> CFS, CFS -> RFS, RFS -> resource
  INT-170 Move a product through its catalog lifecycle - concept, design, review, approved, launched, retired
  INT-171 Publish the product catalog - a numbered release to CRM, Billing and Provisioning, gated per layer
  INT-172 Check a product's catalog readiness - what each layer still needs, and its data quality
  INT-173 Connect a catalog sync system - billing, provisioning, orchestration or inventory: what it receives,
          its field mapping and value maps, how it is reached (simulated, Integration Hub, BRT 360 Inventory)
  INT-174 Sync the catalog with a system - what is new, changed or retired since it was last sent
  INT-175 Reconcile and cross-reference - compare with what the system holds, link matching records, or link /
          unlink one by hand (crm_core/catalog_sync.py)

Recognised by phrase rules before any model runs (the trained model's prompt stays unchanged); their
training examples are appended last.
"""
from __future__ import annotations

import re
from typing import Any

CODES = ("INT-166", "INT-167", "INT-168", "INT-169", "INT-170", "INT-171", "INT-172", "INT-173", "INT-174", "INT-175")

# code -> (label, description, category, icon, target, fields, examples)
SPECS: dict[str, tuple[str, str, str, str, str | None, list[str], list[str]]] = {
    "INT-166": ("Create or update a product master record",
                "The governed record of a product in the Product Master (TM Forum SID): code, SID type, classification, "
                "descriptions, sales channels, billing data and provisioning data. A new product with a list price gets its "
                "draft offering in the sales catalog - on sale once published to CRM.",
                "products", "🗂️", None,
                ["catalog_item", "code", "sid_type", "product_line", "family", "category", "short_description", "long_description",
                 "marketing_copy", "tags", "channels", "brand", "owner_name", "list_price", "segment", "charge_code", "gl_code",
                 "tax_category", "revenue_type", "billing_frequency", "proration", "service_type", "fulfilment_pattern",
                 "activation_system", "lead_time_days", "launch_date", "end_of_sale"],
                ["Create product master record Home Fiber 300 at 999 for B2C", "Set the GL account of Home Fiber 300 to 4100-Broadband Revenue"]),
    "INT-167": ("Enrich a product with AI",
                "The AI model reads the product and proposes its descriptions, classification, tags, billing and provisioning "
                "data and its CFS / RFS / resource decomposition, each with a reason, and reviews what looks wrong. Run here it "
                "fills only what is empty; the Product Master page shows every proposal to accept one by one.",
                "products", "✨", None, ["catalog_item", "aspects"],
                ["Enrich Home Fiber 300 with AI", "Use AI to write the descriptions for Business Fiber 1G"]),
    "INT-168": ("Define a service or resource specification",
                "A customer facing service (what the customer gets - Internet Access), a resource facing service (how the "
                "network delivers it - GPON Access) or a resource (ONT, SIM, IP address) of the service catalog, with its "
                "technology, the system that realises it and its characteristics. Or load the SID starter library.",
                "products", "🧱", None,
                ["layer", "spec_name", "spec_code", "description", "technology", "system", "characteristics", "realised_by",
                 "spec_lifecycle", "starter_library"],
                ["Define a CFS called Internet Access", "Load the SID starter library", "Define resource ONT used by GPON Access"]),
    "INT-169": ("Map a product to its services",
                "How a product decomposes for provisioning: the product is realised by customer facing services, each by "
                "resource facing services, each using resources - with cardinality, a role and an optional condition.",
                "products", "🔗", None, ["catalog_item", "service_spec", "parent_spec", "min_qty", "max_qty", "role", "condition", "unmap"],
                ["Map Home Fiber 300 to Internet Access", "Map GPON Access to resource ONT"]),
    "INT-170": ("Move a product through its catalog lifecycle",
                "Concept -> design -> review -> approved -> launched -> retired: submit for review, approve, send back (with "
                "the reason), launch, revise a launched product, or retire it (its customers move to a replacement).",
                "products", "🚦", None, ["catalog_item", "lifecycle_action", "note", "replacement_offering_name"],
                ["Submit Home Fiber 300 for review", "Approve Home Fiber 300 for launch", "Send Home Fiber 300 back to design - the price is missing"]),
    "INT-171": ("Publish the product catalog",
                "A numbered catalog release: product offerings to CRM (the sales catalog goes live), charge offers to Billing "
                "and service catalog entries to Provisioning. Each layer gets only the products ready for it; the rest are "
                "listed with what they still need.",
                "products", "📡", None, ["products", "targets", "notes"],
                ["Publish the catalog", "Publish Home Fiber 300 to billing and provisioning"]),
    "INT-172": ("Check a product's catalog readiness",
                "What CRM, Billing and Provisioning each still need before a product can reach them, its data quality "
                "score and what changed since it was last published - for one product or the whole catalog.",
                "products", "🩺", None, ["catalog_item"],
                ["Is Home Fiber 300 ready to publish?", "Check catalog readiness"]),
    "INT-173": ("Connect a catalog sync system",
                "A downstream system the catalog is kept in step with - billing, a provisioning / service catalog, a service "
                "orchestrator or a resource inventory: which records it receives (products, services, resources) and which of "
                "them, its field mapping and value maps, when it syncs (by hand or with every publication) and how it is reached "
                "(simulated, an Integration Hub operation, or BRT 360's own Inventory). Start from a template.",
                "products", "🔌", None,
                ["system_code", "system_name", "template", "system_kind", "delivery", "sync_entities", "sync_trigger", "product_lines",
                 "sid_types", "technologies", "only_used", "mapping", "keep_unmapped", "push_operation", "pull_operation", "reply_id_path",
                 "pull_items_path", "pull_id_path", "pull_code_path", "system_active", "description"],
                ["Connect the billing system for catalog sync", "Connect BRT 360 Inventory to the catalog"]),
    "INT-174": ("Sync the catalog with a system",
                "Sends a connected system what is new (created there), changed since it was last sent (updated) or retired - "
                "each record mapped to the system's fields and carrying its ids in the other systems. A product goes once it "
                "is ready for the layer the system is fed from; one record failing never stops the rest.",
                "products", "🔄", None, ["system_code", "products", "force"],
                ["Sync the catalog with billing", "Sync Home Fiber 300 with the service catalog"]),
    "INT-175": ("Reconcile and cross-reference the catalog",
                "Compares what a connected system holds with the catalog - in step, changed here, only there, missing there, "
                "never sent - and cross-references records that match by code or name, so nothing is created twice. Or links "
                "(unlinks) one record to its id in that system by hand.",
                "products", "🧭", None, ["system_code", "xref_action", "entity_kind", "entity_name", "external_id", "external_code", "auto_link"],
                ["Reconcile the catalog with the inventory", "Cross-reference Home Fiber 300 to CO-1001 in billing"]),
}
LABELS: dict[str, str] = {code: spec[0] for code, spec in SPECS.items()}

LIB: dict[str, dict[str, Any]] = {
    "catalog_item": {"label": "Product", "placeholder": "e.g. Home Fiber 300 (name or product code)"},
    "code": {"label": "Product code", "placeholder": "e.g. PO-HOME-FIB-300", "help": "Blank on a new product = made from its name"},
    "sid_type": {"label": "SID type", "type": "picklist", "values": ["product_offering", "bundled_offering", "product_specification"], "default": None,
                 "help": "Product Offering (sold on its own), Bundled Product Offering (several products sold together) or "
                         "Product Specification (an atomic product offerings are made of)"},
    "product_line": {"label": "Product line", "placeholder": "e.g. broadband, mobile, voip, equipment"},
    "family": {"label": "Family", "placeholder": "e.g. Home Fibre"},
    "category": {"label": "Category", "placeholder": "e.g. Consumer / Broadband / Fibre"},
    "short_description": {"label": "Short description", "help": "One line sales and customers see"},
    "long_description": {"label": "Description", "type": "textarea"},
    "marketing_copy": {"label": "Marketing copy", "type": "textarea"},
    "tags": {"label": "Tags", "placeholder": "e.g. fibre, home, unlimited"},
    "channels": {"label": "Sales channels", "placeholder": "e.g. retail_store, online, app",
                 "help": "retail_store, online, app, call_center, b2b_direct, partner, wholesale"},
    "brand": {"label": "Brand"},
    "owner_name": {"label": "Product manager"},
    "list_price": {"label": "Monthly list price", "type": "money", "help": "A new product only - its sales catalog offering is made as a draft"},
    "charge_code": {"label": "Charge code", "placeholder": "e.g. RC-FIB300"},
    "gl_code": {"label": "GL account", "placeholder": "e.g. 4100-Broadband Revenue"},
    "tax_category": {"label": "Tax category", "placeholder": "e.g. telecom_services_standard"},
    "revenue_type": {"label": "Revenue type", "type": "picklist", "default": None,
                     "values": ["recurring_service", "usage", "one_time", "equipment", "installation", "value_added"]},
    "billing_frequency": {"label": "Billing frequency", "type": "picklist", "default": None,
                          "values": ["monthly", "quarterly", "annual", "one_time", "per_use", "prepaid_validity"]},
    "proration": {"label": "Proration", "type": "picklist", "values": ["daily", "none"], "default": None},
    "service_type": {"label": "Service type", "placeholder": "e.g. FTTH broadband, 5G FWA, Mobile prepaid"},
    "fulfilment_pattern": {"label": "Fulfilment pattern", "placeholder": "e.g. Install, activate and test"},
    "activation_system": {"label": "Activation system", "placeholder": "e.g. OSS activation, HSS / UDM"},
    "lead_time_days": {"label": "Lead time (days)", "type": "number"},
    "launch_date": {"label": "Launch date", "type": "date"},
    "end_of_sale": {"label": "End of sale", "type": "date"},
    "aspects": {"label": "What to enrich", "placeholder": "descriptions, classification, billing, provisioning, services, review",
                "help": "Blank = everything"},
    "layer": {"label": "Layer", "type": "picklist", "values": ["cfs", "rfs", "resource"], "default": None,
              "help": "cfs = customer facing service, rfs = resource facing service, resource = a network or IT resource"},
    "spec_name": {"label": "Specification name", "placeholder": "e.g. Internet Access, GPON Access, ONT"},
    "spec_code": {"label": "Specification code"},
    "technology": {"label": "Technology", "placeholder": "e.g. GPON, 5G NR, IMS"},
    "system": {"label": "Realised by system", "placeholder": "e.g. OSS activation, HSS / UDM, IPAM"},
    "characteristics": {"label": "Characteristics", "type": "textarea", "placeholder": "Speed: 100 Mbps|300 Mbps|1 Gbps; VLAN; Static IP: Yes|No",
                        "help": "name: value|value - separated by ;"},
    "realised_by": {"label": "Realises (the layer above)", "placeholder": "e.g. GPON Access",
                    "help": "An RFS names the CFS it realises; a resource the RFS that uses it"},
    "spec_lifecycle": {"label": "Status", "type": "picklist", "values": ["draft", "active", "retired"], "default": None},
    "starter_library": {"label": "Load the SID starter library", "type": "boolean", "default": False,
                        "help": "Reference services and resources for fibre, 5G FWA, mobile, voice, TV, Wi-Fi and business VPN - only what is missing"},
    "service_spec": {"label": "Service or resource", "placeholder": "e.g. Internet Access"},
    "parent_spec": {"label": "Under service", "placeholder": "e.g. GPON Access",
                    "help": "Blank = the product itself is realised by it; else the CFS / RFS that it realises"},
    "min_qty": {"label": "At least", "type": "number", "default": 1},
    "max_qty": {"label": "At most", "type": "number", "default": 1},
    "role": {"label": "Role", "placeholder": "e.g. access, voice"},
    "condition": {"label": "Only when", "placeholder": "e.g. Access Medium = Fiber"},
    "unmap": {"label": "Remove the mapping instead", "type": "boolean", "default": False},
    "lifecycle_action": {"label": "Lifecycle step", "type": "picklist", "values": ["design", "submit", "approve", "reject", "launch", "revise", "retire"],
                         "default": None},
    "note": {"label": "Note", "type": "textarea", "help": "Sending back to design needs the reason"},
    "products": {"label": "Products", "placeholder": "Blank = everything approved that is new or changed; or 'all'",
                 "help": "Names or product codes, separated by commas"},
    "targets": {"label": "Publish to", "placeholder": "crm, billing, provisioning", "help": "Blank = all three"},
    "notes": {"label": "Release notes", "type": "textarea"},
    "system_code": {"label": "System", "placeholder": "e.g. BILLING, BRT_INVENTORY - or billing / inventory when there is one",
                    "help": "The connected system's code or name"},
    "system_name": {"label": "System name", "placeholder": "e.g. Oracle BRM"},
    "template": {"label": "Start from", "type": "picklist", "values": ["billing", "service_catalog", "orchestrator", "oss_inventory", "brt_inventory"],
                 "default": None, "help": "A template sets its kind, what it receives and a starting mapping"},
    "system_kind": {"label": "Kind of system", "type": "picklist", "values": ["billing", "provisioning", "orchestration", "inventory"], "default": None},
    "delivery": {"label": "Reached through", "type": "picklist", "values": ["simulated", "hub", "builtin_inventory"], "default": None,
                 "help": "simulated (logged in the Integration Hub), hub (an Integration Hub operation - the real system) or BRT 360's own Inventory"},
    "sync_entities": {"label": "Records it receives", "placeholder": "product, service, resource"},
    "sync_trigger": {"label": "When it syncs", "type": "picklist", "values": ["manual", "on_publish"], "default": None},
    "product_lines": {"label": "Only product lines", "placeholder": "e.g. broadband, mobile", "help": "Blank = every product line"},
    "sid_types": {"label": "Only SID types", "placeholder": "product_offering, bundled_offering, product_specification"},
    "technologies": {"label": "Only technologies", "placeholder": "e.g. GPON, 5G", "help": "Services and resources whose technology has one of these"},
    "only_used": {"label": "Only services / resources products use", "type": "boolean", "default": False},
    "mapping": {"label": "Field mapping", "type": "textarea",
                "help": "JSON per record kind: {\"product\": [{\"target\": \"taxCode\", \"source\": \"taxCategory\", \"map\": {\"telecom_services_standard\": \"GST18\"}}]}"},
    "keep_unmapped": {"label": "Send the fields no rule names", "type": "boolean", "default": True},
    "push_operation": {"label": "Push operation", "placeholder": "e.g. BRM_CHARGE_OFFER_SYNC", "help": "The Integration Hub operation that sends one record"},
    "pull_operation": {"label": "Pull operation", "placeholder": "e.g. BRM_CHARGE_OFFER_LIST", "help": "The operation that lists what it holds - to reconcile"},
    "reply_id_path": {"label": "Id in the push answer", "placeholder": "e.g. id or result.offerId"},
    "pull_items_path": {"label": "List in the pull answer", "placeholder": "e.g. items"},
    "pull_id_path": {"label": "Id of a listed record", "placeholder": "e.g. id"},
    "pull_code_path": {"label": "Code of a listed record", "placeholder": "e.g. code"},
    "system_active": {"label": "Switched on", "type": "boolean", "default": True},
    "description": {"label": "Description", "type": "textarea"},
    "force": {"label": "Send everything again", "type": "boolean", "default": False, "help": "Also what is in step"},
    "xref_action": {"label": "Do", "type": "picklist", "values": ["reconcile", "link", "unlink"], "default": "reconcile"},
    "entity_kind": {"label": "Record kind", "type": "picklist", "values": ["product", "service", "resource"], "default": None},
    "entity_name": {"label": "Product, service or resource", "placeholder": "e.g. Home Fiber 300, GPON Access, ONT"},
    "external_id": {"label": "Its id in that system", "placeholder": "e.g. CO-1001"},
    "external_code": {"label": "Its code in that system"},
    "auto_link": {"label": "Cross-reference records that match by code or name", "type": "boolean", "default": True},
}
OVERRIDES: dict[tuple[str, str], dict[str, Any]] = {
    ("INT-170", "replacement_offering_name"): {"label": "Customers move to", "help": "Retiring a product on sale needs the product its customers move to",
                                               "show_when": {"field": "lifecycle_action", "in": ["retire"]}},
    ("INT-168", "layer"): {"show_when": {"field": "starter_library", "in": ["", "false"]}},
    ("INT-168", "spec_name"): {"show_when": {"field": "starter_library", "in": ["", "false"]}},
    ("INT-166", "segment"): {"help": "A new product only - who its sales offering is for", "type": "picklist", "values": ["B2C", "B2B", "B2B-SMB", "B2B-Enterprise"],
                             "default": None},
}
REQUIRED: dict[str, list[str]] = {"INT-166": ["catalog_item"], "INT-167": ["catalog_item"], "INT-168": [], "INT-169": ["service_spec"],
                                  "INT-170": ["catalog_item", "lifecycle_action"], "INT-171": [], "INT-172": [], "INT-173": [], "INT-174": [],
                                  "INT-175": ["system_code"]}
OVERRIDES.update({
    ("INT-175", "entity_name"): {"show_when": {"field": "xref_action", "in": ["link", "unlink"]}},
    ("INT-175", "entity_kind"): {"show_when": {"field": "xref_action", "in": ["link", "unlink"]}},
    ("INT-175", "external_id"): {"show_when": {"field": "xref_action", "in": ["link"]}},
    ("INT-175", "external_code"): {"show_when": {"field": "xref_action", "in": ["link"]}},
    ("INT-175", "auto_link"): {"show_when": {"field": "xref_action", "in": ["", "reconcile"]}},
    ("INT-174", "system_code"): {"help": "Blank = every connected system that is switched on"},
})


def _yes(value: Any) -> bool:
    return str(value or "").strip().lower() in ("true", "1", "yes", "on")


def missing(code: str, entities: dict[str, Any]) -> list[str]:
    if code == "INT-168" and not _yes(entities.get("starter_library")):
        return [k for k in ("layer", "spec_name") if entities.get(k) in (None, "")]
    if code == "INT-169" and not (entities.get("catalog_item") or entities.get("parent_spec")):
        return ["catalog_item or parent_spec"]
    if code == "INT-173" and not any(entities.get(k) for k in ("system_code", "system_name", "template")):
        return ["system_code or template"]
    if code == "INT-175" and str(entities.get("xref_action") or "reconcile").lower() in ("link", "unlink"):
        need = ["entity_name"] + (["external_id"] if str(entities.get("xref_action")).lower() == "link" else [])
        return [k for k in need if entities.get(k) in (None, "")]
    return []


_NAME = r"([A-Z0-9][\w&+./-]*(?:\s+[\w&+./-]+){0,6}?)"
_SYNC_OBJECT = r"(?:the\s+)?(?:product\s+)?(?:catalog(?:ue)?|products?|services?|resources?|charge\s+offers?|service\s+specs?\w*|resource\s+specs?\w*)"
RULES: list[tuple[str, re.Pattern]] = [
    ("INT-175", re.compile(r"\breconcil\w*\b[^.]{0,40}\bcatalog(?:ue)?\b|\bcatalog(?:ue)?\b[^.]{0,40}\breconcil\w*\b"
                           r"|\bcross[\s-]?referenc\w*\b|\bun-?link\b[^.]{0,60}\bfrom\b[^.]{0,30}\b(?:billing|provisioning|inventory|orchestrat\w*|system)\b", re.I)),
    ("INT-173", re.compile(r"\b(?:connect|add|set\s+up|register)\b[^.]{0,40}\b(?:system|billing|inventory|orchestrator|service\s+catalog)\b[^.]{0,40}"
                           r"\b(?:catalog(?:ue)?\s+sync|to\s+the\s+catalog|for\s+(?:the\s+)?catalog)\b|\bcatalog\s+sync\s+system\b", re.I)),
    ("INT-174", re.compile(rf"\b(?:re-?)?sync\w*\b[^.]{{0,40}}\b{_SYNC_OBJECT}\b[^.]{{0,40}}\b(?:with|to|into)\b|\bcatalog(?:ue)?\s+sync\b(?!\s+system)"
                           r"|\b(?:re-?)?sync\w*\b[^.]{0,60}\bwith\s+(?:the\s+)?(?:service\s+catalog|orchestrator|resource\s+inventory)\b", re.I)),
    ("INT-171", re.compile(r"\bpublish\w*\b[^.]{0,60}\b(?:catalog(?:ue)?|to\s+(?:crm|billing|provisioning|the\s+(?:billing|provisioning)\s+(?:system|layer)))\b"
                           r"|\bcatalog(?:ue)?\s+(?:release|publication)\b", re.I)),
    ("INT-168", re.compile(r"\b(?:define|create|add|new)\b[^.]{0,20}\b(?:cfs|rfs|customer[\s-]facing\s+service|resource[\s-]facing\s+service|"
                           r"resource\s+spec\w*|service\s+spec\w*)\b|\bload\b[^.]{0,30}\b(?:sid|starter|reference)\s+(?:starter\s+)?(?:library|catalog(?:ue)?)\b"
                           r"|\b(?:define|create|add)\s+(?:a\s+|the\s+)?resource\s+(?!.*\bto\b)\S", re.I)),
    ("INT-169", re.compile(r"\b(?:map|link|decompose)\w*\b[^.]{0,60}\b(?:to|into|onto)\b[^.]{0,10}\b(?:cfs|rfs|resource|service|"
                           r"internet\s+access|voice\s+service|mobile\s+connectivity|fixed\s+wireless\s+access|gpon|ims|iptv|vpn)\b"
                           r"|\b(?:un-?map|unlink)\b[^.]{0,60}\bfrom\b[^.]{0,40}\b(?:service|cfs|rfs|resource)\b", re.I)),
    ("INT-167", re.compile(r"\benrich\w*\b[^.]{0,60}\b(?:with\s+ai|using\s+ai|by\s+ai|ai)\b|\b(?:use|let|ask)\s+(?:the\s+)?ai\b[^.]{0,40}\b(?:enrich|describe|"
                           r"write\s+(?:the\s+)?descriptions?|classify)\b|\bai\s+enrich\w*\b|\benrich\w*\s+(?:the\s+)?product\b", re.I)),
    ("INT-170", re.compile(r"\bsubmit\b[^.]{0,60}\bfor\s+review\b|\b(?:approve|reject|send\s+back)\b[^.]{0,40}\b(?:product|for\s+launch|to\s+design)\b"
                           r"|\bsend\b[^.]{0,60}\bback\s+to\s+design\b|\b(?:revise)\b[^.]{0,30}\bproduct\b|\bmove\b[^.]{0,50}\b(?:to|into)\s+(?:review|design|approved|launch)\b"
                           r"|\bcatalog\s+lifecycle\b", re.I)),
    ("INT-172", re.compile(r"\b(?:catalog(?:ue)?|publication|publish)\s+readiness\b|\bready\s+to\s+publish\b|\bdata\s+quality\b[^.]{0,30}\bproducts?\b"
                           r"|\bwhat\s+(?:does|do)\b[^.]{0,40}\bneed\b[^.]{0,30}\b(?:to\s+publish|for\s+(?:billing|provisioning|crm))\b", re.I)),
    ("INT-166", re.compile(r"\bproduct\s+master\b|\b(?:set|change|update)\s+(?:the\s+)?(?:gl\s+(?:code|account)|charge\s+code|tax\s+category|revenue\s+type|"
                           r"billing\s+frequency|fulfil?ment\s+pattern|service\s+type|product\s+code|sid\s+type)\b", re.I)),
]

_TARGET_WORDS = {"crm": r"\bcrm\b|\bsales\s+catalog", "billing": r"\bbilling\b|\bbrm\b|\bpdc\b", "provisioning": r"\bprovisioning\b|\boss\b|\bservice\s+catalog"}
_ACTION_WORDS = [("submit", r"\bsubmit\b|\bfor\s+review\b"), ("approve", r"\bapprove"), ("reject", r"\breject|\bsend\s+back|\bback\s+to\s+design"),
                 ("revise", r"\brevise"), ("retire", r"\bretire"), ("launch", r"\blaunch"), ("design", r"\binto\s+design\b|\bstart\s+design")]
_FIELD_WORDS = {"gl_code": r"gl\s+(?:code|account)", "charge_code": r"charge\s+code", "tax_category": r"tax\s+category", "revenue_type": r"revenue\s+type",
                "billing_frequency": r"billing\s+frequency", "fulfilment_pattern": r"fulfil?ment\s+pattern", "service_type": r"service\s+type",
                "code": r"product\s+code", "sid_type": r"sid\s+type"}


def _product_name(text: str) -> str | None:
    """The product a sentence is about - "of Home Fiber 300", "Submit Home Fiber 300 for review", "Enrich X with AI"."""
    t = " ".join(text.split()).strip(" .?!")
    for pattern in (r"\b(?:record|product)\s+(?:called\s+|named\s+)?['\"]?(.+?)['\"]?(?:\s+(?:at|for|with|to|in)\b|$)",
                    r"\b(?:of|for|on)\s+(?:the\s+product\s+)?['\"]?([A-Z0-9][^,;]*?)['\"]?(?:\s+(?:to|with|for|as|is)\b|$)",
                    r"^(?:please\s+)?(?:enrich|submit|approve|reject|revise|retire|launch|map|check|is)\s+(?:the\s+product\s+)?['\"]?(.+?)['\"]?"
                    r"(?:\s+(?:with|using|for|to|and|ready)\b|$)"):
        if m := re.search(pattern, t, re.I):
            name = m.group(1).strip(" '\"")
            if name and not re.fullmatch(r"(?:the\s+)?(?:catalog(?:ue)?|it|this|that|ai|readiness)", name, re.I):
                return name
    return None


def extract(code: str, text: str, fields: dict[str, Any], loose: dict[str, Any]) -> dict[str, Any]:
    e: dict[str, Any] = {k: fields[k] for k in SPECS[code][5] if fields.get(k) not in (None, "")}
    if "catalog_item" in SPECS[code][5] and "catalog_item" not in e:
        given = fields.get("offering_name") or fields.get("product") or fields.get("name")
        if given:
            e["catalog_item"] = str(given)
    t = " ".join(text.split())
    if code == "INT-166":
        for field, words in _FIELD_WORDS.items():
            if field not in e and (m := re.search(rf"\b{words}\b(?:\s+of\s+.+?)?\s+(?:to|=|:|as)\s+(.+?)\s*$", t.rstrip(" ."), re.I)):
                e[field] = m.group(1).strip(" '\"")
                if "catalog_item" not in e and (n := re.search(rf"\b{words}\s+of\s+(.+?)\s+(?:to|=|:|as)\s", t, re.I)):
                    e["catalog_item"] = n.group(1).strip(" '\"")
        if "list_price" not in e and (m := re.search(r"\bat\s+(?:[₹$€£]\s*)?(\d[\d,]*(?:\.\d+)?)\b", t)):
            e["list_price"] = float(m.group(1).replace(",", ""))
        if "segment" not in e and (m := re.search(r"\bfor\s+(B2C|B2B(?:-SMB|-Enterprise)?)\b", t, re.I)):
            e["segment"] = {"b2b-smb": "B2B-SMB", "b2b-enterprise": "B2B-Enterprise"}.get(m.group(1).lower(), m.group(1).upper())
        if "catalog_item" not in e and (m := re.search(r"\b(?:product\s+master\s+record|record|product)\s+(?:called\s+|named\s+|for\s+)?['\"]?(.+?)['\"]?"
                                                       r"(?:\s+(?:at|for|with)\b|$)", t, re.I)):
            e["catalog_item"] = m.group(1).strip(" '\"")
    if code == "INT-167" and "aspects" not in e:
        found = [a for a, w in (("descriptions", r"descri|copy|marketing"), ("classification", r"classif|categor"), ("billing", r"billing"),
                                ("provisioning", r"provisioning"), ("services", r"\bservices?\b|decompos|cfs|rfs"), ("review", r"review|check"))
                 if re.search(w, t, re.I)]
        if found:
            e["aspects"] = ", ".join(found)
    if code == "INT-168":
        if re.search(r"\b(?:sid|starter|reference)\s+(?:starter\s+)?(?:library|catalog)", t, re.I):
            e.setdefault("starter_library", True)
        elif "layer" not in e:
            if re.search(r"\bcfs\b|customer[\s-]facing", t, re.I):
                e["layer"] = "cfs"
            elif re.search(r"\brfs\b|resource[\s-]facing", t, re.I):
                e["layer"] = "rfs"
            elif re.search(r"\bresource\b", t, re.I):
                e["layer"] = "resource"
        if "spec_name" not in e and (m := re.search(r"\b(?:called|named)\s+['\"]?(.+?)['\"]?(?:\s+(?:used|realis|under|for|with)\b|$)", t, re.I)
                                     or re.search(r"\b(?:cfs|rfs|resource)\s+['\"]?([A-Z][^,;]*?)['\"]?(?:\s+(?:used|realis|under|for|with)\b|$)", t)):
            e["spec_name"] = m.group(1).strip(" '\"")
        if "realised_by" not in e and (m := re.search(r"\b(?:used\s+by|realis\w*|under|for)\s+(?:the\s+)?['\"]?([A-Z][^,;]*?)['\"]?\s*$", t)):
            e["realised_by"] = m.group(1).strip(" '\"")
    if code == "INT-169":
        if re.search(r"\b(?:un-?map|unlink|remove)\b", t, re.I):
            e.setdefault("unmap", True)
        if m := re.search(r"\b(?:map|link|decompose|un-?map|unlink)\w*\s+(?:the\s+product\s+|service\s+|cfs\s+|rfs\s+)?['\"]?(.+?)['\"]?\s+"
                          r"(?:to|into|onto|from)\s+(?:the\s+)?(?:cfs\s+|rfs\s+|resource\s+|service\s+)?['\"]?(.+?)['\"]?\s*$", t.rstrip(" ."), re.I):
            source, target = m.group(1).strip(), m.group(2).strip()
            e.setdefault("service_spec", target)
            # a product, or a service mapped to the layer below it - the copilot tells them apart by the catalog
            if re.search(r"\b(?:rfs|resource)\b", t, re.I) and not re.search(r"\bproduct\b", t, re.I):
                e.setdefault("parent_spec", source)
            else:
                e.setdefault("catalog_item", source)
    if code == "INT-170":
        if "lifecycle_action" not in e:
            for action, words in _ACTION_WORDS:
                if re.search(words, t, re.I):
                    e["lifecycle_action"] = action
                    break
        if "replacement_offering_name" not in e and (m := re.search(r"\b(?:move|migrate)\s+(?:its\s+|the\s+)?customers\s+to\s+(.+?)\s*$", t.rstrip(" ."), re.I)
                                                     or re.search(r"\breplace\w*\s+(?:it\s+)?with\s+(.+?)\s*$", t.rstrip(" ."), re.I)):
            e["replacement_offering_name"] = m.group(1).strip(" '\"")
        if "catalog_item" not in e and (m := re.search(r"^(?:please\s+)?(?:submit|approve|reject|revise|retire|launch|send\s+back|send)\s+(?:the\s+product\s+)?"
                                                       r"['\"]?(.+?)['\"]?(?:\s+(?:for|to|and|because|back|-)\b|\s+[-–—]\s|$)", t.rstrip(" ."), re.I)):
            e["catalog_item"] = m.group(1).strip(" '\"")
        if "note" not in e and (m := re.search(r"(?:\bbecause\b|\s[-–—]\s)\s*(.+)$", t, re.I)):
            e["note"] = m.group(1).strip(" .")[:500]
    if code == "INT-171":
        targets = [k for k, w in _TARGET_WORDS.items() if re.search(w, t, re.I)]
        if targets and "targets" not in e:
            e["targets"] = ", ".join(targets)
        if "products" not in e and (m := re.search(r"\bpublish\w*\s+(?!the\s+catalog|catalog)(?:the\s+product\s+)?['\"]?(.+?)['\"]?\s+to\s+(?:crm|billing|provisioning|the)\b", t, re.I)):
            e["products"] = m.group(1).strip(" '\"")
    if code in ("INT-173", "INT-174", "INT-175"):
        _sync_fields(code, t, e)
    if code in ("INT-167", "INT-172") and "catalog_item" not in e:
        name = _product_name(re.sub(r"\b(?:with|using|by)\s+ai\b", "", t, flags=re.I).strip())
        if name and not (code == "INT-172" and re.fullmatch(r"catalog(?:ue)?\s+readiness", name, re.I)):
            e["catalog_item"] = re.sub(r"^(?:is\s+)", "", name, flags=re.I)
    return e


_SYSTEM_WORDS = [("brt_inventory", r"\b(?:brt\s*360|our|own|built[\s-]?in)\s+inventory\b"), ("billing", r"\bbilling\b|\bbrm\b|\bcharge\s+offers?\b"),
                 ("orchestrator", r"\borchestrat\w*\b"), ("service_catalog", r"\bservice\s+catalog\b|\bprovisioning\b"),
                 ("oss_inventory", r"\binventory\b")]
_KIND_OF_TEMPLATE = {"brt_inventory": "inventory", "billing": "billing", "orchestrator": "orchestration", "service_catalog": "provisioning",
                     "oss_inventory": "inventory"}


def _sync_fields(code: str, t: str, e: dict[str, Any]) -> None:
    """The system a sync sentence names, and what it asks for."""
    named = next((key for key, words in _SYSTEM_WORDS if re.search(words, t, re.I)), None)
    if code == "INT-173":
        if named and "template" not in e and "system_kind" not in e:
            e["template"] = named
        if "system_code" not in e and (m := re.search(r"\b(?:called|named|code)\s+['\"]?([A-Za-z][\w-]{1,39})['\"]?", t)):
            e["system_code"] = m.group(1)
        if "sync_trigger" not in e and re.search(r"\b(?:with\s+every|on|each|every)\s+(?:catalog\s+)?publi\w+\b", t, re.I):
            e["sync_trigger"] = "on_publish"
        return
    if "system_code" not in e:
        if m := re.search(r"\b(?:with|to|in|into|from|against)\s+(?:the\s+)?([A-Z][A-Z0-9_]{2,39})\b", t):
            e["system_code"] = m.group(1)
        elif named:
            e["system_code"] = "BRT_INVENTORY" if named == "brt_inventory" else _KIND_OF_TEMPLATE[named]
    if code == "INT-174":
        if "force" not in e and re.search(r"\b(?:everything|all\s+of\s+it|again|full|re-?send)\b", t, re.I):
            e["force"] = True
        if "products" not in e and (m := re.search(r"\b(?:re-?)?sync\w*\s+(?!the\s+(?:product\s+)?catalog|catalog|all\b|everything)(?:the\s+product\s+)?"
                                                   r"['\"]?(.+?)['\"]?\s+(?:with|to|into)\b", t, re.I)):
            e["products"] = m.group(1).strip(" '\"")
        return
    if "xref_action" not in e:
        e["xref_action"] = "unlink" if re.search(r"\bun-?link\b|\bremove\s+the\s+cross", t, re.I) else (
            "link" if re.search(r"\bcross[\s-]?referenc\w*\b[^.]{0,80}\b(?:to|as)\b|\blink\b", t, re.I) else "reconcile")
    if e["xref_action"] in ("link", "unlink") and "entity_name" not in e:
        if m := re.search(r"\b(?:cross[\s-]?referenc\w*|un-?link|link)\s+(?:the\s+)?(?:product\s+|service\s+|resource\s+)?['\"]?(.+?)['\"]?"
                          r"\s+(?:to|as|from|with)\b", t, re.I):
            e["entity_name"] = m.group(1).strip(" '\"")
    if e["xref_action"] == "link" and "external_id" not in e:
        if m := re.search(r"\b(?:to|as)\s+['\"]?([A-Za-z0-9][\w./:-]{1,80})['\"]?\s+(?:in|on|at)\b", t):
            e["external_id"] = m.group(1)


NEXT: dict[str, list[tuple[str, str]]] = {
    "INT-166": [("INT-167", "Enrich it with AI"), ("INT-169", "Map it to its services"), ("INT-170", "Submit it for review")],
    "INT-167": [("INT-172", "Check its readiness"), ("INT-170", "Submit it for review")],
    "INT-168": [("INT-169", "Map a product to it"), ("INT-168", "Define another")],
    "INT-169": [("INT-172", "Check its readiness"), ("INT-169", "Map another service")],
    "INT-170": [("INT-171", "Publish the catalog"), ("INT-172", "Check its readiness")],
    "INT-171": [("INT-172", "See what is still blocked"), ("INT-174", "Sync the connected systems")],
    "INT-172": [("INT-167", "Let AI fill the gaps"), ("INT-171", "Publish the catalog")],
    "INT-173": [("INT-175", "Reconcile it - link what it already holds"), ("INT-174", "Sync the catalog with it")],
    "INT-174": [("INT-175", "Reconcile with what it holds"), ("INT-172", "See what is held back")],
    "INT-175": [("INT-174", "Sync what is missing or changed")],
}

TRAINING: list[tuple[str, list[tuple[str, dict[str, Any]]]]] = [
    ("INT-166", [("Create product master record {product} at {price} for B2C", {"catalog_item": "{product}", "list_price": "{price}", "segment": "B2C"}),
                 ("Set the GL account of {product} to 4100-Broadband Revenue", {"catalog_item": "{product}", "gl_code": "4100-Broadband Revenue"})]),
    ("INT-167", [("Enrich {product} with AI", {"catalog_item": "{product}"}),
                 ("Use AI to write the descriptions for {product}", {"catalog_item": "{product}", "aspects": "descriptions"})]),
    ("INT-168", [("Define a CFS called Internet Access", {"layer": "cfs", "spec_name": "Internet Access"}),
                 ("Load the SID starter library", {"starter_library": True})]),
    ("INT-169", [("Map {product} to Internet Access", {"catalog_item": "{product}", "service_spec": "Internet Access"})]),
    ("INT-170", [("Submit {product} for review", {"catalog_item": "{product}", "lifecycle_action": "submit"}),
                 ("Approve {product} for launch", {"catalog_item": "{product}", "lifecycle_action": "approve"})]),
    ("INT-171", [("Publish the catalog", {}), ("Publish {product} to billing and provisioning", {"products": "{product}", "targets": "billing, provisioning"})]),
    ("INT-172", [("Is {product} ready to publish?", {"catalog_item": "{product}"}), ("Check catalog readiness", {})]),
    ("INT-173", [("Connect the billing system for catalog sync", {"template": "billing"}),
                 ("Connect BRT 360 Inventory to the catalog", {"template": "brt_inventory"})]),
    ("INT-174", [("Sync the catalog with billing", {"system_code": "billing"}),
                 ("Sync {product} with the service catalog", {"products": "{product}", "system_code": "provisioning"})]),
    ("INT-175", [("Reconcile the catalog with the inventory", {"system_code": "inventory", "xref_action": "reconcile"}),
                 ("Cross-reference {product} to CO-1001 in billing", {"entity_name": "{product}", "external_id": "CO-1001", "system_code": "billing",
                                                                      "xref_action": "link"})]),
]
FLOW_FIELDS: dict[str, list[str]] = {code: list(spec[5]) for code, spec in SPECS.items()}
RESULTS: dict[str, dict[str, list[str]]] = {
    "INT-166": {"catalog_item": [], "code": [], "created": ["true", "false"], "changed": [], "lifecycle": []},
    "INT-167": {"catalog_item": [], "changed": [], "services_mapped": [], "source": ["ai", "rules"]},
    "INT-168": {"spec_name": [], "layer": ["cfs", "rfs", "resource"], "created": ["true", "false"]},
    "INT-169": {"catalog_item": [], "service_spec": [], "linked": ["true", "false"]},
    "INT-170": {"catalog_item": [], "from": [], "lifecycle": ["concept", "design", "review", "approved", "launched", "retired"]},
    "INT-171": {"publication_id": [], "number": [], "version": [], "status": ["published", "partial", "failed"]},
    "INT-172": {"catalog_item": [], "quality": [], "ready": []},
    "INT-173": {"system_code": [], "kind": ["billing", "provisioning", "orchestration", "inventory"], "created": ["true", "false"], "changed": []},
    "INT-174": {"number": [], "status": ["completed", "partial", "failed", "nothing"], "created": [], "updated": [], "failed": []},
    "INT-175": {"system_code": [], "xref_action": ["reconcile", "link", "unlink"], "status": [], "linked_now": []},
}
