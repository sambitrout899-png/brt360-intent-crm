"""An NMS scan of the radio network loads as it is (cell_site, cell_site_router, antenna, eNodeB / gNodeB, radio_unit,
radio_cell, mw_radio, microwave_link; radio_coverage; cell sites under exchanges) - and 5G / 4G coverage follows what is
on air: a site serves 5G only with a live NR cell, 4G only with a live LTE cell; a site whose router is down serves
nothing; a cell whose sector radio is down is off air. Capacity comes from the live cells; routers and SIMs from stock."""

import json
from pathlib import Path

from app.crm_core import inventory_service as inv

STOCK = Path(__file__).resolve().parents[2] / "deploy" / "inventory" / "blr_fwa_stock_load.json"
SCAN_FILE = STOCK.with_name("blr_nms_scan_load.json")


def _site(ident, name, parent, coverage, router_status="up", enb=None, gnb=None):
    """A cell site as the NMS reports it (entries copied from the BLR scan)."""
    out = [{"type": "cell_site", "identifier": ident, "name": name, "parent": parent,
            "attributes": {"radio_coverage": coverage, "address": f"{name}, Bangalore", "site_type": "Rooftop", "backhaul": "Fibre",
                           "latitude": 12.93878, "longitude": 77.61519, "tower_height_m": 0}},
           {"type": "cell_site_router", "identifier": f"{ident}-CSR-01", "parent": ident, "vendor": "Cisco", "model": "NCS 540",
            "attributes": {"management_ip": "10.253.1.1", "software": "IOS-XR 7.9.2"}, "oper_status": router_status},
           {"type": "antenna", "identifier": f"{ident}-ANT-A", "parent": ident, "vendor": "CommScope", "attributes": {"sector": "A", "azimuth": 0}}]
    for kind, spec in (("enodeb", enb), ("gnodeb", gnb)):
        if not spec:
            continue
        station = f"{ident}-{'ENB' if kind == 'enodeb' else 'GNB'}-01"
        out.append({"type": kind, "identifier": station, "parent": ident, "vendor": "Ericsson", "model": "Baseband 6630",
                    "attributes": {"tac": 3101, "management_ip": "10.252.1.5"}, "oper_status": spec.get("status", "up")})
        for sector, (band, tech, bw, unit_status, cell_status) in spec["sectors"].items():
            out.append({"type": "radio_unit", "identifier": f"{station}-RU-{sector}", "parent": station,
                        "attributes": {"band": band, "sector": sector, "power_w": 80}, "oper_status": unit_status})
            out.append({"type": "radio_cell", "identifier": f"{ident}-{'N78' if tech == 'NR' else 'L3'}-{sector}", "parent": station,
                        "attributes": {"technology": tech, "band": band, "cell_id": 1, "pci": 1, "tac": 3101, "arfcn": 1, "bandwidth_mhz": bw},
                        "oper_status": cell_status})
    return out


SCAN = {"source": "nms-scan", "full_scan_of": "BLR", "items": [
    {"type": "region", "identifier": "BLR", "name": "Bangalore", "attributes": {"coverage": "bangalore, bengaluru"}},
    {"type": "exchange", "identifier": "BLR-EX-01", "name": "Bangalore Koramangala exchange", "parent": "BLR",
     "attributes": {"coverage": "koramangala, hsr layout, btm layout, 560034, 560102", "address": "80 Feet Road, Koramangala"}},
    {"type": "exchange", "identifier": "BLR-EX-02", "name": "Bangalore Indiranagar exchange", "parent": "BLR",
     "attributes": {"coverage": "indiranagar, domlur, hal 2nd stage, 560038, 560071"}},
    {"type": "exchange", "identifier": "BLR-EX-04", "name": "Bangalore Electronic City exchange", "parent": "BLR",
     "attributes": {"coverage": "electronic city, hosur road, bommanahalli, 560100, 560068"}},
    {"type": "exchange", "identifier": "BLR-EX-08", "name": "Bangalore Marathahalli exchange", "parent": "BLR",
     "attributes": {"coverage": "marathahalli, bellandur, sarjapur road, 560037, 560103, 560035"}},
    *_site("BLR-CS-KOR-01", "Forum Mall rooftop cell site", "BLR-EX-01", "koramangala 7th block",
           enb={"sectors": {"A": ("B3 1800", "LTE", 20, "up", "up")}}, gnb={"sectors": {"A": ("n78 3500", "NR", 100, "up", "up")}}),
    # 4G only - no gNodeB
    *_site("BLR-CS-IND-03", "HAL old airport road cell site", "BLR-EX-02", "hal, murugeshpalya",
           enb={"sectors": {"A": ("B3 1800 / B40 2300", "LTE", 20, "up", "up")}}),
    # the whole site down
    *_site("BLR-CS-MRT-02", "Ecospace Bellandur cell site", "BLR-EX-08", "bellandur", router_status="down",
           enb={"status": "down", "sectors": {"A": ("B3 1800", "LTE", 20, "down", "down")}},
           gnb={"status": "down", "sectors": {"A": ("n78 3500", "NR", 100, "down", "down")}}),
    # its 5G radio down while the cell still reports up (as in the scan): off air
    *_site("BLR-CS-ELC-02", "Neeladri nagar cell site", "BLR-EX-04", "electronic city phase 2",
           enb={"sectors": {"C": ("B3 1800 / B40 2300", "LTE", 20, "up", "up")}}, gnb={"sectors": {"C": ("n78 3500", "NR", 100, "down", "up")}}),
    {"type": "mw_radio", "identifier": "BLR-EX-01-MW-HUB", "name": "Koramangala microwave hub", "parent": "BLR-EX-01", "vendor": "Huawei",
     "model": "OptiX RTN 380H", "attributes": {"band": "80 GHz (E-band)", "capacity_mbps": 10000, "far_end": "BLR-CS-KOR-03"}, "oper_status": "up"},
    {"type": "microwave_link", "identifier": "MWL-KOR-03", "name": "Madiwala lake - Koramangala exchange hop", "parent": "BLR-EX-01-MW-HUB",
     "attributes": {"a_end": "BLR-CS-KOR-03-MW-01", "z_end": "BLR-EX-01-MW-HUB", "capacity_mbps": 10000, "distance_km": 1.86}, "oper_status": "up"},
]}


def _load(client, payload):
    dry = client.post("/api/inventory/reconcile", json=payload)
    assert dry.status_code == 200, dry.text
    rejected = [d for d in dry.json()["details"] if d["result"] == "rejected"]
    assert not rejected, rejected
    done = client.post("/api/inventory/reconcile", json={**payload, "apply": True})
    assert done.status_code == 200 and done.json()["summary"]["rejected"] == 0, done.text
    return done.json()


def test_the_nms_scan_loads_as_it_is_and_5g_follows_what_is_on_air(client):
    _load(client, SCAN)
    _load(client, json.loads(STOCK.read_text(encoding="utf-8")))
    db = client.TestSessionLocal()
    try:
        five_g = lambda a: getattr(inv.serving_location(db, 1, a, "wireless:NR"), "identifier", None)  # noqa: E731
        four_g = lambda a: getattr(inv.serving_location(db, 1, a, "wireless:LTE"), "identifier", None)  # noqa: E731
        assert five_g("12, Koramangala 7th Block, Bangalore") == "BLR-CS-KOR-01"
        assert four_g("12, Koramangala 7th Block, Bangalore") == "BLR-CS-KOR-01"
        assert five_g("3, HAL, Bangalore") is None and four_g("3, HAL, Bangalore") == "BLR-CS-IND-03"  # 4G-only site
        assert five_g("Bellandur, Bangalore") is None and four_g("Bellandur, Bangalore") is None  # the site is down
        assert five_g("Electronic City Phase 2") is None and four_g("Electronic City Phase 2") == "BLR-CS-ELC-02"  # its 5G radio is down
        assert inv.serving_location(db, 1, "12, Koramangala 7th Block", "wired").identifier == "BLR-EX-01"  # fibre never from a cell site
        assert inv.technology_for("fixed_wireless", ["Vi 4G Home Broadband"]) == "wireless:LTE"
        assert inv.technology_for("fixed_wireless", ["Vi 5G Home Broadband"]) == "wireless:NR"
        # capacity from the live cells: n78 100 MHz x 2 + B3 20 MHz x 1
        pool = inv.ensure_radio_capacity(db, 1, inv.serving_location(db, 1, "Koramangala 7th Block", "wireless:NR"))
        assert pool is not None and int(pool.range_end) == 220
        db.rollback()
    finally:
        db.close()


def test_the_full_blr_scan_loads_clean_and_5g_is_where_nr_is_on_air(client):
    """deploy/inventory/blr_nms_scan_load.json - the operator's whole BLR scan (593 items)."""
    _load(client, json.loads(SCAN_FILE.read_text(encoding="utf-8")))
    db = client.TestSessionLocal()
    try:
        five_g = lambda a: getattr(inv.serving_location(db, 1, a, "wireless:NR"), "identifier", None)  # noqa: E731
        four_g = lambda a: getattr(inv.serving_location(db, 1, a, "wireless:LTE"), "identifier", None)  # noqa: E731
        assert five_g("1, MG Road, Bangalore") == "BLR-CS-CBD-02"  # mmWave small cell, 5G only
        assert four_g("1, MG Road, Bangalore") is None
        for place in ("Banashankari", "Sarjapur Road", "HAL"):  # 4G-only sites
            assert five_g(f"1, {place}, Bangalore") is None and four_g(f"1, {place}, Bangalore"), place
        assert five_g("Bellandur") is None and four_g("Bellandur") is None  # whole site down
        site = inv.resolve_item(db, 1, "BLR-CS-ELC-02")
        assert "BLR-CS-ELC-02-N78-C" not in [c.identifier for c in inv.live_cells(db, site, "NR")]  # its radio is down
        db.rollback()
    finally:
        db.close()


def test_a_cell_site_type_made_before_the_release_still_serves_5g_and_refusals_say_why(client):
    from app.models.inventory import InvItemType

    db = client.TestSessionLocal()
    try:
        # as on a tenant that added the type by hand before this release: no parent, only under a region, no radio_coverage
        db.add(InvItemType(tenant_id=1, code="cell_site", name="Cell site", kind="location", parent_code="", contained_in="region",
                           attributes_json="[]", builtin=False))
        db.commit()
        nr = "wireless:NR"
        assert "load the radio network" in inv.radio_gap(db, 1, "Koramangala 7th Block", nr)
    finally:
        db.close()
    _load(client, SCAN)  # its cell sites sit under exchanges - allowed once the release adds that
    db = client.TestSessionLocal()
    try:
        t = inv.type_by_code(db, 1, "cell_site")
        assert t.parent_code == "radio_site" and "exchange" in t.contained_in
        assert inv.serving_location(db, 1, "12, Koramangala 7th Block, Bangalore", "wireless:NR").identifier == "BLR-CS-KOR-01"
        assert "BLR-CS-IND-03 covers it but has no live 5G cell" in inv.radio_gap(db, 1, "3, HAL, Bangalore", "wireless:NR")
        gap = inv.radio_gap(db, 1, "12, 5th Block, Koramangala, Bangalore", "wireless:NR")
        assert "lists this area" in gap and "BLR-CS-KOR-01: koramangala 7th block" in gap, gap
        db.rollback()
    finally:
        db.close()


def test_a_5g_home_broadband_order_reserves_capacity_router_and_sim_at_the_cell_site(client):
    from tests.test_b2c_direct_order import _launch, _run, _setup

    _setup(client)
    _load(client, SCAN)
    _load(client, json.loads(STOCK.read_text(encoding="utf-8")))
    _launch(client, "Vi 5G Home Broadband", "B2C", price=1300)
    party = _run(client, "INT-41", name="Forum Five G")["result"]["party_id"]
    order = _run(client, "INT-104", party_id=party, products=["Vi 5G Home Broadband"], installation_address="12, Koramangala 7th Block, Bangalore")
    order = order["result"]["order_id"]
    assert _run(client, "INT-160", order_id=order, payment_type="postpaid")["status"] == "executed"
    feas = _run(client, "INT-161", order_id=order)
    assert feas["status"] == "executed", feas.get("rationale")
    assert feas["result"]["network"]["location"] == "BLR-CS-KOR-01"
    held = _run(client, "INT-162", order_id=order)
    assert held["status"] == "executed", held.get("rationale")
    got = {r.get("type_code") or r.get("type"): r.get("identifier") for r in held["result"]["reserved"]["resources"]}
    assert got["radio_capacity"].startswith("BLR-CS-KOR-01-FWA-") and got["fwa_cpe"].startswith("FWA") and got["sim"].startswith("8991"), got

    # technician installation chosen in the configuration: activation books the visit and the order waits for the engineer
    from app.models.assurance import WorkOrder
    from app.models.orders import Order
    from app.models.product_config import OrderItemConfig

    with client.TestSessionLocal() as db:
        row = db.query(OrderItemConfig).filter(OrderItemConfig.order_item_id == db.get(Order, order).items[0].id).first()
        tech = json.loads(row.technical_attributes_json or "{}")
        row.technical_attributes_json = json.dumps({**tech, "Installation": "Technician visit"})
        db.commit()
    done = _run(client, "INT-164", order_id=order)
    assert done["status"] == "executed", done.get("rationale")
    assert "installation work order" in done["result"]["note"], done["result"]["note"]
    with client.TestSessionLocal() as db:
        assert db.query(WorkOrder).filter(WorkOrder.order_id == order).count() == 1
        assert db.get(Order, order).status.value != "completed"

    # an address only the 4G-only site covers: not feasible for 5G
    other = _run(client, "INT-104", party_id=party, products=["Vi 5G Home Broadband"], installation_address="3, HAL, Bangalore")["result"]["order_id"]
    _run(client, "INT-160", order_id=other, payment_type="postpaid")
    refused = _run(client, "INT-161", order_id=other)
    assert refused["status"] != "executed" and "no live 5g cell" in refused["rationale"].lower(), refused.get("rationale")
