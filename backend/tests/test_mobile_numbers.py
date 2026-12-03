"""B2C mobile: number feasibility lists vanity (platinum / gold / silver - with a one-time charge) and standard numbers
to choose from; number reservation takes the one picked (a vanity number adds its charge to the order, a number held on
another order is never offered again, an unpicked reservation never hands out a vanity number); no installation; the
standard mobile activation provisions HLR/HSS, data policy, charging and the welcome SMS (and the eSIM profile only for
an eSIM)."""

import json

from app.crm_core import comm_mobile
from app.models.fulfillment_orders import FulfillmentOrder, FulfillmentTask
from app.models.order_mgmt import OmLine
from tests.test_b2c_direct_order import _run, _setup


def test_numbers_are_classed_by_how_memorable_they_are():
    tier = lambda n: comm_mobile.number_class(n)["tier"]  # noqa: E731
    assert tier("9100099999") == "platinum" and tier("9100123456") == "platinum" and tier("9100654321") == "platinum"
    assert tier("9100047777") == "gold" and tier("9100046789") == "gold" and tier("9100454545") == "gold" and tier("9100786786") == "gold"
    assert tier("9100123321") == "silver" and tier("9100041000") == "silver" and tier("9100047788") == "silver" and tier("9100044545") != "standard"
    assert tier("9100047391") == "standard"


def _order(client, name, plan="Postpaid 399", channel="store"):
    party = _run(client, "INT-41", name=name)["result"]["party_id"]
    order = _run(client, "INT-104", party_id=party, products=[plan], order_channel=channel)["result"]["order_id"]
    assert _run(client, "INT-160", order_id=order, sim_type="physical")["status"] == "executed"
    return order


def test_number_feasibility_lists_vanity_and_standard_and_a_vanity_pick_is_charged_once(client):
    _setup(client)
    assert client.post("/api/mobile/sample-catalog").status_code == 200
    order = _order(client, "Vanity Buyer")
    feas = _run(client, "INT-161", order_id=order)
    assert feas["status"] == "executed", feas.get("rationale")
    numbers = feas["result"]["numbers"]
    tiers = {n["tier"] for n in numbers["vanity"]}
    assert {"platinum", "gold", "silver"} <= tiers and numbers["standard"], numbers
    assert all(n["price"] > 0 for n in numbers["vanity"]) and all(n["price"] == 0 for n in numbers["standard"])
    assert "Number feasibility" in feas["result"]["journey"]["stages"][3]["label"]
    # searched by digits
    found = client.get(f"/api/order-management/orders/{order}/numbers", params={"search": "786"}).json()
    assert all("786" in n["value"] for n in found["vanity"] + found["standard"]) and found["vanity"] + found["standard"]

    # a number picked from a search opens the reservation with it selected (in the picker, priced)
    searched = (found["vanity"] + found["standard"])[0]["value"]
    form = client.post("/api/intents/prepare", json={"intent_type": "INT-162", "entities": {"order_id": order, "msisdn": searched}}).json()
    field = next(f for f in form["fields"] if f["key"] == "msisdn")
    assert searched in [o["value"] for o in field["options"]], field

    gold = next(n for n in numbers["vanity"] if n["tier"] == "gold")
    held = _run(client, "INT-162", order_id=order, msisdn=gold["value"], iccid="8991000000000077777")
    assert held["status"] == "executed", held.get("rationale")
    sel = held["result"]["journey"]["selection"]
    assert sel["msisdn"] == gold["value"] and sel["number_class"] == "gold" and sel["number_charge"] == gold["price"]
    with client.TestSessionLocal() as db:
        line = db.query(OmLine).filter(OmLine.context_type == "order", OmLine.context_id == order, OmLine.integration_id == f"VANITY-{order}").one()
        assert line.price_type == "one_time" and line.net_price == gold["price"]

    # another order: the gold number is held - not offered, not reservable; an unpicked reservation takes a standard number
    other = _order(client, "Second Buyer")
    _run(client, "INT-161", order_id=other)
    offered = client.get(f"/api/order-management/orders/{other}/numbers").json()
    assert gold["value"] not in [n["value"] for n in offered["vanity"] + offered["standard"]]
    taken = _run(client, "INT-162", order_id=other, msisdn=gold["value"], iccid="8991000000000066666")
    assert taken["status"] != "executed" and "reserved on another order" in taken["rationale"]
    auto = _run(client, "INT-162", order_id=other, iccid="8991000000000066666")
    assert auto["status"] == "executed" and auto["result"]["journey"]["selection"]["number_class"] == "standard", auto.get("rationale")


def test_a_modeller_postpaid_plan_on_no_mobile_product_line_is_mobile_numbers_not_installation(client):
    from app.crm_core import comm_mobile as cm
    from app.models.catalog import OfferingStatus, ProductOffering
    from app.orchestration import fulfillment_engine

    _setup(client)
    with client.TestSessionLocal() as db:
        db.add(ProductOffering(tenant_id=1, name="Postpaid 599 Unlimited", segment="B2C", status=OfferingStatus.active, price=599,
                               composition="Postpaid 599 Unlimited"))
        db.add(ProductOffering(tenant_id=1, name="Postpaid Fibre 300", segment="B2C", status=OfferingStatus.active, price=799,
                               composition="Postpaid Fibre 300"))
        db.commit()
        assert fulfillment_engine.service_type_for(db, 1, ["Postpaid 599 Unlimited"]) == "mobile"
        assert fulfillment_engine.service_type_for(db, 1, ["Postpaid Fibre 300"]) == "fixed"  # names something installed
        assert cm.site_free(db, 1, ["Postpaid 599 Unlimited"]) and not cm.site_free(db, 1, ["Postpaid Fibre 300"])
    party = _run(client, "INT-41", name="Modeller Postpaid")["result"]["party_id"]
    raised = _run(client, "INT-104", party_id=party, products=["Postpaid 599 Unlimited"], order_channel="store")
    assert raised["status"] == "executed", raised.get("rationale")
    order = raised["result"]["order_id"]
    assert raised["result"]["journey"]["service_type"] == "mobile"
    assert _run(client, "INT-160", order_id=order, sim_type="physical")["status"] == "executed"
    feas = _run(client, "INT-161", order_id=order)
    assert feas["status"] == "executed" and feas["result"]["numbers"]["standard"] and feas["result"]["numbers"]["vanity"], feas.get("rationale")
    assert _run(client, "INT-162", order_id=order, iccid="8991000000000044444")["status"] == "executed"
    done = _run(client, "INT-164", order_id=order)
    assert done["status"] == "executed" and done["result"]["fulfillment_pattern"].startswith("Mobile"), done.get("rationale")
    with client.TestSessionLocal() as db:
        from app.models.assurance import WorkOrder

        assert db.query(WorkOrder).filter(WorkOrder.order_id == order).count() == 0
        assert not db.query(FulfillmentOrder).filter(FulfillmentOrder.crm_order_id == order, FulfillmentOrder.layer == "TOM").count()


def test_a_number_from_a_pool_with_a_country_code_format_is_reserved_however_it_is_written(client):
    from app.crm_core import inventory_service as inv

    _setup(client)
    assert client.post("/api/mobile/sample-catalog").status_code == 200
    with client.TestSessionLocal() as db:
        inv.ensure_types(db, 1)
        inv.save_pool(db, 1, {"name": "KA numbers", "type_code": "phone_number", "range_start": "7022000000", "range_end": "7022000999",
                              "format": "+91{n}"})
        db.commit()
    first = _order(client, "Plus Ninety One")
    feas = _run(client, "INT-161", order_id=first)
    listed = feas["result"]["numbers"]["standard"][0]["value"]
    assert listed.startswith("+91"), listed
    # picked as listed (+91...) - and, on another order, as the digits only (91...) the way the screen sent it
    ok = _run(client, "INT-162", order_id=first, msisdn=listed, iccid="8991000000000033333")
    assert ok["status"] == "executed", ok.get("rationale")
    second = _order(client, "Digits Only")
    _run(client, "INT-161", order_id=second)
    other = client.get(f"/api/order-management/orders/{second}/numbers").json()["standard"]
    assert listed not in [n["value"] for n in other]  # held on the first order
    digits = other[0]["value"].lstrip("+")
    ok2 = _run(client, "INT-162", order_id=second, msisdn=digits, iccid="8991000000000022222")
    assert ok2["status"] == "executed", ok2.get("rationale")
    assert ok2["result"]["journey"]["selection"]["msisdn"] == digits


def _asset_attrs(db, order):
    from app.models.fulfillment import Asset
    from app.models.orders import Order

    item = db.get(Order, order).items[0]
    asset = db.query(Asset).filter(Asset.order_item_id == item.id).one()
    return json.loads(asset.attributes or "{}")


def test_the_standard_mobile_activation_provisions_the_network_and_installs_nothing(client):
    _setup(client)
    assert client.post("/api/mobile/sample-catalog").status_code == 200
    order = _order(client, "Activate Me")
    _run(client, "INT-161", order_id=order)
    # the reservation asks for the number and the physical SIM (typed in - no SIM stock in Inventory here)
    form = {f["key"]: f for f in client.post("/api/intents/prepare", json={"intent_type": "INT-162", "entities": {"order_id": order}}).json()["fields"]}
    assert form["msisdn"]["required"] and form["iccid"]["required"], form.get("iccid")
    assert _run(client, "INT-162", order_id=order, iccid="8991000000000055555")["status"] == "executed"
    done = _run(client, "INT-164", order_id=order)
    assert done["status"] == "executed", done.get("rationale")
    with client.TestSessionLocal() as db:
        som = db.query(FulfillmentOrder).filter(FulfillmentOrder.crm_order_id == order, FulfillmentOrder.layer == "SOM").one()
        tasks = db.query(FulfillmentTask).filter(FulfillmentTask.fulfillment_order_id == som.id).order_by(FulfillmentTask.id).all()
        elements = {json.loads(t.config_json or "{}").get("element"): t.status for t in tasks if t.function == "provision_network"}
        assert elements == {"hlr_hss": "completed", "smdp": "skipped", "pcrf": "completed", "ocs": "completed", "welcome_sms": "completed"}, elements
        assert not db.query(FulfillmentOrder).filter(FulfillmentOrder.crm_order_id == order, FulfillmentOrder.layer == "TOM").count()
        # the service asset shows the number, the SIM and its IMSI
        from app.models.mobile import MbLine

        line = db.query(MbLine).filter(MbLine.order_id == order).one()
        attrs = _asset_attrs(db, order)
        assert attrs["MSISDN"] == line.msisdn and attrs["ICCID"] == "8991000000000055555" and attrs["IMSI"] == line.imsi and line.imsi
        assert attrs["SIM type"] == "Physical SIM"
