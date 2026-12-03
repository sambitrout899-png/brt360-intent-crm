"""The tenant's retention window and suspension grace period (SLA policies) on an installed service - started from
its asset (Change a service, INT-107), never from the order that installed it."""

import time


def _active_order(client, offering_name="Fiber 500 Bundle", price=1000, company="Acme Telecom"):
    client.post(
        "/api/intents",
        json={
            "text": f"Launch a new bundle. name: {offering_name}, composition: Fiber500, "
            f"segment: B2B-SMB, channel: B2B, price: {price}, discount: 0"
        },
    )
    opp_id = client.post(
        "/api/intents",
        json={"text": f"Qualify this lead. company_name: {company}, source: referral, region: North"},
    ).json()["result"]["opportunity_id"]
    quote_id = client.post(
        "/api/intents",
        json={"text": f"Configure and quote this bundle. opportunity_id: {opp_id}, offering_name: {offering_name}"},
    ).json()["result"]["quote_id"]
    client.post("/api/intents", json={"text": f"Approve this quote. quote_id: {quote_id}"})
    return client.post(
        "/api/intents", json={"text": f"Activate this order end-to-end. quote_id: {quote_id}"}
    ).json()["result"]["order_id"]


def _asset_of(client, order_id):
    from app.models.fulfillment import Asset
    from app.models.orders import OrderItem

    with client.TestSessionLocal() as db:
        item_ids = [i.id for i in db.query(OrderItem).filter(OrderItem.order_id == order_id)]
        return db.query(Asset).filter(Asset.order_item_id.in_(item_ids)).one().id


def _service_status(client, asset_id):
    from app.models.fulfillment import Asset

    with client.TestSessionLocal() as db:
        return db.get(Asset, asset_id).status.value


def _intent(client, code, **entities):
    return client.post("/api/intents", json={"text": "", "structured": {"intent_type": code, "entities": entities}}).json()


def _add_policy(client, clock_type, duration_hours, on_breach_action="auto_cancel"):
    resp = client.post(
        "/api/admin/sla-policies",
        json={"clock_type": clock_type, "duration_hours": duration_hours, "on_breach_action": on_breach_action},
    )
    assert resp.status_code == 201


def test_cancel_without_policy_is_still_immediate(client):
    asset_id = _asset_of(client, _active_order(client, company="RetentionNoPolicyCo"))
    body = _intent(client, "INT-107", asset_id=asset_id, asset_operation="disconnect")
    assert body["status"] == "executed", body
    assert body["result"].get("status") != "pending_cancellation" and (body["result"].get("order_id") or body["result"].get("quote_id"))


def test_cancel_with_policy_opens_retention_window(client):
    _add_policy(client, "retention_window", 24.0)
    order_id = _active_order(client, company="RetentionWindowCo")
    asset_id = _asset_of(client, order_id)

    body = _intent(client, "INT-107", asset_id=asset_id, asset_operation="disconnect")
    assert body["result"]["status"] == "pending_cancellation", body
    assert "retention_window_deadline" in body["result"]

    order = client.get(f"/api/orders/{order_id}").json()
    assert order["status"] == "completed"
    # Not deprovisioned yet - the service is still live.
    assert _service_status(client, asset_id) == "active"
    assert order["service_orders"][0]["status"] == "active"


def test_retain_decision_restores_order_to_active(client):
    _add_policy(client, "retention_window", 24.0)
    asset_id = _asset_of(client, _active_order(client, company="RetainMeCo"))
    _intent(client, "INT-107", asset_id=asset_id, asset_operation="disconnect")

    body = _intent(client, "INT-107", asset_id=asset_id, asset_operation="disconnect", decision="retain")
    assert body["result"]["status"] == "active" and body["result"]["retained"] is True, body
    assert _service_status(client, asset_id) == "active"

    # The clock was completed, not left running - a sweep should find nothing due.
    sweep = client.post("/api/admin/sla/process-due").json()
    assert sweep["checked"] == 0


def test_retention_window_lapse_cancels_order(client):
    _add_policy(client, "retention_window", 0.0001)
    asset_id = _asset_of(client, _active_order(client, company="LapsedRetentionCo"))
    _intent(client, "INT-107", asset_id=asset_id, asset_operation="disconnect")

    time.sleep(0.5)
    sweep = client.post("/api/admin/sla/process-due").json()
    assert sweep["checked"] == 1
    assert sweep["breached"][0]["outcome"] == "cancelled", sweep

    assert _service_status(client, asset_id) == "decommissioned"

    audit = client.get("/api/audit").json()
    assert audit[0]["intent_type"] == "SYS-SLA"


def test_suspend_starts_grace_clock_and_escalates_to_terminated(client):
    _add_policy(client, "suspension_grace", 0.0001)
    asset_id = _asset_of(client, _active_order(client, company="SuspendGraceCo"))

    body = _intent(client, "INT-107", asset_id=asset_id, asset_operation="suspend")
    assert body["status"] == "executed" and "suspension_grace_deadline" in body["result"], body
    assert _intent(client, "INT-108", order_id=body["result"]["order_id"])["status"] == "executed"
    assert _service_status(client, asset_id) == "suspended"

    time.sleep(0.5)
    sweep = client.post("/api/admin/sla/process-due").json()
    assert sweep["checked"] == 1
    assert sweep["breached"][0]["outcome"] == "terminated", sweep

    assert _service_status(client, asset_id) == "decommissioned"


def test_repeated_suspend_does_not_start_duplicate_clocks(client):
    _add_policy(client, "suspension_grace", 24.0)
    asset_id = _asset_of(client, _active_order(client, company="DoubleSuspendCo"))
    _intent(client, "INT-107", asset_id=asset_id, asset_operation="suspend")
    again = _intent(client, "INT-107", asset_id=asset_id, asset_operation="suspend")
    assert again["status"] == "failed"  # one asset-based order at a time

    clocks = client.get("/api/admin/sla-clocks?status=running").json()
    matching = [c for c in clocks if c["clock_type"] == "suspension_grace" and c["entity_id"] == asset_id]
    assert len(matching) == 1
