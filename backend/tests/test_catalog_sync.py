"""Catalog sync (crm_core/catalog_sync.py, INT-173..175): connected billing / provisioning / orchestration / inventory
systems, field mapping with value maps, cross-references to their records, push of only what is new / changed /
retired, sync with every publication, reconciliation that links instead of duplicating, and BRT 360's own Inventory."""

from app.crm_core import catalog_sync

P = "/api/product-master"
S = f"{P}/sync"
API = "/api/integration"

BILLING = {"charge_code": "RC-SF300", "gl_code": "4100-Broadband Revenue", "tax_category": "telecom_services_standard",
           "revenue_type": "recurring_service", "billing_frequency": "monthly", "proration": "daily"}


def run(client, code, **entities):
    return client.post("/api/intents", json={"text": "", "structured": {"intent_type": code, "entities": entities}}).json()


def _launched(client, name="Sync Fiber 300", price=899):
    made = client.post(f"{P}/items", json={"name": name, "values": {"list_price": price, "segment": "B2C", "product_line": "broadband",
                                                                    "short_description": "300 Mbps fibre", "channels": ["online"]}})
    assert made.status_code == 201, made.text
    assert client.patch(f"{P}/items/{name}", json={"values": {**BILLING, "service_type": "FTTH broadband"}}).status_code == 200
    assert client.post(f"{P}/services/starter").status_code == 200
    assert client.post(f"{P}/items/{name}/services", json={"service": "Internet Access"}).status_code == 200
    for action in ("submit", "approve"):
        assert client.post(f"{P}/items/{name}/lifecycle", json={"action": action}).status_code == 200
    return made.json()


def _connect(client, **body):
    r = client.post(f"{S}/systems", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _traffic(client, code):
    systems = {s["code"]: s for s in client.get(f"{API}/simulated").json()}
    return client.get(f"{API}/messages", params={"connection_id": systems[code]["connection_id"], "limit": 500}).json()


def test_billing_gets_new_then_changed_products_mapped_and_cross_referenced(client):
    _launched(client)
    made = _connect(client, template="billing")
    assert made["created"] and made["system_code"] == "BILLING" and made["kind"] == "billing"

    # preview: the template's value map and renames applied, nothing saved
    pre = client.post(f"{S}/systems/BILLING/preview", json={}).json()
    row = next(r for r in pre["rows"] if r["name"] == "Sync Fiber 300")
    assert row["action"] == "create"
    doc = row["document"]
    assert doc["taxCode"] == "GST18" and doc["offerCode"].startswith("PO-")
    assert "productCode" not in doc and doc["sourceSystem"] == "BRT360" and doc["chargeCode"] == "RC-SF300"
    assert "taxCategory" in pre["fields"]["product"]
    assert client.get(S).json()["systems"][0]["pending"]["create"] >= 1

    before = len(_traffic(client, "stub_billing"))
    out = client.post(f"{S}/systems/BILLING/run", json={})
    assert out.status_code == 200, out.text
    body = out.json()
    assert body["status"] in ("completed", "partial") and body["created"] >= 1 and body["number"].startswith("SYN-")
    assert len(_traffic(client, "stub_billing")) == before + 1  # one bulk exchange, logged in the Integration Hub
    xrefs = client.get(f"{S}/xrefs", params={"system": "BILLING"}).json()
    mine = next(x for x in xrefs if x["name"] == "Sync Fiber 300")
    assert mine["external_id"].startswith("CO-") and mine["status"] == "linked" and mine["kind"] == "product"
    assert client.get(f"{P}/items/Sync Fiber 300").json()["xrefs"][0]["external_id"] == mine["external_id"]

    # nothing changed: nothing goes
    again = client.post(f"{S}/systems/BILLING/run", json={}).json()
    assert again["status"] == "nothing" and again["created"] == 0
    # a billing change: an update to the same record there - never a second one
    client.patch(f"{P}/items/Sync Fiber 300", json={"values": {"gl_code": "4110-Fibre Revenue"}})
    upd = client.post(f"{S}/systems/BILLING/run", json={}).json()
    assert upd["updated"] == 1 and upd["created"] == 0
    after = next(x for x in client.get(f"{S}/xrefs", params={"system": "BILLING"}).json() if x["name"] == "Sync Fiber 300")
    assert after["external_id"] == mine["external_id"] and after["last_action"] == "update"


def test_mapping_rules_are_checked_and_a_required_field_holds_a_record_back(client):
    _launched(client, "Map Fiber 100", 499)
    _connect(client, code="ERP_BILL", name="ERP billing", kind="billing", entities=["product"])
    bad = client.patch(f"{S}/systems/ERP_BILL", json={"mapping": {"product": [{"target": "x", "source": "a", "transform": "reverse"}]}})
    assert bad.status_code == 400 and "transform" in bad.json()["detail"]
    dup = client.patch(f"{S}/systems/ERP_BILL", json={"mapping": {"product": [{"target": "x", "source": "a"}, {"target": "x", "value": 1}]}})
    assert dup.status_code == 400
    ok = client.patch(f"{S}/systems/ERP_BILL", json={"keep_unmapped": False, "mapping": {"product": [
        {"target": "Offer.Code", "source": "productCode"}, {"target": "Offer.Name", "source": "name", "transform": "upper"},
        {"target": "Vendor", "source": "vendorCode", "required": True}]}})
    assert ok.status_code == 200, ok.text
    pre = client.post(f"{S}/systems/ERP_BILL/preview", json={}).json()
    row = next(r for r in pre["rows"] if r["name"] == "Map Fiber 100")
    assert row["action"] == "blocked" and "Vendor" in row["blockers"][0]
    # an unsaved mapping can be tried out; with a default the record goes - only the mapped fields (keep_unmapped off)
    tried = client.post(f"{S}/systems/ERP_BILL/preview", json={"mapping": {"product": [
        {"target": "Offer.Code", "source": "productCode"}, {"target": "Offer.Name", "source": "name", "transform": "upper"},
        {"target": "Vendor", "source": "vendorCode", "default": "V-001", "required": True}]}}).json()
    doc = next(r for r in tried["rows"] if r["name"] == "Map Fiber 100")["document"]
    assert doc["Offer"]["Name"] == "MAP FIBER 100" and doc["Vendor"] == "V-001" and set(doc) == {"Offer", "Vendor"}


def test_publication_syncs_on_publish_systems_with_services_cross_referenced(client):
    _launched(client, "Pub Fiber 500", 1199)
    _connect(client, template="service_catalog", trigger="on_publish")
    _connect(client, template="orchestrator", trigger="on_publish")
    pub = client.post(f"{P}/publish", json={"products": ["Pub Fiber 500"]}).json()
    synced = {r["system"]: r for r in pub["synced"]}
    assert set(synced) == {"SERVICE_CATALOG", "ORCHESTRATOR"}, pub["synced"]
    assert synced["ORCHESTRATOR"]["counts"]["created"] >= 3, synced["ORCHESTRATOR"]
    # the orchestrator got the services the product decomposes into - only those (only_used)
    orch = client.get(f"{S}/xrefs", params={"system": "ORCHESTRATOR"}).json()
    names = {x["name"] for x in orch}
    assert {"Internet Access", "GPON Access", "ONT"} <= names and "IMS Voice" not in names
    # the service catalog entry carries the ids its services have in the orchestrator
    pre = client.post(f"{S}/systems/SERVICE_CATALOG/preview", json={}).json()
    product = next(r for r in pre["rows"] if r["name"] == "Pub Fiber 500")
    cfs = product["document"]["customerFacingServices"][0]
    assert cfs["externalIds"]["ORCHESTRATOR"].startswith("SS-") and product["action"] == "none"


def test_brt_inventory_gets_resources_as_item_types_matched_to_its_own(client):
    _launched(client, "Inv Fiber 200", 699)
    made = _connect(client, template="brt_inventory")
    assert made["system"]["delivery"] == "builtin_inventory" and made["system"]["entities"] == ["resource"]
    # reconcile first: the resources the inventory already has a type for are cross-referenced, nothing created twice
    rec = client.post(f"{S}/systems/BRT_INVENTORY/reconcile", json={}).json()
    assert rec["linked_now"] >= 2, rec
    linked = {x["name"]: x for x in client.get(f"{S}/xrefs", params={"system": "BRT_INVENTORY"}).json()}
    assert linked["ONT"]["external_id"] == "ont" and linked["VLAN"]["external_id"] == "vlan" and linked["ONT"]["linked_by"] == "reconcile"
    out = client.post(f"{S}/systems/BRT_INVENTORY/run", json={}).json()
    assert out["failed"] == 0 and out["created"] >= 1, out
    after = {x["name"]: x for x in client.get(f"{S}/xrefs", params={"system": "BRT_INVENTORY"}).json()}
    assert after["ONT"]["external_id"] == "ont"  # matched, not a new type
    assert after["OLT Port"]["external_id"] == "olt_port" and after["OLT Port"]["status"] == "linked"
    types = {t["code"]: t for t in client.get("/api/inventory/types").json()} if client.get("/api/inventory/types").status_code == 200 else {}
    if types:
        assert types["olt_port"]["kind"] == "physical" and types["ip_address"]["kind"] == "logical"
    rec2 = client.post(f"{S}/systems/BRT_INVENTORY/reconcile", json={}).json()
    assert rec2["counts"]["in_sync"] >= 5 and rec2["counts"]["not_there"] == 0


def test_manual_cross_reference_clash_unlink_and_hub_delivery(client, monkeypatch):
    _launched(client, "Hub Fiber 1G", 1999)
    hub = _connect(client, code="BRM", name="Oracle BRM", kind="billing", delivery="hub", entities=["product"],
                   hub={"push_operation": "BRM_PUSH", "pull_operation": "BRM_LIST", "reply_id_path": "result.offerId", "pull_items_path": "offers",
                        "pull_id_path": "offerId", "pull_code_path": "code"})
    assert hub["system"]["hub"]["push_operation"] == "BRM_PUSH"
    no_op = client.post(f"{S}/systems", json={"code": "X", "kind": "billing", "delivery": "hub"})
    assert no_op.status_code == 400 and "push operation" in no_op.json()["detail"]

    sent: list[dict] = []
    real = catalog_sync._service

    def fake(name):
        if name != "hub.call":
            return real(name)

        def call(db, tenant_id, code, payload=None, source="", force_sync=False, **_):
            if code == "BRM_LIST":
                return {"status": "replied", "reply": {"offers": [{"offerId": "BRM-77", "code": item_code}, {"offerId": "BRM-99", "code": "LEGACY"}]}}
            sent.append(payload)
            return {"status": "replied", "reply": {"result": {"offerId": payload["externalId"] or "BRM-NEW"}}}

        return call

    item_code = client.get(f"{P}/items/Hub Fiber 1G").json()["code"]
    monkeypatch.setattr(catalog_sync, "_service", fake)
    # reconcile: BRM already has the product under BRM-77 - cross-referenced, so the sync updates it rather than creating
    rec = ok(run(client, "INT-175", system_code="BRM", xref_action="reconcile"))
    assert rec["linked_now"] == 1 and rec["counts"]["only_there"] == 1
    out = client.post(f"{S}/systems/BRM/run", json={"products": ["Hub Fiber 1G"]}).json()
    assert out["updated"] == 1 and out["created"] == 0 and sent[-1]["action"] == "update" and sent[-1]["externalId"] == "BRM-77"

    # by hand: an id can belong to one record only
    _launched(client, "Hub Fiber 2G", 2999)
    clash = client.post(f"{S}/xrefs", json={"system": "BRM", "name": "Hub Fiber 2G", "external_id": "BRM-77"})
    assert clash.status_code == 400 and "already" in clash.json()["detail"]
    linked = client.post(f"{S}/xrefs", json={"system": "BRM", "name": "Hub Fiber 2G", "external_id": "BRM-200", "external_code": "F2G"})
    assert linked.status_code == 200, linked.text
    assert client.post(f"{S}/xrefs", json={"system": "BRM", "action": "unlink", "name": "Hub Fiber 2G"}).status_code == 200
    assert not [x for x in client.get(f"{S}/xrefs", params={"system": "BRM"}).json() if x["name"] == "Hub Fiber 2G"]

    # a failing call fails its record only, and stays retryable
    def failing(name):
        if name != "hub.call":
            return real(name)

        def call(*_a, **_k):
            raise ValueError("BRM is down")

        return call

    monkeypatch.setattr(catalog_sync, "_service", failing)
    failed = client.post(f"{S}/systems/BRM/run", json={"products": ["Hub Fiber 2G"]}).json()
    assert failed["failed"] == 1 and failed["status"] == "failed"
    x = next(x for x in client.get(f"{S}/xrefs", params={"system": "BRM", "status": "failed"}).json() if x["name"] == "Hub Fiber 2G")
    assert "down" in x["last_error"]


def ok(body):
    assert body["status"] == "executed", {k: body.get(k) for k in ("intent_type", "status", "error", "result", "missing_fields")}
    return body["result"]


def test_sync_sentences_are_recognised(client):
    from app.intent_engine import classifier

    for text, code in [("Sync the catalog with billing", "INT-174"), ("Connect the billing system for catalog sync", "INT-173"),
                       ("Reconcile the catalog with the inventory", "INT-175"), ("Cross-reference Home Fiber 300 to CO-1001 in billing", "INT-175"),
                       ("Publish the catalog", "INT-171")]:
        found = classifier._process_step(text, None)
        assert found is not None and found.intent_type == code, (text, found)
    from app.intent_engine import catalog_intents

    e = catalog_intents.extract("INT-175", "Cross-reference Home Fiber 300 to CO-1001 in billing", {}, {})
    assert e["xref_action"] == "link" and e["entity_name"] == "Home Fiber 300" and e["external_id"] == "CO-1001" and e["system_code"] == "billing"
