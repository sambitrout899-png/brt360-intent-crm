"""The Product Master page (crm_core/product_master.py) - on the Catalog page.

Reads come straight from the service; every change runs as its intent (INT-166..172), so the intent
switches, roles, flows and the audit trail apply exactly as from the command bar:

  GET    /api/product-master                          overview: KPIs, lifecycle, every product, latest releases
  GET    /api/product-master/items/{name}             one product: checks, decomposition, payloads, history
  POST   /api/product-master/items                    create            INT-166
  PATCH  /api/product-master/items/{name}             change            INT-166
  POST   /api/product-master/items/{name}/enrich      AI proposals      (nothing saved)
  POST   /api/product-master/items/{name}/enrich/apply                 INT-167
  POST   /api/product-master/items/{name}/lifecycle                    INT-170
  POST   /api/product-master/items/{name}/services                     INT-169
  GET    /api/product-master/services                 the service catalog
  POST   /api/product-master/services                                   INT-168
  POST   /api/product-master/services/starter                           INT-168 (starter library)
  POST   /api/product-master/services/{name}/links                      INT-169
  POST   /api/product-master/publish/preview          what each layer would get
  POST   /api/product-master/publish                                    INT-171
  GET    /api/product-master/publications[/{ref}]

Catalog sync (crm_core/catalog_sync.py) - billing, provisioning, orchestration and inventory systems:
  GET    /api/product-master/sync                     systems, templates, KPIs, latest runs
  POST   /api/product-master/sync/systems              connect          INT-173
  PATCH  /api/product-master/sync/systems/{code}       change           INT-173
  POST   /api/product-master/sync/systems/{code}/preview   what a sync would send (an unsaved mapping too; nothing saved)
  POST   /api/product-master/sync/systems/{code}/run       sync             INT-174
  POST   /api/product-master/sync/systems/{code}/reconcile                  INT-175
  GET    /api/product-master/sync/xrefs                cross-references (system, kind, status, q)
  POST   /api/product-master/sync/xrefs                link / unlink    INT-175
  GET    /api/product-master/sync/runs[/{ref}]
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.access import Access, require_page
from app.auth import get_current_user
from app.crm_core import product_master as master
from app.db import get_db
from app.models.auth import User

router = APIRouter(prefix="/api/product-master", tags=["product-master"], dependencies=[Depends(require_page("catalog"))])


class ItemIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    values: dict[str, Any] = Field(default_factory=dict)


class EnrichIn(BaseModel):
    aspects: list[str] = Field(default_factory=list)


class ApplyIn(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    services: list[dict[str, Any]] = Field(default_factory=list)
    reasons: dict[str, str] = Field(default_factory=dict)
    source: str = "ai"
    model: str = ""


class LifecycleIn(BaseModel):
    action: str
    note: str = Field(default="", max_length=500)
    replacement: str | None = None


class MapIn(BaseModel):
    service: str
    min_qty: int = 1
    max_qty: int = 1
    role: str = ""
    condition: str = ""
    unmap: bool = False


class SpecIn(BaseModel):
    layer: str
    name: str = Field(max_length=200)
    code: str | None = None
    description: str | None = None
    technology: str | None = None
    system: str | None = None
    characteristics: Any = None
    realised_by: str | None = None
    lifecycle: str | None = None


class PublishIn(BaseModel):
    products: list[str] = Field(default_factory=list)
    targets: list[str] = Field(default_factory=list)
    notes: str = Field(default="", max_length=2000)


def _bad(exc: Exception) -> HTTPException:
    return HTTPException(400, str(exc))


def _intent(db: Session, user: User, access: Access, code: str, entities: dict[str, Any], text: str) -> dict[str, Any]:
    """A change from the Product Master page, run as the intent it is - refused (400) with the intent's own reason."""
    from app.capabilities import service

    try:
        return service("intents.run")(db, user, access, code, entities, text)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


def _read(db: Session, fn):
    """A read - the Product Master may register products of the sales catalog on first sight (kept)."""
    try:
        out = fn()
    except master.ProductMasterError as exc:
        db.rollback()
        raise HTTPException(404 if "No product" in str(exc) or "No catalog publication" in str(exc) else 400, str(exc))
    db.commit()
    return out


@router.get("")
def overview(db: Session = Depends(get_db), access: Access = Depends(require_page("catalog"))) -> dict[str, Any]:
    return _read(db, lambda: master.overview(db, access.tenant_id))


@router.get("/items/{name}")
def item(name: str, db: Session = Depends(get_db), access: Access = Depends(require_page("catalog"))) -> dict[str, Any]:
    return _read(db, lambda: master.item_out(db, access.tenant_id, master.item_of(db, access.tenant_id, name), detail=True))


@router.post("/items", status_code=201)
def create_item(payload: ItemIn, db: Session = Depends(get_db), access: Access = Depends(require_page("catalog")),
                user: User = Depends(get_current_user)) -> dict[str, Any]:
    if not (payload.name or "").strip():
        raise HTTPException(400, "A product needs a name")
    return _intent(db, user, access, "INT-166", {"catalog_item": payload.name.strip(), **payload.values}, f"Create product master record {payload.name}")


@router.patch("/items/{name}")
def update_item(name: str, payload: ItemIn, db: Session = Depends(get_db), access: Access = Depends(require_page("catalog")),
                user: User = Depends(get_current_user)) -> dict[str, Any]:
    return _intent(db, user, access, "INT-166", {"catalog_item": name, **payload.values}, f"Update the product master record of {name}")


@router.post("/items/{name}/enrich")
def enrich(name: str, payload: EnrichIn, db: Session = Depends(get_db), access: Access = Depends(require_page("catalog"))) -> dict[str, Any]:
    """The AI model's proposals - nothing is saved."""
    try:
        out = master.propose(db, access.tenant_id, master.item_of(db, access.tenant_id, name), payload.aspects or None)
    except master.ProductMasterError as exc:
        db.rollback()
        raise _bad(exc)
    db.commit()  # a product of the sales catalog seen for the first time keeps its master record
    return out


@router.post("/items/{name}/enrich/apply")
def enrich_apply(name: str, payload: ApplyIn, db: Session = Depends(get_db), access: Access = Depends(require_page("catalog")),
                 user: User = Depends(get_current_user)) -> dict[str, Any]:
    if not payload.values and not payload.services:
        raise HTTPException(400, "Choose at least one proposal to apply")
    return _intent(db, user, access, "INT-167", {"catalog_item": name, "accepted_values": payload.values, "accepted_services": payload.services,
                                                 "reasons": payload.reasons, "source": payload.source, "model": payload.model},
                   f"Enrich {name} with AI")


@router.post("/items/{name}/lifecycle")
def lifecycle(name: str, payload: LifecycleIn, db: Session = Depends(get_db), access: Access = Depends(require_page("catalog")),
              user: User = Depends(get_current_user)) -> dict[str, Any]:
    entities = {"catalog_item": name, "lifecycle_action": payload.action, "note": payload.note}
    if payload.replacement:
        entities["replacement_offering_name"] = payload.replacement
    return _intent(db, user, access, "INT-170", entities, f"{payload.action.capitalize()} {name}")


@router.post("/items/{name}/services")
def map_service(name: str, payload: MapIn, db: Session = Depends(get_db), access: Access = Depends(require_page("catalog")),
                user: User = Depends(get_current_user)) -> dict[str, Any]:
    return _intent(db, user, access, "INT-169", {"catalog_item": name, "service_spec": payload.service, "min_qty": payload.min_qty,
                                                 "max_qty": payload.max_qty, "role": payload.role, "condition": payload.condition,
                                                 "unmap": payload.unmap}, f"Map {name} to {payload.service}")


@router.get("/services")
def services(db: Session = Depends(get_db), access: Access = Depends(require_page("catalog"))) -> dict[str, Any]:
    return _read(db, lambda: master.service_catalog(db, access.tenant_id))


@router.post("/services", status_code=201)
def define_spec(payload: SpecIn, db: Session = Depends(get_db), access: Access = Depends(require_page("catalog")),
                user: User = Depends(get_current_user)) -> dict[str, Any]:
    entities = {"layer": payload.layer, "spec_name": payload.name, "spec_code": payload.code, "description": payload.description,
                "technology": payload.technology, "system": payload.system, "characteristics": payload.characteristics,
                "realised_by": payload.realised_by, "spec_lifecycle": payload.lifecycle}
    return _intent(db, user, access, "INT-168", {k: v for k, v in entities.items() if v not in (None, "")}, f"Define {payload.layer} {payload.name}")


@router.post("/services/starter")
def starter(db: Session = Depends(get_db), access: Access = Depends(require_page("catalog")), user: User = Depends(get_current_user)) -> dict[str, Any]:
    return _intent(db, user, access, "INT-168", {"starter_library": True}, "Load the SID starter library")


@router.post("/services/{name}/links")
def map_below(name: str, payload: MapIn, db: Session = Depends(get_db), access: Access = Depends(require_page("catalog")),
              user: User = Depends(get_current_user)) -> dict[str, Any]:
    return _intent(db, user, access, "INT-169", {"parent_spec": name, "service_spec": payload.service, "min_qty": payload.min_qty,
                                                 "max_qty": payload.max_qty, "role": payload.role, "condition": payload.condition,
                                                 "unmap": payload.unmap}, f"Map {name} to {payload.service}")


@router.post("/publish/preview")
def publish_preview(payload: PublishIn, db: Session = Depends(get_db), access: Access = Depends(require_page("catalog"))) -> dict[str, Any]:
    try:
        out = master.preview(db, access.tenant_id, payload.products or None, payload.targets or None)
    except master.ProductMasterError as exc:
        db.rollback()
        raise _bad(exc)
    db.rollback()
    return out


@router.post("/publish")
def publish(payload: PublishIn, db: Session = Depends(get_db), access: Access = Depends(require_page("catalog")),
            user: User = Depends(get_current_user)) -> dict[str, Any]:
    entities: dict[str, Any] = {"notes": payload.notes}
    if payload.products:
        entities["products"] = ", ".join(payload.products)
    if payload.targets:
        entities["targets"] = ", ".join(payload.targets)
    return _intent(db, user, access, "INT-171", entities, "Publish the catalog")


class SystemIn(BaseModel):
    template: str | None = None
    code: str | None = Field(default=None, max_length=40)
    name: str | None = Field(default=None, max_length=200)
    kind: str | None = None
    delivery: str | None = None
    entities: list[str] | None = None
    trigger: str | None = None
    filters: dict[str, Any] | None = None
    mapping: dict[str, Any] | None = None
    keep_unmapped: bool | None = None
    hub: dict[str, str] | None = None
    is_active: bool | None = None
    description: str | None = None


class PreviewSyncIn(BaseModel):
    mapping: dict[str, Any] | None = None
    keep_unmapped: bool | None = None


class RunIn(BaseModel):
    products: list[str] = Field(default_factory=list)
    force: bool = False


class ReconcileIn(BaseModel):
    auto_link: bool = True


class XrefIn(BaseModel):
    system: str
    action: str = "link"
    kind: str = ""
    name: str
    external_id: str = ""
    external_code: str = ""


def _system_entities(payload: SystemIn) -> dict[str, Any]:
    e: dict[str, Any] = {"template": payload.template, "system_code": payload.code, "system_name": payload.name, "system_kind": payload.kind,
                         "delivery": payload.delivery, "sync_trigger": payload.trigger, "keep_unmapped": payload.keep_unmapped,
                         "system_active": payload.is_active, "description": payload.description}
    if payload.entities is not None:
        e["sync_entities"] = ", ".join(payload.entities)
    if payload.filters is not None:
        e["filters"] = payload.filters
    if payload.mapping is not None:
        e["mapping"] = payload.mapping
    for k, v in (payload.hub or {}).items():
        if k in ("push_operation", "pull_operation", "reply_id_path", "pull_items_path", "pull_id_path", "pull_code_path"):
            e[k] = v
    return {k: v for k, v in e.items() if v is not None}


@router.get("/sync")
def sync_overview(db: Session = Depends(get_db), access: Access = Depends(require_page("catalog"))) -> dict[str, Any]:
    from app.crm_core import catalog_sync

    return _read(db, lambda: catalog_sync.overview(db, access.tenant_id))


@router.post("/sync/systems", status_code=201)
def connect_system(payload: SystemIn, db: Session = Depends(get_db), access: Access = Depends(require_page("catalog")),
                   user: User = Depends(get_current_user)) -> dict[str, Any]:
    if not (payload.template or payload.code or payload.name):
        raise HTTPException(400, "Start from a template, or give the system a code or name")
    entities = _system_entities(payload)
    return _intent(db, user, access, "INT-173", entities, f"Connect {payload.name or payload.code or payload.template} for catalog sync")


@router.patch("/sync/systems/{code}")
def change_system(code: str, payload: SystemIn, db: Session = Depends(get_db), access: Access = Depends(require_page("catalog")),
                  user: User = Depends(get_current_user)) -> dict[str, Any]:
    from app.crm_core import catalog_sync

    try:
        system = catalog_sync.system_of(db, access.tenant_id, code)
    except catalog_sync.SyncError as exc:
        raise HTTPException(404, str(exc))
    entities = {**_system_entities(payload), "system_code": system.code}
    entities.pop("template", None)
    return _intent(db, user, access, "INT-173", entities, f"Change catalog sync system {system.code}")


@router.post("/sync/systems/{code}/preview")
def preview_system(code: str, payload: PreviewSyncIn, db: Session = Depends(get_db), access: Access = Depends(require_page("catalog"))) -> dict[str, Any]:
    from app.crm_core import catalog_sync

    try:
        system = catalog_sync.system_of(db, access.tenant_id, code)
        out = catalog_sync.preview(db, access.tenant_id, system, mapping=payload.mapping, keep_unmapped=payload.keep_unmapped)
    except master.ProductMasterError as exc:
        db.rollback()
        raise _bad(exc)
    db.rollback()  # nothing of a preview is kept
    return out


@router.post("/sync/systems/{code}/run")
def run_system(code: str, payload: RunIn, db: Session = Depends(get_db), access: Access = Depends(require_page("catalog")),
               user: User = Depends(get_current_user)) -> dict[str, Any]:
    entities: dict[str, Any] = {"system_code": code, "force": payload.force}
    if payload.products:
        entities["products"] = ", ".join(payload.products)
    return _intent(db, user, access, "INT-174", entities, f"Sync the catalog with {code}")


@router.post("/sync/systems/{code}/reconcile")
def reconcile_system(code: str, payload: ReconcileIn, db: Session = Depends(get_db), access: Access = Depends(require_page("catalog")),
                     user: User = Depends(get_current_user)) -> dict[str, Any]:
    return _intent(db, user, access, "INT-175", {"system_code": code, "xref_action": "reconcile", "auto_link": payload.auto_link},
                   f"Reconcile the catalog with {code}")


@router.get("/sync/xrefs")
def list_xrefs(system: str | None = None, kind: str | None = None, status: str | None = None, q: str = "", db: Session = Depends(get_db),
               access: Access = Depends(require_page("catalog"))) -> list[dict[str, Any]]:
    from app.crm_core import catalog_sync

    return _read(db, lambda: catalog_sync.xrefs(db, access.tenant_id, system=system, kind=kind, status=status, q=q))


@router.post("/sync/xrefs")
def save_xref(payload: XrefIn, db: Session = Depends(get_db), access: Access = Depends(require_page("catalog")),
              user: User = Depends(get_current_user)) -> dict[str, Any]:
    if payload.action not in ("link", "unlink"):
        raise HTTPException(400, "Link or unlink")
    return _intent(db, user, access, "INT-175", {"system_code": payload.system, "xref_action": payload.action, "entity_kind": payload.kind,
                                                 "entity_name": payload.name, "external_id": payload.external_id, "external_code": payload.external_code},
                   f"{payload.action.capitalize()} {payload.name} in {payload.system}")


@router.get("/sync/runs")
def list_runs(system: str | None = None, db: Session = Depends(get_db), access: Access = Depends(require_page("catalog"))) -> list[dict[str, Any]]:
    from app.crm_core import catalog_sync

    return _read(db, lambda: catalog_sync.runs(db, access.tenant_id, system))


@router.get("/sync/runs/{ref}")
def run_detail(ref: str, db: Session = Depends(get_db), access: Access = Depends(require_page("catalog"))) -> dict[str, Any]:
    from app.crm_core import catalog_sync

    return _read(db, lambda: catalog_sync.run_detail(db, access.tenant_id, ref))


@router.get("/publications")
def publications(db: Session = Depends(get_db), access: Access = Depends(require_page("catalog"))) -> list[dict[str, Any]]:
    return master.publications(db, access.tenant_id)


@router.get("/publications/{ref}")
def publication(ref: str, db: Session = Depends(get_db), access: Access = Depends(require_page("catalog"))) -> dict[str, Any]:
    return _read(db, lambda: master.publication(db, access.tenant_id, ref))
