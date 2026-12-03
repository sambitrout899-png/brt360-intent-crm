"""The Product Master - one governed record of every product, laid out on the TM Forum SID
(crm_core/product_master.py does the work, intents INT-166..172).

SID domains it holds:
  Product      CatalogItem - a Product Offering, a Bundled Product Offering or an atomic Product
               Specification: its master data (code, classification, descriptions, channels), its
               billing data (charge code, GL code, tax category, revenue type, frequency) and its
               provisioning data (fulfilment pattern, service type) - keyed by name like the rest of
               the catalog, so the sales catalog (ProductOffering), the Product Modeller and pricing
               stay the commercial side of the same product.
  Service      ServiceSpec layer "cfs" - a Customer Facing Service Specification (what the customer
               gets: Internet Access, Voice, Mobile Data) - and layer "rfs" - a Resource Facing
               Service Specification (how the network delivers it: GPON Access, IMS Voice, EPC Bearer).
  Resource     ServiceSpec layer "resource" - a Resource Specification (ONT, OLT port, SIM, IP address).
  Decomposition SidLink - product -> CFS -> RFS -> resource, with cardinality, a role and an
               optional condition ("Access Medium = Fiber").

Publication: CatalogPublication is one numbered, immutable release of products to the downstream
layers - CRM (the sales catalog, TMF620), Billing (charge offers, PDC-style) and Provisioning (the
service catalog, TMF633) - each gated by its readiness checks. CatalogSync remembers, per product and
layer, what was last published (a checksum), so a product changed since is shown out of sync.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.timeutils import utcnow

SID_TYPES = ("product_offering", "bundled_offering", "product_specification")
LIFECYCLE = ("concept", "design", "review", "approved", "launched", "retired")
LAYERS = ("cfs", "rfs", "resource")
TARGETS = ("crm", "billing", "provisioning")


class CatalogItem(Base):
    __tablename__ = "pm_items"
    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_pm_items_tenant_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    name: Mapped[str] = mapped_column(String(200))
    code: Mapped[str] = mapped_column(String(60), default="")  # the product code / SKU every layer keys on
    sid_type: Mapped[str] = mapped_column(String(30), default="product_offering")
    product_line: Mapped[str] = mapped_column(String(100), default="")
    family: Mapped[str] = mapped_column(String(100), default="")
    category: Mapped[str] = mapped_column(String(200), default="")  # a path - "Consumer / Broadband / Fibre"
    lifecycle: Mapped[str] = mapped_column(String(12), default="concept")
    short_description: Mapped[str] = mapped_column(String(300), default="")
    long_description: Mapped[str] = mapped_column(Text, default="")
    marketing_copy: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[str] = mapped_column(String(500), default="")  # comma-separated
    channels: Mapped[str] = mapped_column(String(300), default="")  # comma-separated sales channels
    brand: Mapped[str] = mapped_column(String(100), default="")
    owner_name: Mapped[str] = mapped_column(String(200), default="")  # the product manager
    # {"charge_code", "gl_code", "tax_category", "revenue_type", "billing_frequency", "proration", "charge_type", "currency"}
    billing_json: Mapped[str] = mapped_column(Text, default="{}")
    # {"fulfilment_pattern", "service_type", "activation_system", "lead_time_days"}
    provisioning_json: Mapped[str] = mapped_column(Text, default="{}")
    launch_date: Mapped[dt.date | None] = mapped_column(nullable=True)
    end_of_sale: Mapped[dt.date | None] = mapped_column(nullable=True)
    # where each value came from: {"field": {"by": "ai" | "rules" | "user", "at": iso, "reason": str, "model": str}}
    provenance_json: Mapped[str] = mapped_column(Text, default="{}")
    # [{"at", "from", "to", "action", "by", "note"}]
    lifecycle_history_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class ServiceSpec(Base):
    __tablename__ = "pm_service_specs"
    __table_args__ = (UniqueConstraint("tenant_id", "layer", "name", name="uq_pm_service_specs_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    layer: Mapped[str] = mapped_column(String(10))  # cfs | rfs | resource
    name: Mapped[str] = mapped_column(String(200))
    code: Mapped[str] = mapped_column(String(60), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    technology: Mapped[str] = mapped_column(String(100), default="")  # Fibre (GPON), 5G SA, LTE, IMS, MPLS ...
    system: Mapped[str] = mapped_column(String(100), default="")  # the OSS / network element that realises it
    # [{"name", "value_type", "values": [...], "required": bool}]
    characteristics_json: Mapped[str] = mapped_column(Text, default="[]")
    lifecycle: Mapped[str] = mapped_column(String(12), default="active")  # draft | active | retired
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class SidLink(Base):
    """One step of a product's decomposition: a product (source_kind "item") realised by a CFS, or a
    CFS / RFS (source_kind "spec") realised by an RFS / resource."""

    __tablename__ = "pm_links"
    __table_args__ = (Index("ix_pm_links_source", "tenant_id", "source_kind", "source_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    source_kind: Mapped[str] = mapped_column(String(10))  # item | spec
    source_id: Mapped[int] = mapped_column(Integer)
    target_spec_id: Mapped[int] = mapped_column(ForeignKey("pm_service_specs.id"))
    min_qty: Mapped[int] = mapped_column(Integer, default=1)
    max_qty: Mapped[int] = mapped_column(Integer, default=1)
    role: Mapped[str] = mapped_column(String(100), default="")
    condition: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)


class CatalogPublication(Base):
    __tablename__ = "pm_publications"
    __table_args__ = (Index("ix_pm_publications_tenant", "tenant_id", "version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    version: Mapped[int] = mapped_column(Integer)  # the tenant's catalog release number
    number: Mapped[str] = mapped_column(String(20))  # PUB-0007
    status: Mapped[str] = mapped_column(String(12), default="published")  # published | partial | failed
    items_json: Mapped[str] = mapped_column(Text, default="[]")  # the product names asked for
    targets_json: Mapped[str] = mapped_column(Text, default="[]")
    # {target: {"status": "published" | "blocked" | "failed" | "skipped", "published": [...], "blocked": {name: [reasons]},
    #           "reference": str, "message": str}}
    results_json: Mapped[str] = mapped_column(Text, default="{}")
    payload_json: Mapped[str] = mapped_column(Text, default="{}")  # {target: the document sent}
    notes: Mapped[str] = mapped_column(Text, default="")
    published_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)


class CatalogSync(Base):
    __tablename__ = "pm_sync"
    __table_args__ = (UniqueConstraint("item_id", "target", name="uq_pm_sync_item_target"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    item_id: Mapped[int] = mapped_column(ForeignKey("pm_items.id"))
    target: Mapped[str] = mapped_column(String(15))
    publication_id: Mapped[int] = mapped_column(ForeignKey("pm_publications.id"))
    version: Mapped[int] = mapped_column(Integer)
    checksum: Mapped[str] = mapped_column(String(64))
    published_at: Mapped[dt.datetime] = mapped_column(default=utcnow)


# ---------------------------------------------------------------- catalog synchronisation (crm_core/catalog_sync.py)

SYSTEM_KINDS = ("billing", "provisioning", "orchestration", "inventory")
DELIVERIES = ("simulated", "hub", "builtin_inventory")
ENTITY_KINDS = ("product", "service", "resource")
TRIGGERS = ("manual", "on_publish")
XREF_STATUSES = ("linked", "sent", "manual", "failed", "retired")


class CatalogSystem(Base):
    """A downstream system the catalog is kept in step with - a billing system, a provisioning / service catalog,
    a service orchestrator or a resource inventory - with what it receives (entities, filters), how each document
    is mapped to its fields (mapping rules and value maps) and how it is reached (simulated, an Integration Hub
    operation, or BRT 360's own Inventory)."""

    __tablename__ = "pm_systems"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_pm_systems_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    code: Mapped[str] = mapped_column(String(40))  # e.g. BRM, NETCRACKER_SC, OSS_INV
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(15))  # SYSTEM_KINDS
    delivery: Mapped[str] = mapped_column(String(20), default="simulated")  # DELIVERIES
    entities: Mapped[str] = mapped_column(String(60), default="product")  # comma-separated ENTITY_KINDS
    trigger: Mapped[str] = mapped_column(String(15), default="manual")  # TRIGGERS
    # {"product_lines": [...], "sid_types": [...], "technologies": [...], "only_used": bool}
    filters_json: Mapped[str] = mapped_column(Text, default="{}")
    # {"product" | "service" | "resource": [{"target", "source", "transform", "map": {}, "default", "value", "required"}]}
    mapping_json: Mapped[str] = mapped_column(Text, default="{}")
    keep_unmapped: Mapped[bool] = mapped_column(default=True)  # fields the mapping doesn't name go as they are
    # Integration Hub delivery: {"push_operation", "pull_operation", "reply_id_path", "pull_items_path", "pull_id_path", "pull_code_path"}
    hub_json: Mapped[str] = mapped_column(Text, default="{}")
    is_active: Mapped[bool] = mapped_column(default=True)
    description: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class CatalogXref(Base):
    """A cross-reference: this product / service / resource is that record in that system - its id there,
    what was last sent (checksum) and how the link stands."""

    __tablename__ = "pm_xrefs"
    __table_args__ = (UniqueConstraint("system_id", "entity_kind", "entity_id", name="uq_pm_xrefs_entity"),
                      Index("ix_pm_xrefs_external", "system_id", "external_id"))

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    system_id: Mapped[int] = mapped_column(ForeignKey("pm_systems.id"))
    entity_kind: Mapped[str] = mapped_column(String(10))  # product | service | resource
    entity_id: Mapped[int] = mapped_column(Integer)  # pm_items.id (product) or pm_service_specs.id
    local_code: Mapped[str] = mapped_column(String(60), default="")  # our code when it was linked
    external_id: Mapped[str] = mapped_column(String(200), default="")
    external_code: Mapped[str] = mapped_column(String(200), default="")
    external_version: Mapped[str] = mapped_column(String(60), default="")
    status: Mapped[str] = mapped_column(String(10), default="linked")  # XREF_STATUSES
    checksum: Mapped[str] = mapped_column(String(64), default="")  # of the mapped document last sent
    last_action: Mapped[str] = mapped_column(String(10), default="")  # create | update | retire | link
    last_error: Mapped[str] = mapped_column(Text, default="")
    linked_by: Mapped[str] = mapped_column(String(20), default="sync")  # sync | manual | reconcile
    synced_at: Mapped[dt.datetime | None] = mapped_column(nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class CatalogSyncRun(Base):
    """One synchronisation run - a push of what is new / changed / retired, or a reconciliation against what the
    system holds - with a row per record."""

    __tablename__ = "pm_sync_runs"
    __table_args__ = (Index("ix_pm_sync_runs_system", "tenant_id", "system_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"))
    system_id: Mapped[int] = mapped_column(ForeignKey("pm_systems.id"))
    number: Mapped[str] = mapped_column(String(20))  # SYN-0001
    kind: Mapped[str] = mapped_column(String(10), default="push")  # push | reconcile
    trigger: Mapped[str] = mapped_column(String(15), default="manual")  # manual | on_publish
    status: Mapped[str] = mapped_column(String(12), default="completed")  # completed | partial | failed | nothing
    publication_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    counts_json: Mapped[str] = mapped_column(Text, default="{}")
    results_json: Mapped[str] = mapped_column(Text, default="[]")
    message: Mapped[str] = mapped_column(Text, default="")
    started_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[dt.datetime] = mapped_column(default=utcnow)
