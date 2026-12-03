"""Asset-based ordering is started from the asset, one order at a time (user rule, 2026-11-19):

- Change a service (INT-107) creates a NEW order on the asset - type Modify (Suspend, Resume, Disconnect ...) - never
  works on an existing order; the order names its asset (O -> A) and the asset lists its order (A -> O).
- No other asset-based order starts on the asset until the one in progress is completed or cancelled.
- The older order-based live-service intents (INT-08 / 09 / 70) refuse an installed order and name the asset.
- Revise and follow-on are the only order-based changes - offered from Track the order (INT-71).
- The CSR desk's point of action is the asset."""

from test_asset_ordering import installed
from test_post_order_scenarios import _changes_held  # noqa: F401 - change orders stay in flight until INT-108
from test_offering_order_intent import invoke

from app.models.orders import Order


def _party_of(client, order_id):
    with client.TestSessionLocal() as db:
        return db.get(Order, order_id).party_id


def test_a_change_is_a_new_modify_order_on_the_asset_and_one_at_a_time(client):
    asset_id, source_order = installed(client)

    # never from an existing order
    by_order = invoke(client, "INT-107", order_id=source_order, asset_operation="modify", quantity=2)
    assert by_order["status"] != "executed" and "asset" in by_order["rationale"].lower(), by_order

    changed = invoke(client, "INT-107", asset_id=asset_id, asset_operation="modify", quantity=2)
    assert changed["status"] == "executed", changed
    change_order = changed["result"]["order_id"]
    assert change_order != source_order

    # O -> A: the order reads Modify and names its asset; A -> O: the asset lists the order
    order = client.get(f"/api/orders/{change_order}").json()
    assert order["order_action"] == "Upgrade" and order["asset_id"] == asset_id
    party = client.get(f"/api/parties/{_party_of(client, source_order)}/360").json()
    asset = next(a for sa in party["service_accounts"] for a in sa["assets"] if a["id"] == asset_id)
    assert any(h["order_id"] == change_order for h in asset["order_history"])
    assert next(o for o in party["orders"] if o["id"] == change_order)["order_action"] == "Upgrade"

    # no second asset-based order while this one is in progress - not even a later-dated one
    for extra in ({"asset_operation": "modify", "quantity": 3}, {"asset_operation": "suspend", "due_date": "2099-01-01"}):
        second = invoke(client, "INT-107", asset_id=asset_id, **extra)
        assert second["status"] != "executed", second
        assert f"order {change_order}" in second["rationale"] and "in progress" in second["rationale"], second["rationale"]

    # a customer asking about the order: revise or cancel it from Track the order
    tracked = invoke(client, "INT-71", order_id=change_order)
    assert tracked["status"] == "executed", tracked
    assert tracked["result"]["order_type"] == "Upgrade" and tracked["result"]["asset_id"] == asset_id
    assert {"INT-111", "INT-110"} <= {a["code"] for a in tracked["result"]["after_sales"]}
    assert {"INT-111", "INT-110"} <= {a["code"] for a in tracked["next_actions"]}

    # once that order is done the next change can start
    assert invoke(client, "INT-110", order_id=change_order)["status"] == "executed"
    assert invoke(client, "INT-107", asset_id=asset_id, asset_operation="suspend")["status"] == "executed"


def test_modify_keeps_what_the_network_recorded_on_the_service(client):
    """A 5G service carries what fulfilment assigned (SIM, router, IMEI, IP block) beside its product attributes -
    a Modify neither refuses them as unknown attributes nor drops them, even when the form sends them back."""
    import json

    from app.models.fulfillment import Asset

    asset_id, _ = installed(client)
    recorded = {"sim": "8991000000000000001", "imei": "356938035643809", "ip_block": "10.1.0.0/30", "fwa_cpe": "ZTE MC888"}
    with client.TestSessionLocal() as db:
        asset = db.get(Asset, asset_id)
        data = json.loads(asset.instance_json)
        data["configuration"].setdefault("technical", {}).update(recorded)
        asset.instance_json = json.dumps(data)
        db.commit()
    changed = invoke(client, "INT-107", asset_id=asset_id, asset_operation="modify", quantity=2, technical_attributes=dict(recorded))
    assert changed["status"] == "executed", changed.get("rationale")
    assert invoke(client, "INT-108", order_id=changed["result"]["order_id"])["status"] == "executed"
    with client.TestSessionLocal() as db:
        technical = json.loads(db.get(Asset, asset_id).instance_json)["configuration"]["technical"]
    assert {k: technical.get(k) for k in recorded} == recorded


def test_order_based_live_changes_point_to_the_asset(client):
    asset_id, source_order = installed(client)
    for code, extra in (("INT-09", {"action": "suspend"}), ("INT-08", {"new_monthly_price": 900}), ("INT-70", {})):
        out = invoke(client, code, order_id=source_order, **extra)
        assert out["status"] != "executed", (code, out)
        assert f"asset #{asset_id}" in out["rationale"] and "INT-107" in out["rationale"], (code, out["rationale"])

    # a completed order is tracked - and a follow-on raised from there
    tracked = invoke(client, "INT-71", order_id=source_order)
    assert tracked["result"]["asset_ids"] == [asset_id]
    assert "INT-63" in {a["code"] for a in tracked["result"]["after_sales"]}


def test_the_csr_desk_acts_on_the_asset(client):
    asset_id, source_order = installed(client)
    party_id = _party_of(client, source_order)
    ctx = client.get(f"/api/csr/customers/{party_id}").json()
    codes = {a["code"] for a in ctx["actions"]}
    assert "INT-09" not in codes and "INT-70" not in codes  # no order-based service changes
    on_asset = {a["label"]: a["preset"] for a in ctx["actions"] if a["code"] == "INT-107"}
    assert on_asset["Modify the service"] == {"asset_operation": "modify"} and on_asset["Suspend the service"] == {"asset_operation": "suspend"}
    assert "asset_id" in next(a for a in ctx["actions"] if a["code"] == "INT-107")["fields"]
    assert next(s for s in ctx["services"] if s["id"] == asset_id)["in_progress"] is None

    changed = invoke(client, "INT-107", asset_id=asset_id, asset_operation="modify", quantity=2)
    busy = next(s for s in client.get(f"/api/csr/customers/{party_id}").json()["services"] if s["id"] == asset_id)["in_progress"]
    assert busy["order_id"] == changed["result"]["order_id"] and busy["action"] == "Upgrade"
