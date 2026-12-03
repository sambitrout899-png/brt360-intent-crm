"""Service Management intents INT-176..179 (intent_engine/svcops_intents.py) - run inside the intent pipeline's saga, so
permissions, flows and the audit trail apply to incidents as to every other change. The work is
crm_core/svcops_service.py and crm_core/svcops_notify.py."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.crm_core import svcops_notify, svcops_service as ops
from app.data_intelligence import event_bus
from app.models.auth import User
from app.models.svcops import CLOSED_STATUSES
from app.orchestration.orchestrator import SagaStep


def _who(db: Session, entities: dict[str, Any]) -> str:
    user = db.get(User, entities.get("_actor_user_id")) if entities.get("_actor_user_id") else None
    return (user.name or user.email) if user is not None else ""


def build_int176_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-176 - Report a network alarm or outage."""

    def ingest() -> dict[str, Any]:
        out = ops.ingest_event(db, tenant_id, {
            "node": entities.get("node"), "region": entities.get("region"), "event_type": entities.get("event_type"),
            "severity": entities.get("severity"), "message": entities.get("message"), "service_type": entities.get("service_type"),
            "source": entities.get("alarm_source") or "intent", "external_id": entities.get("alarm_id"),
        }, by=_who(db, entities))
        o = out.get("outage") or {}
        event_bus.publish(db, execution_id, f"svcops.event_{out['action']}", {"event_id": (out.get("event") or {}).get("id"), "outage": o.get("number")})
        return {"action": out["action"], "outage_number": o.get("number"), "outage_id": o.get("id"), "status": o.get("status"),
                "customers": o.get("customers", 0), "tickets": (out.get("tickets") or {}).get("created", 0), "title": o.get("title"),
                "eta": o.get("eta_local"), "event": out.get("event"), "notifications": out.get("notifications")}

    return [SagaStep("ingest_network_event", ingest)]


def build_int177_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-177 - Schedule planned maintenance."""

    def schedule() -> dict[str, Any]:
        out = ops.declare(db, tenant_id, {
            "kind": "planned", "items": entities.get("node"), "region": entities.get("region"), "starts_at": entities.get("starts_at"),
            "ends_at": entities.get("ends_at"), "title": entities.get("outage_title"), "description": entities.get("description"),
            "service_types": entities.get("service_type"), "notify": entities.get("notify"),
        }, by=_who(db, entities), source="intent")
        o = out["outage"]
        event_bus.publish(db, execution_id, "svcops.maintenance_scheduled", {"outage": o["number"]})
        return {"outage_number": o["number"], "outage_id": o["id"], "status": o["status"], "customers": o["customers"], "title": o["title"],
                "starts": o["starts_local"], "ends": o["ends_local"], "tickets": (out.get("tickets") or {}).get("created", 0),
                "notifications": out.get("notifications")}

    return [SagaStep("schedule_maintenance", schedule)]


def build_int178_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-178 - Update a network incident or maintenance."""

    def change() -> dict[str, Any]:
        outage = ops.outage_of(db, tenant_id, entities.get("outage_number"))
        out = ops.update(db, tenant_id, outage, {
            "status": entities.get("outage_status"), "eta": entities.get("eta"), "cause": entities.get("cause"), "note": entities.get("note"),
            "public": entities.get("public"), "add_items": entities.get("add_items"), "severity": entities.get("severity"),
        }, by=_who(db, entities))
        event_bus.publish(db, execution_id, "svcops.outage_updated", {"outage": outage.number, "status": outage.status})
        return {"outage_number": outage.number, "outage_id": outage.id, "status": outage.status, "changed": out["changed"],
                "resolution": out.get("resolution"), "notifications": out.get("notifications"), "eta": out["outage"]["eta_local"]}

    return [SagaStep("update_outage", change)]


_STAGE_OF_STATUS = {"detected": "started", "investigating": "update", "identified": "update", "monitoring": "update", "resolved": "resolved",
                    "scheduled": "advance", "in_progress": "started", "completed": "resolved", "cancelled": "cancelled"}


def build_int179_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-179 - Notify the affected customers (or preview it)."""

    def send() -> dict[str, Any]:
        outage = ops.outage_of(db, tenant_id, entities.get("outage_number"))
        stage = str(entities.get("notify_stage") or "").strip().lower() or _STAGE_OF_STATUS.get(outage.status, "update")
        if stage not in ("advance", "reminder", "started", "update", "resolved", "cancelled", "extended"):
            raise ops.OpsError("The message is advance, reminder, started, update, extended, resolved or cancelled")
        if stage in ("started", "update", "extended") and outage.status in CLOSED_STATUSES:
            raise ops.OpsError(f"{outage.number} is {outage.status} - send the all-clear instead")
        preview = ops._yes(entities.get("preview"))
        out = svcops_notify.plan(db, tenant_id, outage, stage, by=_who(db, entities), force=True, preview=preview,
                                 channel_only=str(entities.get("notify_channel") or "").lower())
        if not preview:
            event_bus.publish(db, execution_id, "svcops.customers_notified", {"outage": outage.number, "stage": stage})
        return {"outage_number": outage.number, "stage": stage, "preview": preview, **out}

    return [SagaStep("notify_customers", send)]


BUILDERS = {
    "INT-176": build_int176_steps,
    "INT-177": build_int177_steps,
    "INT-178": build_int178_steps,
    "INT-179": build_int179_steps,
}
