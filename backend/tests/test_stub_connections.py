"""The simulated outside systems wired into the application end to end - each touchpoint sends its exchange to the
system a real deployment would call, and the Integration Hub logs it:

- a mobile line sold directly is activated on the network and provisioned on each network element;
- every later change to the line (barring, roaming, SIM swap, recharge, suspend) reaches the elements that apply it;
- the bill run, payments and credit adjustments are posted to ERP Finance (invoice, incoming payment, credit memo);
- a fixed service suspended / resumed changes its state on the network and in Billing;
- a system set to fail makes the action fail with its error - nothing half done."""

import json

from tests.test_change_quote import _installed, run as run_change
from tests.test_communications import _usage
from tests.test_mobile_subscribers import catalog, consumer, ok, refused, run
from tests.test_sales_to_order import say

API = "/api/integration"


def _traffic(client, code):
    systems = {s["code"]: s for s in client.get(f"{API}/simulated").json()}
    return client.get(f"{API}/messages", params={"connection_id": systems[code]["connection_id"], "limit": 500}).json()


def _body(client, message, part="request_body"):
    return json.loads(client.get(f"{API}/messages/{message['id']}").json()[part])


def test_a_mobile_line_and_its_changes_reach_the_network_elements(client):
    catalog(client)
    party = consumer(client, "Stub Mobile")
    before = len(_traffic(client, "stub_elements"))
    msisdn = ok(run(client, "INT-136", party_id=party, offering_name="Prepaid Smart 28", initial_recharge=400, sim_type="esim"))["msisdn"]
    elements = _traffic(client, "stub_elements")[: len(_traffic(client, "stub_elements")) - before]
    provisioned = {m["url"].split("/api/")[1].split("/")[0] for m in elements}
    assert {"hss", "smdp", "pcf", "ocs", "smsc"} <= provisioned, provisioned  # each element got the new subscriber
    assert any("/ServiceActivationAndConfiguration/" in m["url"] for m in _traffic(client, "stub_network"))

    def changed(code, **entities):
        n = len(_traffic(client, "stub_elements"))
        ok(run(client, code, msisdn=msisdn, **entities))
        new = _traffic(client, "stub_elements")[: len(_traffic(client, "stub_elements")) - n]
        return {m["url"].split("/api/")[1].split("/")[0]: _body(client, m) for m in new}

    barred = changed("INT-139", action="bar", barring="premium", reason="customer asked")
    assert set(barred) == {"hss"} and barred["hss"]["operation"] == "barred" and barred["hss"]["msisdn"] == msisdn
    assert set(changed("INT-140", action="on")) == {"hss"}
    assert set(changed("INT-137", reason="damaged", identity_verified=True, sim_type="esim")) == {"hss", "smdp"}
    assert set(changed("INT-129", amount=200, payment_method="upi")) == {"ocs"}
    assert set(changed("INT-143", action="suspend", reason="travelling")) == {"hss", "pcf", "ocs"}
    patch = _traffic(client, "stub_elements")[0]
    assert patch["http_method"] == "PATCH" and patch["status"] == "succeeded" and msisdn in patch["url"]

    # a network that doesn't answer: the change is refused with its error, the line is untouched
    assert client.put(f"{API}/simulated/stub_elements", json={"mode": "fail"}).json()["mode"] == "fail"
    try:
        refused(run(client, "INT-143", msisdn=msisdn, action="resume"), "not answering")
    finally:
        client.put(f"{API}/simulated/stub_elements", json={"mode": "on"})
    ok(run(client, "INT-143", msisdn=msisdn, action="resume"))


def test_bills_payments_and_credits_are_posted_to_erp_finance(client):
    party = run_change(client, "INT-15", name="Ledger Co Pvt Ltd", email="ap@ledger.in", segment="B2B")["result"]["party_id"]
    party, order_id, _ = _installed(client, "Ledger Two Ltd")
    import datetime as dt

    _usage(client, party, [{"event_type": "voice", "quantity": 150, "at": dt.datetime.utcnow().replace(microsecond=0).isoformat(),
                            "destination": "0551234567"}])
    bill = say(client, f"Run the bill for customer {party}")
    assert bill["status"] == "executed", bill
    inv = bill["result"]["invoice"]
    assert bill["result"]["finance_document"].startswith("18")  # the ERP's accounting document for the bill

    erp = {m["url"].split("/api")[1]: m for m in reversed(_traffic(client, "stub_erp"))}
    posted = _body(client, erp["/ar/v1/invoices"])
    assert posted["Reference"] == inv["invoice_number"] and posted["Amount"] == inv["total"] and posted["CustomerName"] == "Ledger Two Ltd"
    assert _body(client, erp["/ar/v1/invoices"], "response_body")["AccountingDocumentType"] == "DR"

    paid = say(client, f"Take a payment of 50 for bill {inv['invoice_number']} by card ending 4242")
    assert paid["status"] == "executed", paid
    credit = run_change(client, "INT-86", invoice=inv["invoice_number"], amount=10, reason="goodwill", adjustment_type="credit")
    assert credit["status"] == "executed" and credit["result"]["adjustment"]["status"] == "posted", credit
    by_path = {}
    for m in _traffic(client, "stub_erp"):
        by_path.setdefault(m["url"].split("/api")[1], _body(client, m))
    assert by_path["/ar/v1/incomingPayments"]["Amount"] == 50 and by_path["/ar/v1/incomingPayments"]["Reference"].startswith("PMT-")
    assert by_path["/ar/v1/creditMemos"]["Amount"] == 10 and by_path["/ar/v1/creditMemos"]["Reference"].startswith("ADJ-")


def test_a_fixed_service_suspended_and_resumed_tells_the_network_and_billing(client):
    from test_post_order_scenarios import hold_changes

    hold_changes(client)  # the change orders stay in flight until confirmed (INT-108)
    _, _, asset = _installed(client, "Pause Me Ltd")
    net, bill = len(_traffic(client, "stub_network")), len(_traffic(client, "stub_billing"))
    for operation, state, billing in (("suspend", "inactive", "suspend"), ("resume", "active", "resume")):
        change = run_change(client, "INT-107", asset_id=asset, asset_operation=operation)
        assert change["status"] == "executed", change
        submitted = run_change(client, "INT-108", order_id=change["result"]["order_id"])
        assert submitted["status"] == "executed", submitted
        network = _traffic(client, "stub_network")
        assert len(network) == net + 1, [m["url"] for m in network]
        assert network[0]["http_method"] == "PATCH" and _body(client, network[0])["state"] == state and f"AS-{asset}" in network[0]["url"]
        billed = _traffic(client, "stub_billing")
        assert len(billed) == bill + 1 and _body(client, billed[0])["action"] == billing
        net, bill = net + 1, bill + 1
