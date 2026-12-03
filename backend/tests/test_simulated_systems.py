"""Simulated outside systems (stub enablement): an order's fulfilment talks to Billing, Material Management
(the warehouse), Network Activation and the ERP the way it would to real ones - standard API paths, request and
response bodies, HTTP status, latency, a correlation id - and every exchange is in the Integration Hub's message
log. A system can be switched off or set to fail (fallout handling rehearsed)."""

import json

from tests.test_fulfillment_orchestration import approve_order, close_next_field_job, standard_pattern, tasks_of
from tests.test_phase5_fulfillment import _generated_order

API = "/api/integration"


def _traffic(client, code):
    systems = {s["code"]: s for s in client.get(f"{API}/simulated").json()}
    return client.get(f"{API}/messages", params={"connection_id": systems[code]["connection_id"]}).json()


def test_an_order_talks_to_billing_the_warehouse_and_the_network(client):
    systems = client.get(f"{API}/simulated").json()
    assert {s["code"] for s in systems} >= {"stub_billing", "stub_material", "stub_network", "stub_erp"}
    assert all(s["mode"] == "on" for s in systems)

    standard_pattern(client, products="Stub Fiber 1G")
    order_id = _generated_order(client, "Stub Systems Ltd", "Stub Fiber 1G")
    approve_order(client, order_id)
    billing = _traffic(client, "stub_billing")
    assert [m["url"].split("/tmf-api")[1] for m in reversed(billing)][:3] == [
        "/accountManagement/v4/partyAccount", "/accountManagement/v4/billingAccount", f"/accountManagement/v4/billingAccount/{billing[0]['url'].split('/')[-2]}/paymentPlan"]
    first = client.get(f"{API}/messages/{billing[-1]['id']}").json()
    assert first["http_status"] == 201 and first["status"] == "succeeded" and first["direction"] == "out"
    assert json.loads(first["response_body"])["@type"] == "PartyAccount"

    material = _traffic(client, "stub_material")
    assert len(material) == 1  # the ONT issued from the warehouse when it was reserved
    issued = json.loads(client.get(f"{API}/messages/{material[0]['id']}").json()["response_body"])
    assert issued["d"]["to_MaterialDocumentItem"]["results"][0]["movementType"] == "261"

    assert _traffic(client, "stub_network") == []  # nothing goes live before the installation
    close_next_field_job(client, order_id)
    network = _traffic(client, "stub_network")
    assert len(network) == 1 and "/ServiceActivationAndConfiguration/v4/service" in network[0]["url"]
    for _ in range(2):
        close_next_field_job(client, order_id)
    assert any("billingActivation" in m["url"] for m in _traffic(client, "stub_billing"))  # billing started at the end


def test_a_failing_system_is_fallout_and_an_off_one_is_quiet(client):
    assert client.put(f"{API}/simulated/stub_billing", json={"mode": "fail"}).json()["mode"] == "fail"
    standard_pattern(client, products="Stub Fail Fiber")
    order_id = _generated_order(client, "Billing Down Co", "Stub Fail Fiber")
    approve_order(client, order_id)
    status, com = tasks_of(client, "COM", order_id)
    assert status == "fallout" and com["c1"] == "failed"
    failed = _traffic(client, "stub_billing")[0]
    assert failed["status"] == "failed" and failed["http_status"] == 503

    assert client.put(f"{API}/simulated/stub_billing", json={"mode": "off"}).json()["mode"] == "off"
    before = len(_traffic(client, "stub_billing"))
    order2 = _generated_order(client, "Billing Quiet Co", "Stub Fail Fiber")
    approve_order(client, order2)
    assert tasks_of(client, "COM", order2)[1]["c1"] == "completed" and len(_traffic(client, "stub_billing")) == before
    assert client.put(f"{API}/simulated/stub_billing", json={"mode": "sideways"}).status_code == 422
