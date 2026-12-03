"""Order revision intents INT-180 / INT-181 (intent_engine/revision_intents.py) - run inside the intent pipeline's saga,
so permissions, flows and the audit trail apply. The work is crm_core/deal_revision.py; quote revisions are INT-30."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.crm_core import deal_revision
from app.data_intelligence import event_bus
from app.models.orders import Order
from app.orchestration.orchestrator import SagaStep


def _actor(entities: dict[str, Any]) -> int | None:
    return int(entities["_actor_user_id"]) if entities.get("_actor_user_id") else None


def build_int180_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-180 - Change an order in flight."""

    def change() -> dict[str, Any]:
        order = db.get(Order, int(entities.get("order_id") or 0))
        if order is None or order.tenant_id != tenant_id:
            raise ValueError(f"Order {entities.get('order_id')} not found")
        values = {k: v for k, v in entities.items() if not str(k).startswith("_") and k not in ("order_id", "work_order_id")}
        out = deal_revision.raise_order_change(db, tenant_id, order, values, _actor(entities), entities.get("work_order_id"))
        event_bus.publish(db, execution_id, "order.revision_raised", {"order_id": order.id, "revision": out["revision"],
                                                                      "status": out["revision_status"], "kind": out["kind"]})
        return out

    return [SagaStep("raise_order_revision", change)]


def build_int181_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-181 - Withdraw a revision."""

    def withdraw() -> dict[str, Any]:
        rev = deal_revision.of(db, tenant_id, entities.get("revision_ref"))
        out = deal_revision.withdraw(db, tenant_id, rev, str(entities.get("reason") or ""), _actor(entities))
        event_bus.publish(db, execution_id, "order.revision_withdrawn", {"revision": rev.number})
        return {**out, "order_id": rev.order_id, "quote_id": rev.base_quote_id}

    return [SagaStep("withdraw_revision", withdraw)]


# The intents this module carries out (app/capabilities.py).
BUILDERS = {"INT-180": build_int180_steps, "INT-181": build_int181_steps}
