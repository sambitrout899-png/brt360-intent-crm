"""The B2C consumer order journey (eTOM): raise -> configure -> discount approval (per the approval setup) -> feasibility
-> reserve (mobile: the MSISDN and SIM picked from the network inventory) -> advance payment (prepaid) / credit
(postpaid) -> activation through the fulfilment pattern -> ship the SIM (not for a store order) -> complete."""

from app import etom
from app.orchestration import function_map
from tests.test_b2c_direct_order import _run, _setup, set_b2c_options

INV = "/api/inventory"


def _numbers_and_sims(client):
    """A phone-number pool and three SIMs (with IMSIs) in the network inventory."""
    db = client.TestSessionLocal()
    try:
        from app.crm_core import inventory_service as inv

        inv.ensure_types(db, 1)
        pool = inv.save_pool(db, 1, {"name": "Mobile numbers", "type_code": "phone_number", "range_start": "9100000000", "range_end": "9100000099"})
        sim_type = inv.find_type(db, 1, "sim")
        for n in range(3):
            inv.create_item(db, 1, type_id=sim_type.id, identifier=f"8991000000000000{n:03d}", attributes_={"imsi": f"40410000000{n:04d}"})
        db.commit()
        return pool
    finally:
        db.close()


def test_the_map_has_the_etom_processes(client):
    keys = {p["key"]: p for p in function_map.PROCESSES}
    for k in ("b2c_fixed_prepaid", "b2c_fixed_postpaid", "b2c_mobile_prepaid", "b2c_mobile_postpaid"):
        assert k in keys and keys[k]["etom"]
    assert "INT-163" in keys["b2c_mobile_prepaid"]["steps"] and "INT-163" not in keys["b2c_mobile_postpaid"]["steps"]
    assert "INT-159" not in keys["b2c_fixed_postpaid"]["steps"] and "INT-159" not in keys["b2c"]["steps"]  # no Presales for B2C
    assert "INT-165" in keys["b2c_mobile_postpaid"]["steps"]
    assert keys["b2c"]["etom"]["INT-161"].startswith("1.1.1.5.1")
    assert function_map.PROCESS_OPTIONS["b2c"]["order_journey"]["default"] == "guided"
    assert etom.stage_label("reserve", "mobile") == "Number reservation (number & SIM)"
    assert etom.stage_label("feasibility", "mobile").startswith("Number feasibility")
    assert keys["b2c_mobile_prepaid"]["step_labels"]["INT-161"].startswith("Number feasibility")
    assert not {"INT-26", "INT-27"} & set(keys["b2c_mobile_postpaid"]["steps"])  # no installation for mobile


def test_a_prepaid_mobile_order_walks_the_journey_and_ships_its_sim(client):
    _setup(client)
    assert client.post("/api/mobile/sample-catalog").status_code == 200
    try:
        _numbers_and_sims(client)
    except Exception:  # noqa: BLE001 - inventory helpers differ: numbers then come from the mobile number range
        pass
    party = _run(client, "INT-41", name="Riya Prepaid")["result"]["party_id"]
    raised = _run(client, "INT-104", party_id=party, products=["Prepaid Smart 28"], order_channel="web")
    assert raised["status"] == "executed", raised
    order = raised["result"]["order_id"]
    j = raised["result"]["journey"]
    assert j["service_type"] == "mobile" and j["payment_type"] == "prepaid" and j["stage"] == "configure"
    assert raised["next_actions"][0]["code"] == "INT-160"

    out = _run(client, "INT-160", order_id=order, sim_type="physical")
    assert out["status"] == "executed" and out["result"]["journey"]["stage"] == "feasibility", out
    out = _run(client, "INT-161", order_id=order)
    assert out["status"] == "executed" and out["result"]["journey"]["stage"] == "reserve", out
    # what can be reserved: free numbers and SIMs from the network inventory
    form = client.post("/api/intents/prepare", json={"intent_type": "INT-162", "entities": {"order_id": order}}).json()
    msisdns = next(f for f in form["fields"] if f["key"] == "msisdn")["options"]
    assert msisdns, form
    pick = msisdns[1]["value"]
    sims = next(f for f in form["fields"] if f["key"] == "iccid")["options"]
    reserve = {"order_id": order, "msisdn": pick, **({"iccid": sims[0]["value"]} if sims else {"iccid": "8991000000000099999"})}
    out = _run(client, "INT-162", **reserve)
    assert out["status"] == "executed", out
    j = out["result"]["journey"]
    assert j["stage"] == "payment" and j["selection"]["msisdn"] == pick and j["advance_due"] > 0
    early = _run(client, "INT-164", order_id=order)
    assert early["status"] != "executed" and "payment" in str(early).lower()
    out = _run(client, "INT-163", order_id=order, payment_method="upi")
    assert out["status"] == "executed" and out["result"]["journey"]["stage"] == "activation", out
    out = _run(client, "INT-164", order_id=order)
    assert out["status"] == "executed", out
    assert out["result"]["fulfillment_pattern"].startswith("Mobile - prepaid") and out["result"]["journey"]["stage"] == "shipping"
    from app.models.mobile import MbLine

    db = client.TestSessionLocal()
    try:
        line = db.query(MbLine).filter(MbLine.order_id == order).first()
        assert line is not None and line.msisdn == pick and line.payment_type == "prepaid" and line.balance >= 0
    finally:
        db.close()
    out = _run(client, "INT-165", order_id=order, carrier="BlueDart", address="7 Lake Road, Pune")
    assert out["status"] == "executed" and out["result"]["journey"]["stage"] == "complete"
    stages = {s["key"]: s["status"] for s in out["result"]["journey"]["stages"]}
    assert stages["approval"] == "skipped" and stages["shipping"] == "done" and stages["payment"] == "done"


def test_a_store_postpaid_order_skips_payment_and_shipping_and_a_discount_waits_for_approval(client):
    _setup(client)
    assert client.post("/api/mobile/sample-catalog").status_code == 200
    assert client.post("/api/admin/approvals/standard/apply", json={}).status_code == 200  # 0-10% automatic, above: approver
    party = _run(client, "INT-41", name="Store Postpaid")["result"]["party_id"]
    order = _run(client, "INT-104", party_id=party, products=["Postpaid 399"], order_channel="store")["result"]["order_id"]
    waits = _run(client, "INT-160", order_id=order, requested_discount_pct=15)
    assert waits["status"] == "executed" and waits["result"]["journey"]["stage"] == "approval", waits
    selfish = _run(client, "INT-36", entity_type="order", entity_id=order, decision="approve", reasoning="mine")
    assert selfish["status"] != "executed" and "You asked for this approval" in selfish["rationale"]  # the standard: not your own
    client.put("/api/admin/approval-policy", json={"self_approval": True})  # one user plays both parts in this test
    decided = _run(client, "INT-36", entity_type="order", entity_id=order, decision="approve", reasoning="loyal customer")
    assert decided["status"] == "executed", decided.get("rationale")
    view = _run(client, "INT-161", order_id=order)
    assert view["status"] == "executed", view
    out = _run(client, "INT-162", order_id=order, iccid="8991000000000088888")
    assert out["status"] == "executed", out
    assert out["result"]["journey"]["stage"] == "activation"  # postpaid: credit, no advance
    out = _run(client, "INT-164", order_id=order)
    assert out["status"] == "executed", out
    j = out["result"]["journey"]
    assert j["stage"] == "complete" and {s["key"]: s["status"] for s in j["stages"]}["shipping"] == "skipped"


def test_a_fixed_line_order_goes_to_presales_then_reserves_and_activates(client):
    _setup(client)  # the out-of-the-box fulfilment plans: B2C fixed line - postpaid runs it
    party = _run(client, "INT-41", name="Fibre Journey")["result"]["party_id"]
    order = _run(client, "INT-104", party_id=party, products=["Home Fiber 100"], order_channel="web")["result"]["order_id"]
    assert _run(client, "INT-160", order_id=order, payment_type="postpaid")["status"] == "executed"
    # the order-level check - never Presales in a consumer order's journey (whatever the map's Presales switch says)
    feasible = _run(client, "INT-161", order_id=order, installation_address="4 Park Street, Kolkata")
    assert feasible["status"] == "executed" and not feasible["result"].get("presales"), feasible.get("rationale")
    assert feasible["result"]["feasibility"] == "passed" and feasible["result"]["journey"]["stage"] == "reserve"
    assert feasible["next_actions"][0]["code"] == "INT-162"
    out = _run(client, "INT-162", order_id=order)
    assert out["status"] == "executed" and out["result"]["journey"]["stage"] == "activation", out
    out = _run(client, "INT-164", order_id=order)
    assert out["status"] == "executed", out.get("rationale")
    assert "fixed" in out["result"]["fulfillment_pattern"].lower() and out["result"]["journey"]["stage"] == "complete"


def _form(client, code, **entities):
    return client.post("/api/intents/prepare", json={"intent_type": code, "entities": entities}).json()


def test_a_fixed_line_journey_carries_its_site_and_product_never_asks_for_a_number_and_shows_the_network(client):
    from tests.test_inventory import sample

    _setup(client)
    sample(client)  # the recorded network: BLR-EX-01 serves Koramangala
    set_b2c_options(client, presales_check="off")
    site = "22, 5th Block, Koramangala, Bangalore 560034"  # the street cabinet's area - the splitter a home fibre line needs
    party = _run(client, "INT-41", name="Fibre Carry")["result"]["party_id"]
    order = _run(client, "INT-104", party_id=party, products=["Home Fiber 100"], installation_address=site)["result"]["order_id"]

    configure = {f["key"]: f for f in _form(client, "INT-160", order_id=order)["fields"]}
    assert "sim_type" not in configure and configure["offering_name"]["value"] == "Home Fiber 100"  # the product chosen, carried
    assert _run(client, "INT-160", order_id=order, payment_type="postpaid")["status"] == "executed"
    feas_form = {f["key"]: f for f in _form(client, "INT-161", order_id=order)["fields"]}
    assert feas_form["installation_address"]["value"] == site and feas_form["installation_address"]["origin"] == "linked"

    passed = _run(client, "INT-161", order_id=order)  # the site carried from the order
    assert passed["status"] == "executed", passed.get("rationale")
    network = passed["result"]["network"]
    assert network["location"] == "BLR-CAB-17" and network["feasible"] and network["checks"], network  # the street cabinet
    assert all(c["candidate"] for c in network["checks"] if c["kept"])  # what the reservation will take, shown now
    assert "served from BLR-CAB-17" in passed["result"]["note"] and passed["next_actions"][0]["code"] == "INT-162"
    shown = client.get(f"/api/order-management/orders/{order}/network").json()
    assert shown["address"] == site and shown["stage"] == "reserve" and shown["holds"] == []

    reserve_form = {f["key"] for f in _form(client, "INT-162", order_id=order)["fields"]}
    assert not {"msisdn", "iccid"} & reserve_form  # a fixed line never picks a number or a SIM
    held = _run(client, "INT-162", order_id=order)
    assert held["status"] == "executed", held.get("rationale")
    types = {r["type_code"] if "type_code" in r else r.get("type") for r in held["result"]["reserved"]["resources"]}
    assert {"port", "ont"} <= types, held["result"]["reserved"]
    after = client.get(f"/api/order-management/orders/{order}/network").json()
    assert {h["type_code"] for h in after["holds"]} >= {"port", "ont"}


def test_a_5g_home_broadband_takes_radio_capacity_sim_and_router_never_fibre(client):
    """A 5G / 4G fixed-wireless product: served from the radio site covering the address (not the exchange), and it takes
    radio capacity, a data SIM and a 5G router from the inventory - never a port, splitter or ONT."""
    from app.orchestration import fulfillment_engine
    from tests.test_b2c_direct_order import _launch
    from tests.test_inventory import sample

    _setup(client)
    sample(client)  # BLR-EX-01 (fibre) and BLR-RS-01 (5G cell site) both cover Koramangala
    _launch(client, "Vi 5G Home Broadband", "B2C", price=1300)
    db = client.TestSessionLocal()
    try:
        assert fulfillment_engine.service_type_for(db, 1, ["Vi 5G Home Broadband"]) == "fixed_wireless"
        assert fulfillment_engine.service_type_for(db, 1, ["Home Fiber 100"]) == "fixed"
    finally:
        db.close()
    site = "22, 5th Block, Koramangala, Bangalore 560034"
    party = _run(client, "INT-41", name="Five G Home")["result"]["party_id"]
    raised = _run(client, "INT-104", party_id=party, products=["Vi 5G Home Broadband"], installation_address=site)
    order = raised["result"]["order_id"]
    assert raised["result"]["journey"]["service_type"] == "fixed_wireless"
    assert _run(client, "INT-160", order_id=order, payment_type="postpaid")["status"] == "executed"
    reserve_form = {f["key"] for f in _form(client, "INT-162", order_id=order)["fields"]}
    assert not {"msisdn", "iccid"} & reserve_form  # the router's data SIM comes with the reservation - not a mobile line pick

    passed = _run(client, "INT-161", order_id=order)
    assert passed["status"] == "executed", passed.get("rationale")
    network = passed["result"]["network"]
    assert network["location"] == "BLR-RS-01", network  # the radio site, not the exchange or the cabinet
    types = {c["resource_type"] for c in network["checks"]}
    assert {"radio_capacity", "sim", "fwa_cpe"} <= types and not types & {"port", "splitter_port", "ont", "vlan"}, types
    held = _run(client, "INT-162", order_id=order)
    assert held["status"] == "executed", held.get("rationale")
    taken = {r.get("type_code") or r.get("type") for r in held["result"]["reserved"]["resources"]}
    assert {"radio_capacity", "sim", "fwa_cpe"} <= taken and not taken & {"port", "splitter_port", "ont"}, taken
    out = _run(client, "INT-164", order_id=order)
    assert out["status"] == "executed", out.get("rationale")
    assert out["result"]["fulfillment_pattern"] == "B2C 5G/4G fixed wireless - postpaid"


def test_with_no_fulfilment_pattern_order_control_starts_the_classic_chain(client):
    from test_sales_to_order import classic_fulfillment

    classic_fulfillment(client)
    _setup(client)
    set_b2c_options(client, presales_check="off")
    party = _run(client, "INT-41", name="Classic Chain")["result"]["party_id"]
    order = _run(client, "INT-104", party_id=party, products=["Home Fiber 100"])["result"]["order_id"]
    _run(client, "INT-160", order_id=order)
    assert _run(client, "INT-161", order_id=order, installation_address="9 Lake Road, Pune")["status"] == "executed"
    _run(client, "INT-162", order_id=order)
    out = _run(client, "INT-164", order_id=order)
    assert out["status"] == "executed" and out["result"]["fulfillment_pattern"] is None, out.get("rationale")
    assert out["next_actions"][0]["code"] == "INT-25"


def test_one_step_is_still_there(client):
    _setup(client)
    set_b2c_options(client, order_journey="one_step", presales_check="off")
    party = _run(client, "INT-41", name="One Stepper")["result"]["party_id"]
    r = _run(client, "INT-104", party_id=party, products=["Home Fiber 100"], installation_address="1 Road")["result"]
    assert "journey" not in r and r["feasibility"] == "passed"
