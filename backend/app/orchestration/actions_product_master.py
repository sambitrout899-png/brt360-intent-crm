"""Product Master intents INT-166..172 (intent_engine/catalog_intents.py) - the steps run inside the intent
pipeline's saga, so flows, the audit trail and permissions apply to the catalog as to every other change.
The work itself is crm_core/product_master.py."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.crm_core import product_master as master
from app.data_intelligence import event_bus
from app.models.auth import User
from app.orchestration.orchestrator import SagaStep


def _who(db: Session, entities: dict[str, Any]) -> str:
    user = db.get(User, entities.get("_actor_user_id")) if entities.get("_actor_user_id") else None
    return (user.name or user.email) if user is not None else ""


def _int(value: Any, default: int) -> int:
    if value in (None, ""):
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError) as exc:
        raise master.ProductMasterError(f"'{value}' is not a number") from exc


def _yes(value: Any) -> bool:
    return value is True or str(value or "").strip().lower() in ("true", "1", "yes", "on")


def build_int166_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-166 - Create or update a product master record."""

    def save() -> dict[str, Any]:
        values = {k: v for k, v in entities.items() if not k.startswith("_") and k != "catalog_item"}
        item, changed, created = master.upsert_item(db, tenant_id, entities.get("catalog_item"), values, by="user", who=_who(db, entities))
        if not changed and not created:
            raise master.ProductMasterError(f"Nothing to change on {item.name} - say what to set")
        event_bus.publish(db, execution_id, "product_master.created" if created else "product_master.updated", {"item_id": item.id, "name": item.name})
        return {"catalog_item": item.name, "code": item.code, "created": created, "changed": changed, "lifecycle": item.lifecycle,
                "quality": master.item_out(db, tenant_id, item)["quality"]}

    return [SagaStep("save_master_record", save)]


def build_int167_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-167 - Enrich a product with AI: the accepted values (from the Product Master page), else only what is empty."""

    def enrich() -> dict[str, Any]:
        item = master.item_of(db, tenant_id, entities.get("catalog_item"))
        if item.lifecycle == "retired":
            raise master.ProductMasterError(f"{item.name} is retired - its record is kept as it was")
        who = _who(db, entities)
        accepted = entities.get("accepted_values")
        services = entities.get("accepted_services")
        if isinstance(accepted, dict) or isinstance(services, list):
            done = master.apply(db, tenant_id, item, accepted if isinstance(accepted, dict) else {}, services if isinstance(services, list) else [],
                                source=str(entities.get("source") or "ai"), model=str(entities.get("model") or ""), who=who,
                                reasons=entities.get("reasons") if isinstance(entities.get("reasons"), dict) else None)
        else:
            done = master.fill_gaps(db, tenant_id, item, entities.get("aspects"), who=who)
        event_bus.publish(db, execution_id, "product_master.enriched", {"item_id": item.id, "source": done.get("source")})
        return {**done, "quality": master.item_out(db, tenant_id, item)["quality"]}

    return [SagaStep("enrich_product", enrich)]


def build_int168_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-168 - Define a service or resource specification (or load the SID starter library)."""

    def define() -> dict[str, Any]:
        if _yes(entities.get("starter_library")):
            made = master.starter_library(db, tenant_id)
            return {"starter_library": made, "created": any(made.values()), "layer": None, "spec_name": None}
        spec, created = master.upsert_spec(db, tenant_id, entities.get("layer"), entities.get("spec_name"), code=entities.get("spec_code"),
                                           description=entities.get("description"), technology=entities.get("technology"),
                                           system=entities.get("system"), characteristics=entities.get("characteristics"),
                                           lifecycle=entities.get("spec_lifecycle"))
        linked = None
        if entities.get("realised_by"):
            above = {"rfs": "cfs", "resource": "rfs"}.get(spec.layer)
            parent = master.spec_of(db, tenant_id, entities["realised_by"], above) if above else None
            if parent is None:
                raise master.ProductMasterError(f"No {master.LAYER_LABELS.get(above or '', 'service').lower()} '{entities['realised_by']}' "
                                                f"for {spec.name} to belong to")
            master.link(db, tenant_id, parent, spec)
            linked = parent.name
        return {"spec_name": spec.name, "layer": spec.layer, "code": spec.code, "created": created, "realises": linked, "spec": master.spec_out(spec)}

    return [SagaStep("define_specification", define)]


def build_int169_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-169 - Map a product (or a service) to the layer below it."""

    def mapping() -> dict[str, Any]:
        name = entities.get("service_spec")
        if entities.get("parent_spec"):
            source = master.spec_of(db, tenant_id, entities["parent_spec"])
            if source is None:
                raise master.ProductMasterError(f"No service '{entities['parent_spec']}' in the service catalog")
            below = {"cfs": "rfs", "rfs": "resource"}.get(source.layer)
            if below is None:
                raise master.ProductMasterError(f"{source.name} is a resource - nothing sits below it")
            target = master.spec_of(db, tenant_id, name, below)
        else:
            source = master.item_of(db, tenant_id, entities.get("catalog_item"))
            target = master.spec_of(db, tenant_id, name, "cfs")
            if source.lifecycle == "retired":
                raise master.ProductMasterError(f"{source.name} is retired")
        if target is None:
            raise master.ProductMasterError(f"No {'customer facing service' if not entities.get('parent_spec') else 'service or resource'} '{name}' "
                                            "of the right layer - define it first (INT-168)")
        if _yes(entities.get("unmap")):
            if not master.unlink(db, tenant_id, source, target):
                raise master.ProductMasterError(f"{source.name} isn't mapped to {target.name}")
            linked = False
        else:
            master.link(db, tenant_id, source, target, min_qty=_int(entities.get("min_qty"), 1), max_qty=_int(entities.get("max_qty"), 1),
                        role=entities.get("role") or "", condition=entities.get("condition") or "")
            linked = True
        return {"catalog_item": getattr(source, "name", ""), "source_layer": getattr(source, "layer", "product"), "service_spec": target.name,
                "layer": target.layer, "linked": linked}

    return [SagaStep("map_services", mapping)]


def build_int170_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-170 - Move a product through its catalog lifecycle."""

    def move() -> dict[str, Any]:
        item = master.item_of(db, tenant_id, entities.get("catalog_item"))
        out = master.transition(db, tenant_id, item, entities.get("lifecycle_action"), note=entities.get("note") or "", who=_who(db, entities),
                                replacement=entities.get("replacement_offering_name"))
        event_bus.publish(db, execution_id, "product_master.lifecycle", {"item_id": item.id, "to": out["lifecycle"]})
        return out

    return [SagaStep("move_lifecycle", move)]


def build_int171_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-171 - Publish the product catalog to CRM, Billing and Provisioning."""

    def release() -> dict[str, Any]:
        out = master.publish(db, tenant_id, entities.get("products"), entities.get("targets"), notes=entities.get("notes") or "",
                             who=_who(db, entities))
        event_bus.publish(db, execution_id, "catalog.published", {"publication_id": out["id"], "version": out["version"], "status": out["status"]})
        return out

    return [SagaStep("publish_catalog", release)]


def build_int172_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-172 - What a product (or the catalog) still needs before it can be published."""

    def check() -> dict[str, Any]:
        if entities.get("catalog_item"):
            item = master.item_of(db, tenant_id, entities["catalog_item"])
            view = master.item_out(db, tenant_id, item, detail=True)
            return {"catalog_item": item.name, "quality": view["quality"], "lifecycle": item.lifecycle, "readiness": view["readiness"],
                    "sync": view["sync"], "ready": [t for t, r in view["readiness"].items() if r["ready"]],
                    "checks": view["checks"]}
        rows = master.items(db, tenant_id)
        live = [r for r in rows if r["lifecycle"] != "retired"]
        return {"products": len(live), "quality": round(sum(r["quality"] for r in live) / len(live)) if live else 0,
                "ready": {t: [r["name"] for r in live if r["readiness"][t]["ready"]] for t in master.TARGETS},
                "blocked": {r["name"]: {t: v["blockers"] for t, v in r["readiness"].items() if v["blockers"]} for r in live
                            if any(v["blockers"] for v in r["readiness"].values())}}

    return [SagaStep("check_readiness", check)]


_SYSTEM_FIELDS = {"system_code": "code", "system_name": "name", "template": "template", "system_kind": "kind", "delivery": "delivery",
                  "sync_entities": "entities", "sync_trigger": "trigger", "mapping": "mapping", "keep_unmapped": "keep_unmapped",
                  "push_operation": "push_operation", "pull_operation": "pull_operation", "reply_id_path": "reply_id_path",
                  "pull_items_path": "pull_items_path", "pull_id_path": "pull_id_path", "pull_code_path": "pull_code_path",
                  "system_active": "is_active", "description": "description"}


def build_int173_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-173 - Connect a catalog sync system (or change one): kind, records, filters, mapping, delivery."""
    from app.crm_core import catalog_sync

    def connect() -> dict[str, Any]:
        data = {target: entities[k] for k, target in _SYSTEM_FIELDS.items() if entities.get(k) not in (None, "")}
        if any(entities.get(k) not in (None, "") for k in ("product_lines", "sid_types", "technologies", "only_used")):
            data["filters"] = {k: entities.get(k) for k in ("product_lines", "sid_types", "technologies") if entities.get(k) not in (None, "")}
            if _yes(entities.get("only_used")):
                data["filters"]["only_used"] = True
        if isinstance(entities.get("filters"), dict):
            data["filters"] = entities["filters"]
        system, created, changed = catalog_sync.save_system(db, tenant_id, data)
        if not created and not changed:
            raise catalog_sync.SyncError(f"Nothing to change on {system.name} - say what to set")
        event_bus.publish(db, execution_id, "catalog_sync.system_saved", {"system_id": system.id, "code": system.code, "created": created})
        return {"system_code": system.code, "system_name": system.name, "kind": system.kind, "created": created, "changed": changed,
                "system": catalog_sync.system_out(db, tenant_id, system, with_plan=False)}

    return [SagaStep("connect_catalog_system", connect)]


def build_int174_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-174 - Sync the catalog with a connected system (blank = every system switched on)."""
    from app.crm_core import catalog_sync
    from app.models.product_master import CatalogSystem

    def push() -> dict[str, Any]:
        who = _who(db, entities)
        if entities.get("system_code"):
            systems = [catalog_sync.system_of(db, tenant_id, entities["system_code"])]
        else:
            systems = db.query(CatalogSystem).filter(CatalogSystem.tenant_id == tenant_id, CatalogSystem.is_active.is_(True)).order_by(CatalogSystem.name).all()
            if not systems:
                raise catalog_sync.SyncError("No system is connected to the catalog yet - connect one first (INT-173)")
        runs = [catalog_sync.sync(db, tenant_id, s, names=entities.get("products"), force=_yes(entities.get("force")), who=who) for s in systems]
        total = {k: sum(r["counts"].get(k, 0) for r in runs) for k in ("created", "updated", "retired", "sent", "failed", "blocked", "unchanged")}
        status = ("nothing" if all(r["status"] == "nothing" for r in runs) else "failed" if all(r["status"] in ("failed", "nothing") for r in runs)
                  else "partial" if any(r["status"] in ("partial", "failed") for r in runs) else "completed")
        event_bus.publish(db, execution_id, "catalog_sync.pushed", {"runs": [r["number"] for r in runs], "status": status})
        out = {"status": status, "runs": runs, "message": " · ".join(r["message"] for r in runs), **total}
        if len(runs) == 1:
            out.update(number=runs[0]["number"], system_code=runs[0]["system"], results=runs[0]["results"])
        return out

    return [SagaStep("sync_catalog", push)]


def build_int175_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-175 - Reconcile with what a system holds, or cross-reference one record by hand."""
    from app.crm_core import catalog_sync

    def xref() -> dict[str, Any]:
        system = catalog_sync.system_of(db, tenant_id, entities.get("system_code"))
        action = str(entities.get("xref_action") or "reconcile").strip().lower()
        if action == "link":
            row = catalog_sync.link(db, tenant_id, system, entities.get("entity_kind") or "", entities.get("entity_name"), entities.get("external_id"),
                                    entities.get("external_code") or "")
            return {"system_code": system.code, "xref_action": "link", "status": "linked", "xref": row}
        if action == "unlink":
            row = catalog_sync.unlink(db, tenant_id, system, entities.get("entity_kind") or "", entities.get("entity_name"))
            return {"system_code": system.code, "xref_action": "unlink", "status": "unlinked", "xref": row}
        if action != "reconcile":
            raise catalog_sync.SyncError("Reconcile, link or unlink")
        run = catalog_sync.reconcile(db, tenant_id, system, auto_link=entities.get("auto_link") in (None, "") or _yes(entities.get("auto_link")),
                                     who=_who(db, entities))
        event_bus.publish(db, execution_id, "catalog_sync.reconciled", {"run": run["number"], "system": system.code})
        return {"system_code": system.code, "xref_action": "reconcile", "status": run["status"], "number": run["number"], "message": run["message"],
                "linked_now": run["counts"].get("linked_now", 0), "counts": run["counts"], "results": run["results"]}

    return [SagaStep("reconcile_catalog", xref)]


BUILDERS = {
    "INT-166": build_int166_steps,
    "INT-167": build_int167_steps,
    "INT-168": build_int168_steps,
    "INT-169": build_int169_steps,
    "INT-170": build_int170_steps,
    "INT-171": build_int171_steps,
    "INT-172": build_int172_steps,
    "INT-173": build_int173_steps,
    "INT-174": build_int174_steps,
    "INT-175": build_int175_steps,
}
