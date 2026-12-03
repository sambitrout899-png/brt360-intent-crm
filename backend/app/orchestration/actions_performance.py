"""Performance & Incentives intents INT-187..191 (intent_engine/performance_intents.py) - run inside the intent pipeline's
saga, so permissions, flows and the audit trail apply. The work is crm_core/performance_service.py."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.crm_core import performance_service as pi
from app.data_intelligence import event_bus
from app.models.auth import User
from app.orchestration.orchestrator import SagaStep


def _actor(db: Session, entities: dict[str, Any]) -> User:
    user = db.get(User, int(entities["_actor_user_id"])) if entities.get("_actor_user_id") else None
    if user is None:
        raise ValueError("Who is doing this? (no user)")
    return user


def _licensed(db: Session, tenant_id: int) -> None:
    if not pi.enabled(db, tenant_id):
        raise ValueError("Performance & Incentives isn't licensed for this organization")


def build_int187_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-187 - Compute the performance index (and draft statements) for a scheme's period."""

    def run() -> dict[str, Any]:
        _licensed(db, tenant_id)
        period = pi.resolve_period(db, tenant_id, entities.get("scheme"), entities.get("period_id"))
        out = pi.compute(db, tenant_id, period, _actor(db, entities).id)
        event_bus.publish(db, execution_id, "performance.computed", {"period_id": period.id, "scheme": out["scheme"], "payees": out["payees"]})
        for s in out["slipping"]:  # notification rules can tell the payee and their manager (Admin -> Notifications)
            event_bus.publish(db, execution_id, "performance.kpi_slipping", {"period_id": period.id, **s})
        return {"period_id": period.id, "period": out["period"]["label"], "scheme": out["scheme"], "payees": out["payees"],
                "slipping": [s["payee"] for s in out["slipping"]],
                "note": f"{out['payees']} scorecard(s) computed" + (f"; slipping: {', '.join(s['payee'] for s in out['slipping'])}" if out["slipping"] else "")}

    return [SagaStep("compute_performance_index", run)]


def build_int188_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-188 - Dispute an incentive statement."""

    def run() -> dict[str, Any]:
        _licensed(db, tenant_id)
        st = pi.dispute(db, tenant_id, pi.find_statement(db, tenant_id, entities.get("statement")), _actor(db, entities), str(entities.get("reason") or ""))
        event_bus.publish(db, execution_id, "performance.statement_disputed", {"statement": st.number})
        return {"statement": st.number, "status": st.status}

    return [SagaStep("dispute_statement", run)]


def build_int189_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-189 - Approve (or reject) an incentive statement - maker-checker."""

    def run() -> dict[str, Any]:
        _licensed(db, tenant_id)
        st = pi.decide(db, tenant_id, pi.find_statement(db, tenant_id, entities.get("statement")), _actor(db, entities),
                       str(entities.get("decision") or "approve").lower(), str(entities.get("note") or ""))
        event_bus.publish(db, execution_id, "performance.statement_decided", {"statement": st.number, "status": st.status})
        return {"statement": st.number, "status": st.status, "payable": st.payable}

    return [SagaStep("decide_statement", run)]


def build_int190_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-190 - Close (freeze) the incentive period; its statements go to approval."""

    def run() -> dict[str, Any]:
        _licensed(db, tenant_id)
        period = pi.resolve_period(db, tenant_id, entities.get("scheme"), entities.get("period_id"))
        out = pi.close_period(db, tenant_id, period, _actor(db, entities).id)
        event_bus.publish(db, execution_id, "performance.period_closed", {"period_id": period.id, "statements": out["statements"]})
        return {"period_id": period.id, "period": out["period"]["label"], "statements": out["statements"]}

    return [SagaStep("close_incentive_period", run)]


def build_int191_steps(db: Session, tenant_id: int, execution_id: int, entities: dict[str, Any]) -> list[SagaStep]:
    """INT-191 - Pay out the approved incentives of a closed period."""

    def run() -> dict[str, Any]:
        _licensed(db, tenant_id)
        period = pi.resolve_period(db, tenant_id, entities.get("scheme"), entities.get("period_id"))
        out = pi.pay(db, tenant_id, period)
        event_bus.publish(db, execution_id, "performance.paid", {"period_id": period.id, "paid": out["paid"], "total": out["total"]})
        return {"period_id": period.id, "period": out["period"]["label"], "paid": out["paid"], "total": out["total"]}

    return [SagaStep("pay_out_incentives", run)]


BUILDERS = {"INT-187": build_int187_steps, "INT-188": build_int188_steps, "INT-189": build_int189_steps,
            "INT-190": build_int190_steps, "INT-191": build_int191_steps}
