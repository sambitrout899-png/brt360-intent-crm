"""BRT 360's network (Inventory) and Service Management work as one: equipment going down - set by hand or reported by an
NMS discovery scan - raises the alarm and the outage by itself (top-down: one outage, the right root), coming back
clears it. With an external inventory instead (nothing held in BRT 360), an alarm on its equipment still raises the
outage and finds the customers - asked of the external inventory (simulated OSS / Integration Hub), else from the
customers' own service records."""

from tests.test_service_ops import network, outage

from app.crm_core import inventory_service as inv, svcops_service as ops
from app.models.accounts import ServiceAccount
from app.models.crm import Party, PartyProfile
from app.models.fulfillment import Asset
from app.models.integration_hub import HubMessage
from app.models.orders import BillingAccount
from app.models.svcops import SoOutage
from app.models.tenant import Tenant

OLT = "BLR-EX-01-OLT-01"


def _open(db):
    return db.query(SoOutage).filter(SoOutage.status.notin_(("resolved", "completed", "cancelled"))).all()


def test_equipment_going_down_in_inventory_raises_and_clears_the_outage(client):
    w = network(client)
    db = client.TestSessionLocal()
    try:
        inv.set_oper_status(db, w["tenant_id"], inv.resolve_item(db, w["tenant_id"], OLT), "down", source="manual")
        db.commit()
        [o] = _open(db)
        number = o.number
        assert o.source == "monitoring" and o.customers == 3
    finally:
        db.close()
    detail = outage(client, number)
    assert detail["events"][0]["source"] == "inventory:manual" and detail["tickets"] >= 4
    db = client.TestSessionLocal()
    try:
        inv.set_oper_status(db, w["tenant_id"], inv.resolve_item(db, w["tenant_id"], OLT), "up", source="manual")
        db.commit()
    finally:
        db.close()
    assert outage(client, number)["status"] == "monitoring"
    # switched off: nothing is raised
    db = client.TestSessionLocal()
    try:
        ops.save_settings(db, w["tenant_id"], {"watch_inventory": False})
        inv.set_oper_status(db, w["tenant_id"], inv.resolve_item(db, w["tenant_id"], "BLR-EX-02"), "down", source="manual")
        db.commit()
        assert len(_open(db)) == 1  # only the first one, still monitoring
    finally:
        db.close()


def test_a_discovery_scan_raises_one_outage_with_the_right_root(client):
    w = network(client)
    scan = {"source": "nms-scan", "items": [{"type": "port", "identifier": f"{OLT}/1/1", "oper_status": "down"},
                                            {"type": "port", "identifier": f"{OLT}/1/2", "oper_status": "down"},
                                            {"type": "olt", "identifier": OLT, "oper_status": "down"},
                                            {"type": "exchange", "identifier": "BLR-EX-01", "oper_status": "down"}]}
    db = client.TestSessionLocal()
    try:
        rehearsal = inv.reconcile(db, w["tenant_id"], scan, dry_run=True)
        db.commit()
        assert rehearsal["alarms"] == [] and _open(db) == []  # a dry run raises nothing
        done = inv.reconcile(db, w["tenant_id"], scan, dry_run=False)
        db.commit()
        actions = [a["action"] for a in done["alarms"]]
        assert actions[0] == "raised" and set(actions[1:]) <= {"correlated", "duplicate"}
        [o] = _open(db)
        root = db.get(inv.InvItem, o.root_item_id)
        assert root.identifier == "BLR-EX-01" and o.customers == 3
    finally:
        db.close()


def _external_world(client):
    """No equipment in BRT 360 Inventory; a customer whose installed service names the external OLT it runs on."""
    db = client.TestSessionLocal()
    try:
        tid = db.query(Tenant).first().id
        party = Party(tenant_id=tid, name="Zed Logistics", party_type="organization", email="noc@zed.example", phone="9876501111")
        db.add(party)
        db.flush()
        db.add(PartyProfile(party_id=party.id, segment="B2B", account_status="account"))
        ba = BillingAccount(tenant_id=tid, party_id=party.id)
        db.add(ba)
        db.flush()
        sa = ServiceAccount(tenant_id=tid, party_id=party.id, billing_account_id=ba.id, name="Zed HQ")
        db.add(sa)
        db.flush()
        db.add(Asset(tenant_id=tid, service_account_id=sa.id, asset_type="connection", identifier="CKT-ZED-001", inventory_system_ref="OSS-SVC-77",
                     attributes="Access node: EXT-OLT-9; port 1/1/4"))
        ops.save_settings(db, tid, {"use_ai": False, "quiet_start": "00:00", "quiet_end": "00:00"})
        db.commit()
        return tid, party.id
    finally:
        db.close()


def test_an_external_inventory_finds_the_customers_of_its_equipment(client):
    tid, party_id = _external_world(client)
    assert client.get("/api/service-ops/network/source").json()["source"] == "external"
    looked = client.post("/api/service-ops/network/test-lookup", json={"node": "EXT-OLT-9"}).json()
    assert looked["found_in"] == "external inventory" and looked["customers"] == ["Zed Logistics"]
    r = client.post("/api/service-ops/events", json={"node": "EXT-OLT-9", "severity": "critical", "event_type": "node_down", "source": "ext-nms"})
    assert r.status_code == 200, r.text
    assert r.json()["action"] == "raised"
    o = outage(client, r.json()["outage_number"])
    [c] = o["customers_list"]
    assert c["party_id"] == party_id and c["how"] == "external" and c["ticket_id"]
    assert o["impact"]["external_nodes"] == ["EXT-OLT-9"] and o["impact"]["source"] == "external"
    db = client.TestSessionLocal()
    try:  # the question to the (simulated) OSS is in the Integration Hub's log
        assert db.query(HubMessage).filter(HubMessage.source == "service-management:impact").count() >= 1
    finally:
        db.close()
    # the same equipment again joins the outage; its clear moves it to monitoring
    again = client.post("/api/service-ops/events", json={"node": "EXT-OLT-9", "severity": "major", "event_type": "link_down"}).json()
    assert again["action"] == "correlated" and again["outage_number"] == o["number"]


def test_without_an_inventory_to_ask_the_service_records_still_find_the_customer(client):
    tid, party_id = _external_world(client)
    db = client.TestSessionLocal()
    try:
        ops.save_settings(db, tid, {"external_inventory": {"mode": "hub", "operation": ""}})
        db.commit()
    finally:
        db.close()
    r = client.post("/api/service-ops/events", json={"node": "EXT-OLT-9", "severity": "critical", "event_type": "node_down"}).json()
    o = outage(client, r["outage_number"])
    assert [c["how"] for c in o["customers_list"]] == ["service record"]
    assert "no Integration Hub operation" in o["impact"]["external_note"]


def test_a_batch_from_an_nms_is_taken_top_down(client):
    network(client)
    r = client.post("/api/service-ops/events/batch", json={"source": "nms-poll", "events": [
        {"node": f"{OLT}/1/1", "status": "down"}, {"node": OLT, "status": "down"}, {"node": "BLR-EX-01", "status": "down"}]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["results"][0]["node"] == "BLR-EX-01" and body["results"][0]["action"] == "raised"
    assert body["counts"].get("raised") == 1
    cleared = client.post("/api/service-ops/events/batch", json={"events": [{"node": n, "status": "up"} for n in ("BLR-EX-01", OLT, f"{OLT}/1/1")]}).json()
    assert cleared["counts"].get("cleared", 0) >= 1
