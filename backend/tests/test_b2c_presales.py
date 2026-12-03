"""B2C fixed-line orders go to Presales' feasibility check, as B2B fixed line does (Functional Map: B2C New Connect,
"Presales feasibility check" - on by default): the order waits on hold with Presales, fulfilment won't take it, and
INT-159 decides - feasible: submitted / sent on; not feasible: held (new connect) or cancelled (change order). Mobile-only
orders never go to Presales; with the switch off the Order Module's automatic checks decide as before."""

import pytest

from tests.test_b2c_direct_order import KYC, _run, _setup, no_presales, one_step, set_b2c_options


@pytest.fixture(autouse=True)
def _one_step_orders(monkeypatch):
    one_step(monkeypatch)  # Presales on the one-step order (on the journey: tests/test_b2c_journey.py)


def _held(client, order_id):
    from app.models.order_mgmt import OmOrderDetail

    db = client.TestSessionLocal()
    try:
        d = db.query(OmOrderDetail).filter(OmOrderDetail.order_id == order_id).first()
        return d.hold, d.hold_reason, d.om_status
    finally:
        db.close()


def test_a_fixed_line_b2c_order_waits_for_presales_then_goes_on(client):
    _setup(client)
    party = _run(client, "INT-15", name="Fibre Home", segment="B2C", **KYC)["result"]["party_id"]
    placed = _run(client, "INT-104", party_id=party, products=["Home Fiber 100"], order_channel="store", installation_address="7 Park Lane, Pune")
    assert placed["status"] == "executed", placed
    r = placed["result"]
    assert r["presales"] and r["feasibility"] == "presales" and "Presales" in r["note"]
    hold, reason, status = _held(client, r["order_id"])
    assert hold and reason.startswith("Waiting for Presales") and status == "pending"
    assert placed["next_actions"][0]["code"] == "INT-159"
    # fulfilment refuses it while Presales has it
    early = _run(client, "INT-25", order_id=r["order_id"], decision="approve")
    assert early["status"] != "executed" and "on hold" in str(early)
    # Presales: feasible -> released and submitted
    done = _run(client, "INT-159", order_id=r["order_id"], decision="feasible", notes="fibre in the building", technical_attributes="ONT type: GPON")
    assert done["status"] == "executed", done
    assert done["result"]["presales_outcome"] == "passed" and done["result"]["released"] and done["result"]["om_status"] in ("booked", "awaiting_shipping")
    assert _held(client, r["order_id"])[0] is False
    again = _run(client, "INT-159", order_id=r["order_id"], decision="feasible")
    assert again["status"] != "executed" and "isn't waiting" in str(again)


def test_not_feasible_keeps_a_new_connect_on_hold_and_mobile_never_waits(client):
    _setup(client)
    party = _run(client, "INT-41", name="No Fibre")["result"]["party_id"]
    order = _run(client, "INT-104", party_id=party, products=["Home Fiber 100"], installation_address="1 Far Road")["result"]["order_id"]
    said = _run(client, "INT-159", order_id=order, decision="not_feasible", notes="no fibre in the area")
    assert said["status"] == "executed" and said["result"]["presales_outcome"] == "failed"
    hold, reason, _ = _held(client, order)
    assert hold and reason.startswith("Not feasible (Presales)")
    # an override needs a reason
    assert client.post("/api/mobile/sample-catalog").status_code == 200
    mobile = _run(client, "INT-104", party_id=party, products=["Postpaid 399"], order_channel="store")
    assert mobile["status"] == "executed" and not mobile["result"].get("presales")


def test_the_map_switch_turns_presales_off_and_the_journey_shows_it(client):
    _setup(client)
    assert client.get("/api/admin/order-management/b2c-journey").json()["settings"]["presales_check"] == "installed"
    plan = no_presales(client)
    assert any(c["kind"] == "process_option" and c["option"] == "presales_check" for c in plan["changes"]), plan
    assert client.get("/api/admin/order-management/b2c-journey").json()["settings"]["presales_check"] == "off"
    refused = client.put("/api/admin/order-management/b2c-journey", json={"presales_check": "installed"})
    assert refused.status_code == 400 and "Functional Map" in refused.text
    party = _run(client, "INT-41", name="Straight Through")["result"]["party_id"]
    r = _run(client, "INT-104", party_id=party, products=["Home Fiber 100"], installation_address="2 Lake Road")["result"]
    assert not r.get("presales") and r["feasibility"] == "passed"
    set_b2c_options(client, presales_check="installed")
    r = _run(client, "INT-104", party_id=party, products=["Home Fiber 100"], installation_address="2 Lake Road")["result"]
    assert r["presales"]


def test_a_technical_change_to_a_fixed_line_service_waits_for_presales(client):
    from test_sales_to_order import classic_fulfillment

    from app.models.accounts import ServiceAccount
    from app.models.fulfillment import Asset
    from tests.test_b2c_direct_order import _follow

    classic_fulfillment(client)
    _setup(client)
    no_presales(client)  # install the service first
    party = _run(client, "INT-41", name="Mover")["result"]["party_id"]
    placed = _run(client, "INT-104", party_id=party, products=["Home Fiber 100"], order_channel="web", installation_address="1 Old Road")
    _follow(client, placed, placed["result"]["order_id"])
    db = client.TestSessionLocal()
    asset_id = db.query(Asset.id).join(ServiceAccount, ServiceAccount.id == Asset.service_account_id).filter(ServiceAccount.party_id == party).scalar()
    db.close()
    set_b2c_options(client, presales_check="installed")
    move = _run(client, "INT-107", asset_id=asset_id, asset_operation="relocate", target_site="9 New Street, Pune")
    assert move["status"] == "executed" and move["result"]["presales"], move
    order = move["result"]["order_id"]
    assert _held(client, order)[0]
    stopped = _run(client, "INT-159", order_id=order, decision="not_feasible", notes="no coverage at the new address")
    assert stopped["status"] == "executed" and stopped["result"]["status"] == "cancelled"
    # a price-only change never waits
    price_only = _run(client, "INT-107", asset_id=asset_id, asset_operation="modify", new_monthly_price=450)
    assert price_only["status"] == "executed" and not price_only["result"].get("presales")
