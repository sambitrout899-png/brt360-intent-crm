"""The Product Master (crm_core/product_master.py, INT-166..172): a SID record per product, its CFS / RFS /
resource decomposition, its lifecycle, readiness per layer, numbered publications to CRM, Billing and
Provisioning (each layer only what is ready for it), and AI enrichment that writes only what was accepted."""

from types import SimpleNamespace

from app.crm_core import llm

P = "/api/product-master"
API = "/api/integration"


def run(client, code, **entities):
    return client.post("/api/intents", json={"text": "", "structured": {"intent_type": code, "entities": entities}}).json()


def ok(body):
    assert body["status"] == "executed", {k: body.get(k) for k in ("intent_type", "status", "error", "result", "missing_fields", "rationale")}
    return body["result"]


def _traffic(client, code):
    systems = {s["code"]: s for s in client.get(f"{API}/simulated").json()}
    return client.get(f"{API}/messages", params={"connection_id": systems[code]["connection_id"], "limit": 500}).json()


BILLING = {"charge_code": "RC-HF300", "gl_code": "4100-Broadband Revenue", "tax_category": "telecom_services_standard",
           "revenue_type": "recurring_service", "billing_frequency": "monthly", "proration": "daily"}


def _ready_product(client, name="Home Fiber 300", price=999):
    made = client.post(f"{P}/items", json={"name": name, "values": {"list_price": price, "segment": "B2C", "product_line": "broadband",
                                                                    "short_description": "300 Mbps home fibre with unlimited data",
                                                                    "channels": ["online", "retail_store"]}})
    assert made.status_code == 201, made.text
    assert client.patch(f"{P}/items/{name}", json={"values": {**BILLING, "service_type": "FTTH broadband",
                                                              "fulfilment_pattern": "Install, activate and test"}}).status_code == 200
    assert client.post(f"{P}/services/starter").status_code == 200
    mapped = client.post(f"{P}/items/{name}/services", json={"service": "Internet Access"})
    assert mapped.status_code == 200, mapped.text
    return made.json()


def test_a_product_is_designed_reviewed_and_published_to_every_layer(client):
    made = _ready_product(client)
    assert made["created"] and made["code"].startswith("PO-") and "Sales catalog offering (draft)" in made["changed"]

    item = client.get(f"{P}/items/Home Fiber 300").json()
    assert item["lifecycle"] == "concept" and item["offering"]["status"] == "draft" and item["offering"]["price"] == 999
    # decomposition from the starter library: Internet Access -> GPON Access / IP Connectivity -> ONT, OLT Port ...
    cfs = item["tree"][0]
    assert cfs["name"] == "Internet Access" and {c["name"] for c in cfs["children"]} == {"GPON Access", "IP Connectivity"}
    assert any(r["name"] == "ONT" for c in cfs["children"] for r in c["children"])
    # every layer waits for the approval - only that is missing
    assert all(r["blockers"] == ["Approved for launch"] for r in item["readiness"].values()), item["readiness"]
    assert item["provisioning"]["service_type"] == "FTTH broadband" and item["payloads"]["billing"]["chargeCode"] == "RC-HF300"

    # lifecycle: a send-back needs its reason; approval goes through review
    assert client.post(f"{P}/items/Home Fiber 300/lifecycle", json={"action": "approve"}).status_code == 400
    assert client.post(f"{P}/items/Home Fiber 300/lifecycle", json={"action": "submit"}).json()["lifecycle"] == "review"
    no_reason = client.post(f"{P}/items/Home Fiber 300/lifecycle", json={"action": "reject"})
    assert no_reason.status_code == 400 and "why" in no_reason.json()["detail"].lower()
    assert client.post(f"{P}/items/Home Fiber 300/lifecycle", json={"action": "approve", "note": "pricing signed off"}).json()["lifecycle"] == "approved"

    preview = client.post(f"{P}/publish/preview", json={}).json()
    row = next(r for r in preview["items"] if r["name"] == "Home Fiber 300")
    assert all(t["ready"] and t["state"] == "never" for t in row["targets"].values())

    net, bill = len(_traffic(client, "stub_network")), len(_traffic(client, "stub_billing"))
    pub = client.post(f"{P}/publish", json={"products": ["Home Fiber 300"], "notes": "Diwali launch"})
    assert pub.status_code == 200, pub.text
    out = pub.json()
    assert out["status"] == "published" and out["number"].startswith("PUB-") and set(out["results"]) == {"crm", "billing", "provisioning"}
    assert out["results"]["billing"]["reference"].startswith("PDC-") and out["results"]["provisioning"]["reference"].startswith("SVC-CAT-")
    # billing and provisioning got their documents through the Integration Hub
    assert len(_traffic(client, "stub_billing")) == bill + 1 and len(_traffic(client, "stub_network")) == net + 1
    after = client.get(f"{P}/items/Home Fiber 300").json()
    assert after["lifecycle"] == "launched" and after["offering"]["status"] == "active" and after["launch_date"]
    assert all(s["state"] == "in_sync" for s in after["sync"].values()), after["sync"]
    detail = client.get(f"{P}/publications/{out['number']}").json()
    assert detail["payloads"]["provisioning"]["items"][0]["customerFacingServices"][0]["name"] == "Internet Access"

    # a change to billing data puts billing out of sync - CRM and provisioning stay as they were
    assert client.patch(f"{P}/items/Home Fiber 300", json={"values": {"gl_code": "4110-Fibre Revenue"}}).status_code == 200
    sync = client.get(f"{P}/items/Home Fiber 300").json()["sync"]
    assert sync["billing"]["state"] == "changed" and sync["crm"]["state"] == "in_sync"
    again = client.post(f"{P}/publish", json={}).json()  # "what changed" by default
    assert again["version"] == out["version"] + 1 and "Home Fiber 300" in again["items"]

    # retiring a product on sale needs where its customers go
    assert client.post(f"{P}/items/Home Fiber 300/lifecycle", json={"action": "retire"}).status_code == 400


def test_each_layer_gets_only_what_is_ready_and_a_failing_system_fails_its_layer(client):
    _ready_product(client, "Home Fiber 500", 1299)
    client.post(f"{P}/items", json={"name": "Router Plus", "values": {"list_price": 150, "product_line": "equipment",
                                                                      "short_description": "Wi-Fi 6 router"}})
    for name in ("Home Fiber 500", "Router Plus"):
        for action in ("submit", "approve"):
            assert client.post(f"{P}/items/{name}/lifecycle", json={"action": action}).status_code == 200, name
    # Router Plus has no billing data - billing gets only Home Fiber 500, CRM and provisioning both
    out = client.post(f"{P}/publish", json={"products": ["Home Fiber 500", "Router Plus"]}).json()
    assert out["status"] == "partial"
    assert out["results"]["billing"]["published"] == ["Home Fiber 500"] and "Router Plus" in out["results"]["billing"]["blocked"]
    assert set(out["results"]["crm"]["published"]) == {"Home Fiber 500", "Router Plus"}
    assert "Router Plus" in out["results"]["provisioning"]["published"]  # equipment is shipped, it needs no service decomposition

    # billing down: its layer fails, the others still publish, the failed call stays in the message log
    assert client.put(f"{API}/simulated/stub_billing", json={"mode": "fail"}).json()["mode"] == "fail"
    client.patch(f"{P}/items/Home Fiber 500", json={"values": {"gl_code": "4120-Fibre Revenue", "short_description": "500 Mbps home fibre"}})
    failed = client.post(f"{P}/publish", json={"products": ["Home Fiber 500"]}).json()
    assert failed["results"]["billing"]["status"] == "failed" and failed["results"]["crm"]["status"] == "published"
    assert failed["status"] == "partial"
    assert any(m["status"] == "failed" for m in _traffic(client, "stub_billing"))
    assert client.get(f"{P}/items/Home Fiber 500").json()["sync"]["billing"]["state"] == "changed"
    client.put(f"{API}/simulated/stub_billing", json={"mode": "on"})


def test_ai_enrichment_proposes_and_writes_only_what_was_accepted(client, monkeypatch):
    client.post(f"{P}/items", json={"name": "Home Fiber 100", "values": {"list_price": 599, "segment": "B2C"}})
    # no model set up: the standard rules propose (and say so)
    monkeypatch.setattr(llm, "resolve", lambda *a, **k: None)
    rules = client.post(f"{P}/items/Home Fiber 100/enrich", json={"aspects": ["billing", "provisioning", "services"]}).json()
    assert rules["source"] == "rules" and "No AI model" in rules["note"]
    assert any(p["field"] == "billing_frequency" and p["proposed"] == "monthly" for p in rules["proposals"])
    assert rules["services"][0]["cfs"] == "Internet Access"

    answer = {"summary": "FTTH home plan", "values": {"short_description": "100 Mbps fibre for the home", "long_description": "Fibre internet at "
              "100 Mbps with unlimited data, a free router and installation within five days.", "tags": ["fibre", "home", "unlimited"],
              "product_line": "broadband", "category": "Consumer / Broadband / Fibre", "channels": ["online", "app", "carrier_pigeon"],
              "revenue_type": "made_up_type", "gl_code": "4100-Broadband Revenue"},
              "reasons": {"short_description": "says what the customer gets"},
              "services": [{"cfs": "Internet Access", "reason": "a fibre line", "rfs": [{"name": "GPON Access", "resources": ["ONT", "OLT Port"]}]}],
              "findings": [{"severity": "high", "text": "No billing data", "fix": "Set the charge code"}]}
    monkeypatch.setattr(llm, "resolve", lambda *a, **k: SimpleNamespace(label="own model (test)"))
    asked: dict = {}
    monkeypatch.setattr(llm, "chat_json", lambda target, system, user, **k: (asked.update(k), answer)[1])
    ai = client.post(f"{P}/items/Home Fiber 100/enrich", json={}).json()
    assert asked.get("max_tokens", 0) >= 2048  # more than the own model's default 1024 - a full proposal is longer
    assert ai["source"] == "ai" and ai["model"] == "own model (test)" and ai["findings"][0]["severity"] == "high"
    proposed = {p["field"]: p["proposed"] for p in ai["proposals"]}
    assert proposed["channels"] == "online,app"  # an unknown channel is dropped
    assert "revenue_type" not in proposed or proposed["revenue_type"] in ("recurring_service",)  # never a made-up type (the rules fill it)
    assert client.get(f"{P}/items/Home Fiber 100").json()["short_description"] == ""  # proposing saves nothing

    applied = client.post(f"{P}/items/Home Fiber 100/enrich/apply", json={"values": {"short_description": proposed["short_description"],
                                                                                    "tags": proposed["tags"]},
                                                                         "services": ai["services"], "source": "ai", "model": ai["model"]})
    assert applied.status_code == 200, applied.text
    item = client.get(f"{P}/items/Home Fiber 100").json()
    assert item["short_description"] == "100 Mbps fibre for the home" and item["tags"] == ["fibre", "home", "unlimited"]
    assert item["provenance"]["short_description"]["by"] == "ai" and "short_description" in item["ai_fields"]
    assert item["long_description"] == ""  # not accepted, not written
    assert item["tree"][0]["name"] == "Internet Access" and item["tree"][0]["children"][0]["children"]

    # from the command bar: only what is empty is filled - never what people wrote
    client.patch(f"{P}/items/Home Fiber 100", json={"values": {"category": "Home / Internet"}})
    filled = ok(run(client, "INT-167", catalog_item="Home Fiber 100"))
    after = client.get(f"{P}/items/Home Fiber 100").json()
    assert after["category"] == "Home / Internet" and after["long_description"].startswith("Fibre internet")
    assert "Category" in filled["left_for_review"]


def test_the_service_catalog_keeps_the_sid_layers_and_intents_are_understood(client):
    from app.intent_engine import classifier

    assert ok(run(client, "INT-168", layer="cfs", spec_name="Enterprise Internet", technology="DIA"))["created"]
    assert ok(run(client, "INT-168", layer="rfs", spec_name="DIA Access", realised_by="Enterprise Internet"))["realises"] == "Enterprise Internet"
    ok(run(client, "INT-168", layer="resource", spec_name="NTU", realised_by="DIA Access"))
    # a product is realised by customer facing services only; a resource never realises anything
    client.post(f"{P}/items", json={"name": "Business DIA 1G", "values": {"list_price": 25000, "segment": "B2B"}})
    wrong = run(client, "INT-169", catalog_item="Business DIA 1G", service_spec="DIA Access")
    assert wrong["status"] != "executed"
    assert ok(run(client, "INT-169", catalog_item="Business DIA 1G", service_spec="Enterprise Internet"))["linked"]
    assert run(client, "INT-169", parent_spec="NTU", service_spec="DIA Access")["status"] != "executed"
    catalog = client.get(f"{P}/services").json()
    dia = next(s for s in catalog["specs"] if s["name"] == "Enterprise Internet")
    assert dia["realised_by"] == ["DIA Access"] and dia["used_by"] == ["Business DIA 1G"]
    assert ok(run(client, "INT-169", catalog_item="Business DIA 1G", service_spec="Enterprise Internet", unmap=True))["linked"] is False

    readiness = ok(run(client, "INT-172", catalog_item="Business DIA 1G"))
    assert readiness["quality"] < 100 and "Realised by a customer facing service" in readiness["readiness"]["provisioning"]["blockers"]

    for text, code in [("Publish the catalog", "INT-171"), ("Submit Home Fiber 300 for review", "INT-170"), ("Enrich Home Fiber 300 with AI", "INT-167"),
                       ("Map Home Fiber 300 to Internet Access", "INT-169"), ("Load the SID starter library", "INT-168"),
                       ("Is Home Fiber 300 ready to publish?", "INT-172"), ("Set the GL account of Home Fiber 300 to 4100-Broadband Revenue", "INT-166")]:
        found = classifier._process_step(text, None)
        assert found is not None and found.intent_type == code, (text, found)


def test_the_sales_catalog_products_get_their_master_records(client):
    overview = client.get(P).json()
    assert overview["kpis"]["products"] == len([i for i in overview["items"] if i["lifecycle"] != "retired"])
    assert {t["key"] for t in overview["targets"]} == {"crm", "billing", "provisioning"}
    names = {i["name"] for i in overview["items"]}
    with client.TestSessionLocal() as db:
        from app.models.catalog import ProductOffering

        offerings = {o.name for o in db.query(ProductOffering)}
    assert offerings <= names, offerings - names
