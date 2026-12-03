"""INT-104 Place a B2C order and INT-105 Log an order interaction
(crm_core/b2c_order_service.py does the work)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.crm_core import b2c_order_service as b2c
from app.data_intelligence import event_bus
from app.orchestration.orchestrator import SagaStep


def build_int104_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    def step() -> dict[str, Any]:
        out = b2c.place_order(db, tenant_id, entities, execution_id)
        event_bus.publish(db, execution_id, "b2c_order.placed",
                          {k: out[k] for k in ("order_id", "party_id", "channel", "feasibility", "om_status") if k in out})
        return out

    return [SagaStep("place_b2c_order", step)]


def build_int105_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    def step() -> dict[str, Any]:
        out = b2c.log_interaction(db, tenant_id, entities)
        event_bus.publish(db, execution_id, "b2c_order.interaction", {k: out.get(k) for k in ("order_id", "party_id", "channel", "kind")})
        return out

    return [SagaStep("log_interaction", step)]


from app.orchestration.actions_offering_order import build_int106_steps

BUILDERS = {"INT-104": build_int104_steps, "INT-105": build_int105_steps, "INT-106": build_int106_steps}

def build_int107_steps(db, tenant_id, execution_id, entities):
    # a B2B change that alters the price goes through the quote process first; any other change is ordered at once
    from app.crm_core import change_quote
    asset_id = int(entities["asset_id"]) if entities.get("asset_id") not in (None, "") else None  # or the order that installed it

    def step():
        from app.crm_core import abo_service, sla_service

        operation = abo_service.operation_of(entities["asset_operation"])
        if operation == "disconnect" and asset_id:
            # the tenant's retention window (SLA policy) comes first: the service stays live until it lapses or is retained
            window = sla_service.running_clock(db, tenant_id, "retention_window", "asset", asset_id)
            if window is not None:
                if str(entities.get("decision") or "").lower() == "retain":
                    sla_service.complete_clock(db, tenant_id, "retention_window", "asset", asset_id)
                    event_bus.publish(db, execution_id, "asset.retained", {"asset_id": asset_id})
                    return {"asset_id": asset_id, "status": "active", "retained": True}
                return {"asset_id": asset_id, "status": "pending_cancellation", "retention_window_deadline": window.deadline.isoformat()}
            if not entities.get("_retention_lapsed"):
                abo_service.check_changeable(db, tenant_id, asset_id)  # nothing in progress on it before a window opens
                clock = sla_service.start_clock(db, tenant_id, "retention_window", "asset", asset_id)
                if clock is not None:
                    event_bus.publish(db, execution_id, "asset.retention_window_opened", {"asset_id": asset_id, "deadline": clock.deadline.isoformat()})
                    return {"asset_id": asset_id, "status": "pending_cancellation", "retention_window_deadline": clock.deadline.isoformat()}
        out = change_quote.route(db, tenant_id, asset_id, entities["asset_operation"], entities)
        if out.get("route") == "quote":
            event_bus.publish(db, execution_id, "asset_change.quoted", {k: out[k] for k in ("quote_id", "opportunity_id", "asset_id", "operation")})
        elif asset_id and operation == "suspend":
            # the suspension's grace period: if nothing is resolved it ends in termination (_handle_suspension_breach)
            if sla_service.running_clock(db, tenant_id, "suspension_grace", "asset", asset_id) is None and \
                    (clock := sla_service.start_clock(db, tenant_id, "suspension_grace", "asset", asset_id)) is not None:
                out["suspension_grace_deadline"] = clock.deadline.isoformat()
        elif asset_id and operation in ("resume", "disconnect", "terminate", "port_out"):
            sla_service.complete_clock(db, tenant_id, "suspension_grace", "asset", asset_id)
        return out

    return [SagaStep("submit_asset_change", step)]


def build_int108_steps(db, tenant_id, execution_id, entities):
    def complete():
        from app.crm_core import abo_service
        from app.models.orders import Order, OrderStatus
        if entities.get("_actor_role") != "admin":
            raise ValueError("Only an administrator can confirm orchestration fulfillment")
        order = db.get(Order, int(entities["order_id"]))
        if not order or order.tenant_id != tenant_id:
            raise ValueError("Order not found")
        if order.status not in (OrderStatus.activating, OrderStatus.completed):
            raise ValueError("Only an order submitted for fulfillment can be completed")
        abo_service.complete(db, order)
        from app.models.abo import AssetRevision
        ids = [r.asset_id for r in db.query(AssetRevision).filter(AssetRevision.tenant_id == tenant_id, AssetRevision.order_item_id.in_([i.id for i in order.items]))]
        return {"order_id": order.id, "status": order.status.value, "asset_ids": ids}
    return [SagaStep("complete_order_and_assetize", complete)]

def build_int159_steps(db, tenant_id, execution_id, entities):
    """INT-159 - Presales' feasibility check on a B2C order (fixed line), as INT-18 on a B2B opportunity."""
    def step():
        out = b2c.presales_decide(db, tenant_id, entities)
        event_bus.publish(db, execution_id, "b2c_order.presales_checked", {k: out.get(k) for k in ("order_id", "presales_outcome")})
        return out

    return [SagaStep("presales_check_order", step)]


BUILDERS.update({"INT-107": build_int107_steps, "INT-108": build_int108_steps, "INT-159": build_int159_steps})


# the consumer order journey (crm_core/b2c_journey.py) - one step per intent
def _journey_step(name: str, fn_name: str):
    def build(db, tenant_id, execution_id, entities):
        from app.crm_core import b2c_journey

        def step():
            out = getattr(b2c_journey, fn_name)(db, tenant_id, entities)
            event_bus.publish(db, execution_id, f"b2c_journey.{fn_name}", {"order_id": out.get("order_id"),
                                                                           "stage": (out.get("journey") or {}).get("stage")})
            return out

        return [SagaStep(name, step)]

    return build


BUILDERS.update({"INT-160": _journey_step("configure_consumer_order", "configure"),
                 "INT-161": _journey_step("check_order_feasibility", "feasibility"),
                 "INT-162": _journey_step("reserve_resources", "reserve"),
                 "INT-163": _journey_step("advance_payment", "pay"),
                 "INT-164": _journey_step("activate_consumer_order", "activate"),
                 "INT-165": _journey_step("ship_sim", "ship")})


def _journey_discount_decided(db, tenant_id, instance, execution_id):
    from app.crm_core import b2c_journey

    return b2c_journey.approval_decided(db, tenant_id, instance, execution_id)


from app.crm_core import approval_service as _approvals  # noqa: E402

_approvals.on_decided("order", "journey_discount", _journey_discount_decided)


# Siebel asset-based ordering around a change order (INT-110..115) - abo_service does the work


def _change_order(db, tenant_id, entities):
    """The change order named - or the asset's change still to be fulfilled."""
    from app.crm_core import abo_service
    from app.models.orders import Order
    if entities.get("order_id") not in (None, ""):
        order = db.get(Order, int(entities["order_id"]))
        if order is None or order.tenant_id != tenant_id:
            raise ValueError("Order not found")
        return order
    change = abo_service.open_change(db, int(entities["asset_id"]))
    if change is None or change.tenant_id != tenant_id:
        raise ValueError(f"Asset {entities['asset_id']} has no change order still to be fulfilled")
    return db.get(Order, change.order_id)


def _asset_id(entities):
    return int(entities["asset_id"]) if entities.get("asset_id") not in (None, "") else None


def build_int110_steps(db, tenant_id, execution_id, entities):
    from app.crm_core import abo_service
    return [SagaStep("cancel_asset_change", lambda: abo_service.cancel(db, tenant_id, _change_order(db, tenant_id, entities),
                                                                       entities.get("reason")))]


def build_int111_steps(db, tenant_id, execution_id, entities):
    from app.crm_core import abo_service
    return [SagaStep("revise_asset_change", lambda: abo_service.revise(db, tenant_id, _change_order(db, tenant_id, entities),
                                                                       entities, entities.get("reason")))]


def build_int112_steps(db, tenant_id, execution_id, entities):
    from app.crm_core import abo_service
    return [SagaStep("bulk_asset_change", lambda: abo_service.bulk(
        db, tenant_id, entities["asset_operation"], {k: v for k, v in entities.items() if k not in ("asset_ids", "party_id", "current_offering")},
        asset_ids=entities.get("asset_ids"), party_id=entities.get("party_id"), current_offering=entities.get("current_offering")))]


def build_int113_steps(db, tenant_id, execution_id, entities):
    from app.crm_core import abo_service
    return [SagaStep("asset_history", lambda: abo_service.history(db, tenant_id, int(entities["asset_id"]), entities.get("as_of")))]


def build_int114_steps(db, tenant_id, execution_id, entities):
    from app.crm_core import abo_service
    return [SagaStep("quote_asset_change", lambda: abo_service.quote(db, tenant_id, _asset_id(entities), entities["asset_operation"], entities))]


def build_int115_steps(db, tenant_id, execution_id, entities):
    from app.crm_core import abo_service
    return [SagaStep("order_change_quote", lambda: abo_service.order_quote(db, tenant_id, entities["quote_number"]))]


BUILDERS.update({"INT-110": build_int110_steps, "INT-111": build_int111_steps, "INT-112": build_int112_steps,
                 "INT-113": build_int113_steps, "INT-114": build_int114_steps, "INT-115": build_int115_steps})
