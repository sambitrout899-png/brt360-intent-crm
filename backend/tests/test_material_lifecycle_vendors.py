"""Material Management, advanced: the material's lifecycle (phase out -> its successor is used and bought; end of life;
obsolete only when none is left), each unit's life (vendor, warranty, history, faulty -> RMA -> replaced; refurbished;
disposed of), vendors as trading partners (price list, purchase orders through the Integration Hub to the simulated vendor,
acknowledgement, shipment notice with serials -> goods receipt, invoice -> three-way match -> posted to the ERP), and the
vendor scorecard."""

from app.crm_core import material_lifecycle, material_orders, material_service as mm
from app.models.integration_hub import HubMessage
from app.models.materials import MmSerial
from test_material_management import _license
from test_standard_fulfillment_plans import _order

M = "/api/materials"


def _ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


def test_phase_out_hands_orders_to_the_successor_and_stops_buying(client):
    _license(client)
    client.post(f"{M}/setup/starter", json={"with_stock": False})
    items = {m["code"]: m for m in client.get(f"{M}/items").json()}
    old = items["RTR-WIFI6"]
    _ok(client.post(f"{M}/items", json={"code": "RTR-WIFI7", "name": "Wi-Fi 7 home router", "category": "cpe", "serialised": True,
                                         "standard_cost": 2600, "warranty_months": 24}), 201)
    # end of life needs a successor; draft/active are where a material starts
    assert "successor" in client.post(f"{M}/items/{old['id']}/lifecycle", json={"state": "end_of_life"}).json()["detail"]
    out = _ok(client.post(f"{M}/items/{old['id']}/lifecycle", json={"state": "phase_out", "successor": "RTR-WIFI7", "end_of_sale": "2027-03-31"}))
    assert out["lifecycle"] == "phase_out" and out["successor"] == "RTR-WIFI7"
    # no longer bought - the requisition names the successor
    refused = client.post(f"{M}/purchase-orders", json={"material": "RTR-WIFI6", "quantity": 5})
    assert refused.status_code == 400 and "RTR-WIFI7" in refused.json()["detail"]
    # with none of it free, an order gets the successor
    with client.TestSessionLocal() as db:
        order = _order(db, "Fiber500", "B2B", name="Successor Co")
        need = {l["material"]: l for l in material_orders.requirements(db, 1, order)["lines"]}
        assert "RTR-WIFI7" in need and "RTR-WIFI6" not in need and "replaces RTR-WIFI6" in need["RTR-WIFI7"]["sources"][0]
        db.rollback()
    # obsolete only once none is left (none here) - and then it is inactive
    _ok(client.post(f"{M}/items/{old['id']}/lifecycle", json={"state": "end_of_life"}))
    assert _ok(client.post(f"{M}/items/{old['id']}/lifecycle", json={"state": "obsolete"}))["active"] is False
    assert "can go to" in client.post(f"{M}/items/{old['id']}/lifecycle", json={"state": "active"}).json()["detail"]
    lc = _ok(client.get(f"{M}/lifecycle"))
    assert lc["materials"]["obsolete"] == 1


def test_a_vendor_system_to_system_from_order_to_posted_invoice(client):
    _license(client)
    client.post(f"{M}/setup/starter", json={"with_stock": False})
    _ok(client.post(f"{M}/setup/connect-vendor-simulator"))
    v = _ok(client.post(f"{M}/vendors", json={"name": "Optilink Devices", "gstin": "29AABCO1234D1Z5", "integration": "api", "lead_time_days": 6,
                                              "email": "orders@optilink.in"}), 201)
    assert client.post(f"{M}/vendors", json={"name": "Bad GST", "gstin": "12345"}).status_code == 400
    offer = _ok(client.post(f"{M}/vendor-items", json={"vendor": "Optilink Devices", "material": "ONT-GPON", "vendor_part_no": "OPT-ONT-4G",
                                                       "unit_price": 2250, "lead_time_days": 5, "preferred": True}), 201)
    assert offer["preferred"]
    _ok(client.post(f"{M}/purchase-orders", json={"material": "ONT-GPON", "quantity": 3, "vendor": "Optilink Devices"}))
    po = next(p for p in client.get(f"{M}/purchase-orders").json() if p["vendor"] == "Optilink Devices")
    assert po["lines"][0]["unit_cost"] == 2250  # bought at the vendor's price-list price
    # ordered -> sent through the Integration Hub and acknowledged by the vendor's system
    ordered = _ok(client.post(f"{M}/purchase-orders/{po['id']}/decide", json={"action": "order"}))
    assert ordered["status"] == "ordered"
    po = client.get(f"{M}/purchase-orders/{po['id']}").json()
    assert po["channel"] == "api" and po["vendor_ref"].startswith("SO-") and po["promised_date"]
    assert [d["kind"] for d in po["documents"]] == ["po", "ack"]
    # where is it: a shipment notice with serial numbers, and an invoice
    synced = _ok(client.post(f"{M}/purchase-orders/{po['id']}/sync"))
    kinds = sorted(d["kind"] for d in synced["new_documents"])
    assert kinds == ["asn", "invoice"]
    assert _ok(client.post(f"{M}/purchase-orders/{po['id']}/sync"))["new_documents"] == []  # each document once
    asn = next(d for d in synced["new_documents"] if d["kind"] == "asn")
    assert len(asn["lines"][0]["serials"]) == 3
    # goods in from the ASN - its serials, no typing - then the invoice matches and is posted to the ERP
    got = _ok(client.post(f"{M}/vendor-docs/{asn['id']}/receive"))
    assert got["purchase_order"]["status"] == "received"
    po = client.get(f"{M}/purchase-orders/{po['id']}").json()
    assert po["invoice_status"] == "posted" and po["erp_ref"]
    with client.TestSessionLocal() as db:
        unit = db.query(MmSerial).filter(MmSerial.serial == asn["lines"][0]["serials"][0]).one()
        assert unit.vendor_id == v["id"] and unit.purchase_order_id == po["id"] and unit.warranty_until is not None
        assert db.query(HubMessage).filter(HubMessage.source.like(f"PO {po['number']}%")).count() >= 3
    card = next(s for s in _ok(client.get(f"{M}/vendor-scorecard")) if s["vendor"] == "Optilink Devices")
    assert card["orders"] == 1 and card["fill_rate_pct"] == 100.0 and card["invoice_match_pct"] == 100.0 and card["rating"] is not None


def test_a_manual_vendor_and_an_invoice_that_does_not_match(client):
    _license(client)
    client.post(f"{M}/setup/starter", json={"with_stock": False})
    _ok(client.post(f"{M}/purchase-orders", json={"material": "SPL-1X8", "quantity": 4}))
    po = client.get(f"{M}/purchase-orders").json()[0]
    _ok(client.post(f"{M}/purchase-orders/{po['id']}/decide", json={"action": "order"}))
    po = client.get(f"{M}/purchase-orders/{po['id']}").json()
    assert po["documents"][0]["status"] == "recorded"  # to send by e-mail / by hand
    ack = _ok(client.post(f"{M}/purchase-orders/{po['id']}/acknowledge", json={"vendor_ref": "DS-7781", "promised_date": "2027-01-15"}))
    assert ack["vendor_ref"] == "DS-7781" and str(ack["promised_date"]) == "2027-01-15"
    _ok(client.post(f"{M}/purchase-orders/{po['id']}/receive", json={"lines": []}))
    # an invoice at a higher price than ordered is held with why
    inv = _ok(client.post(f"{M}/vendor-docs", json={"kind": "invoice", "purchase_order": po["number"], "number": "DS-INV-1", "amount": 4000,
                                                     "lines": [{"line": 10, "materialCode": "SPL-1X8", "quantity": 4, "unitPrice": 1000}]}), 201)
    assert inv["status"] == "mismatch" and "ordered at" in inv["note"]
    assert client.post(f"{M}/vendor-docs", json={"kind": "invoice", "purchase_order": po["number"], "number": "DS-INV-1"}).status_code == 400


def test_a_faulty_unit_goes_back_to_the_vendor_and_comes_back_replaced_and_its_history_shows_it(client):
    _license(client)
    client.post(f"{M}/setup/starter", json={"with_stock": False})
    _ok(client.post(f"{M}/setup/connect-vendor-simulator"))
    _ok(client.patch(f"{M}/vendors/1", json={"integration": "api"}))
    _ok(client.post(f"{M}/stock/receive", json={"material": "ONT-GPON", "location": "WH-CENTRAL", "quantity": 3, "serials": "U-1 U-2 U-3"}))
    unit = _ok(client.get(f"{M}/units/U-2"))
    assert unit["status"] == "in_stock" and unit["warranty"] == "active" and unit["history"][0]["event"] == "receipt"
    # found faulty -> blocked; a warranty RMA through the vendor's system -> authorised -> shipped -> replaced
    assert _ok(client.post(f"{M}/units/U-2/faulty", json={"note": "no PON light"}))["status"] == "blocked"
    rma = _ok(client.post(f"{M}/rmas", json={"material": "ONT-GPON", "location": "WH-CENTRAL", "serials": "U-2", "reason": "warranty"}), 201)
    assert rma["status"] == "authorised" and rma["vendor_rma"].startswith("VRMA-")
    assert _ok(client.post(f"{M}/rmas/{rma['id']}/ship", json={"awb": "1234567890"}))["status"] == "shipped"
    assert "replacement serial" in client.post(f"{M}/rmas/{rma['id']}/replace", json={}).json()["detail"]
    done = _ok(client.post(f"{M}/rmas/{rma['id']}/replace", json={"serials": "U-2R"}))
    assert done["status"] == "replaced" and done["replacement_serials"] == ["U-2R"]
    history = [h["event"] for h in _ok(client.get(f"{M}/units/U-2"))["history"]]
    assert history[:1] == ["receipt"] and {"faulty", "rma_requested", "rma_shipped", "replaced_by_vendor"} <= set(history)
    assert _ok(client.get(f"{M}/units/U-2R"))["status"] == "in_stock"
    # another faulty one: refurbished back to stock; a third disposed of with its e-waste certificate
    _ok(client.post(f"{M}/units/U-3/faulty", json={}))
    back = _ok(client.post(f"{M}/units/U-3/refurbish", json={"note": "firmware reflashed"}))
    assert back["status"] == "in_stock" and back["condition"] == "refurbished" and back["refurbished_count"] == 1
    _ok(client.post(f"{M}/units/U-1/faulty", json={}))
    gone = _ok(client.post(f"{M}/units/U-1/dispose", json={"certificate": "EWASTE-2026-118"}))
    assert gone["status"] == "scrapped"
    with client.TestSessionLocal() as db:
        ont = mm.material(db, 1, "ONT-GPON")
        t = mm.totals_of(db, 1, ont.id)
        assert t["on_hand"] == 2 and t["blocked"] == 0  # U-2R and U-3 good; U-2 with the vendor, U-1 scrapped
        assert material_lifecycle.overview(db, 1)["rmas"] == {"replaced": 1}
