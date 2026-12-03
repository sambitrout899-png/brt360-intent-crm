"""Material Management intents INT-182..186 (intent_engine/material_intents.py) - run inside the intent pipeline's saga, so
permissions, flows and the audit trail apply. The work is crm_core/material_service.py and material_orders.py."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.crm_core import material_orders, material_service as mm
from app.data_intelligence import event_bus
from app.orchestration.orchestrator import SagaStep


def _actor(entities: dict[str, Any]) -> int | None:
    return int(entities["_actor_user_id"]) if entities.get("_actor_user_id") else None


def _licensed(db: Session, tenant_id: int) -> None:
    if not mm.enabled(db, tenant_id):
        raise ValueError("Material Management isn't licensed for this organization")


def build_int182_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-182 - Reserve an order's materials."""

    def run() -> dict[str, Any]:
        _licensed(db, tenant_id)
        out = material_orders.reserve(db, tenant_id, entities.get("order_id"), "INT-182", _actor(entities))
        event_bus.publish(db, execution_id, "materials.reserved", {"order_id": out["order_id"], "status": out["status"]})
        return out

    return [SagaStep("reserve_order_materials", run)]


def build_int183_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-183 - Issue an order's materials (to the engineer, or shipped to the customer)."""

    def run() -> dict[str, Any]:
        _licensed(db, tenant_id)
        to = "customer" if str(entities.get("to") or "engineer") == "customer" else "engineer"
        wo = int(entities["work_order_id"]) if str(entities.get("work_order_id") or "").isdigit() else None
        out = material_orders.issue(db, tenant_id, entities.get("order_id"), to, wo, "INT-183", _actor(entities))
        if to == "customer":
            done = material_orders.consume(db, tenant_id, entities.get("order_id"), None, "INT-183", _actor(entities))
            out["note"] = f"{out['note']} · {done['note']}"
        event_bus.publish(db, execution_id, "materials.issued", {"order_id": out["order_id"], "to": to, "status": out["status"]})
        return out

    return [SagaStep("issue_order_materials", run)]


def build_int184_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-184 - Release an order's materials."""

    def run() -> dict[str, Any]:
        _licensed(db, tenant_id)
        out = material_orders.release(db, tenant_id, entities.get("order_id"), str(entities.get("reason") or ""), "INT-184", _actor(entities))
        event_bus.publish(db, execution_id, "materials.released", {"order_id": out["order_id"]})
        return out

    return [SagaStep("release_order_materials", run)]


def build_int185_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-185 - Receive goods (against a purchase order, or straight into a location)."""

    def run() -> dict[str, Any]:
        _licensed(db, tenant_id)
        if entities.get("purchase_order"):
            po = mm.get_po(db, tenant_id, entities["purchase_order"])
            lines = entities.get("lines") if isinstance(entities.get("lines"), list) else None
            out = mm.receive_po(db, tenant_id, po, lines, _actor(entities))
            result = {"purchase_order": po.number, "status": po.status, "received": len(out["received"]), "filled": out["filled"]}
        else:
            location = entities.get("location") or (mm.default_location(db, tenant_id).id if mm.default_location(db, tenant_id) else None)
            if location is None:
                raise ValueError("Into which location? Add a warehouse under Material Management -> Setup")
            out = mm.receive(db, tenant_id, entities.get("material"), location, entities.get("quantity"), entities.get("serials"),
                             entities.get("unit_cost"), str(entities.get("reference") or ""), _actor(entities))
            result = {"movement": out["movement"]["number"], "filled": out["filled"]}
        event_bus.publish(db, execution_id, "materials.received", {k: v for k, v in result.items() if k != "filled"})
        return result

    return [SagaStep("receive_goods", run)]


def build_int186_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-186 - Raise a purchase requisition (or, with no material, replenish everything at its reorder point)."""

    def run() -> dict[str, Any]:
        _licensed(db, tenant_id)
        if not entities.get("material"):
            raised = mm.replenish(db, tenant_id, _actor(entities))
            event_bus.publish(db, execution_id, "materials.replenished", {"requisitions": [p["number"] for p in raised]})
            return {"requisitions": [p["number"] for p in raised],
                    "note": f"{len(raised)} requisition(s) raised" if raised else "Nothing is at its reorder point"}
        po = mm.create_po(db, tenant_id, [{"material": entities["material"], "quantity": entities.get("quantity") or 1}],
                          entities.get("vendor"), entities.get("location"), "manual", None, str(entities.get("note") or ""), _actor(entities))
        event_bus.publish(db, execution_id, "materials.requisition_raised", {"purchase_order": po.number, "status": po.status})
        return {"purchase_order": po.number, "status": po.status, "total": mm.po_out(db, tenant_id, po)["total"]}

    return [SagaStep("raise_requisition", run)]


# The intents this module carries out (app/capabilities.py).
BUILDERS = {"INT-182": build_int182_steps, "INT-183": build_int183_steps, "INT-184": build_int184_steps,
            "INT-185": build_int185_steps, "INT-186": build_int186_steps}
