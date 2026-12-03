"""The CSR desk, end to end, for a business and a consumer: find the caller, open the interaction, verify them
(ID check or security questions), see what matters, run actions for them - account-changing ones only once the
caller is verified - raise a ticket through INT-10 on that very customer, wrap up, and find it in the history."""

from tests.test_sales_to_order import run

C = "/api/csr"
KYC = {"id_type": "PAN", "id_number": "ABCPE1234F"}


def _consumer(client, email, phone):
    from tests.test_customer_portal import _slug

    out = client.post(f"/api/portal/{_slug(client)}/register", json={"name": "Neha Verma", "email": email, "phone": phone,
                                                                       "password": "Bright#Morning2026", "details": KYC}).json()
    return out["account"]["customer"]["id"]


def test_a_business_caller_end_to_end(client):
    party_id = run(client, "INT-15", name="Desk Corp Pvt Ltd", email="ops@deskcorp.in", phone="+91 9811122233", segment="B2B")["result"]["party_id"]
    by_email = client.get(f"{C}/customers", params={"q": "ops@deskcorp.in"}).json()
    assert by_email[0]["id"] == party_id and by_email[0]["matched_on"] == "email"
    assert client.get(f"{C}/customers", params={"q": "98111 22233"}).json()[0]["matched_on"] == "phone"
    assert any(c["id"] == party_id for c in client.get(f"{C}/customers", params={"q": "desk corp"}).json())

    ctx = client.get(f"{C}/customers/{party_id}").json()
    codes = {a["code"] for a in ctx["actions"]}
    assert {"INT-10", "INT-73", "INT-46"} <= codes and "INT-104" not in codes and "INT-137" not in codes  # a business, no mobile lines

    i = client.post(f"{C}/interactions", json={"party_id": party_id, "channel": "phone", "reason": "technical", "caller_name": "Ravi (IT head)"}).json()
    assert i["status"] == "open" and not i["verified"]
    blocked = client.post(f"{C}/interactions/{i['id']}/actions", json={"code": "INT-86"})
    assert blocked.status_code == 400 and "Verify the caller" in blocked.json()["detail"]
    assert client.post(f"{C}/interactions/{i['id']}/verify", json={"method": "security_questions", "note": ""}).status_code == 400
    ok = client.post(f"{C}/interactions/{i['id']}/verify", json={"method": "security_questions", "note": "Account PIN and last payment"}).json()
    assert ok["verified"]

    ticket = run(client, "INT-10", description="Leased line down at the Gurgaon office since morning", party_id=party_id, sla_class="enterprise")
    assert ticket["status"] == "executed", ticket
    ticket_id = ticket["result"]["ticket_id"]
    client.post(f"{C}/interactions/{i['id']}/actions", json={"code": "INT-10", "result": {"ticket_id": ticket_id}})
    client.post(f"{C}/interactions/{i['id']}/notes", json={"text": "Engineer to call back within 2 hours"})
    done = client.post(f"{C}/interactions/{i['id']}/wrap", json={"wrap_code": "ticket_raised", "notes": "Customer informed of the SLA"}).json()
    assert done["status"] == "closed" and done["actions"][0]["result"] == {"ticket_id": ticket_id} and done["handle_seconds"] is not None
    assert "callback" not in done["notes"] and "2 hours" in done["notes"]

    after = client.get(f"{C}/customers/{party_id}").json()
    assert after["open_tickets"][0]["id"] == ticket_id  # the ticket is on this very customer
    assert after["history"][0]["id"] == i["id"] and after["history"][0]["wrap_code"] == "ticket_raised"
    assert client.post(f"{C}/interactions/{i['id']}/notes", json={"text": "late"}).status_code == 400  # wrapped up


def test_a_consumer_caller_end_to_end(client):
    party_id = _consumer(client, "neha.v@example.com", "9822233344")
    found = client.get(f"{C}/customers", params={"q": "neha.v@example.com"}).json()
    assert found[0]["segment"] == "B2C"
    ctx = client.get(f"{C}/customers/{party_id}").json()
    assert "INT-104" in {a["code"] for a in ctx["actions"]} and "INT-73" not in {a["code"] for a in ctx["actions"]}

    i = client.post(f"{C}/interactions", json={"party_id": party_id, "channel": "chat", "reason": "billing"}).json()
    check = run(client, "INT-13", party_id=party_id, id_type="pan", id_number="ABCPE1234F")
    assert check["status"] == "executed", check
    verification_id = check["result"]["verification_id"]
    verified = client.post(f"{C}/interactions/{i['id']}/verify", json={"method": "id_check", "verification_id": verification_id})
    if check["result"]["status"] == "verified":
        assert verified.status_code == 200 and verified.json()["verified"]
        assert client.post(f"{C}/interactions/{i['id']}/actions", json={"code": "INT-29"}).status_code == 200
    else:  # the provider didn't pass the check: the caller stays unverified, nothing account-changing happens
        assert verified.status_code == 400
        assert client.post(f"{C}/interactions/{i['id']}/actions", json={"code": "INT-29"}).status_code == 400
    assert client.post(f"{C}/interactions/{i['id']}/actions", json={"code": "INT-90"}).status_code == 200  # explaining a bill needs no check
    assert client.post(f"{C}/interactions/{i['id']}/wrap", json={"wrap_code": "ticket_raised"}).status_code == 400  # no ticket was raised
    assert client.post(f"{C}/interactions/{i['id']}/wrap", json={"wrap_code": "resolved"}).json()["status"] == "closed"


def test_the_desks_rules(client):
    assert client.get(f"{C}/customers", params={"q": "a"}).json() == []
    assert client.post(f"{C}/interactions", json={"party_id": 999999}).status_code == 404
    party_id = run(client, "INT-15", name="Rules Co", email="r@rules.co", segment="B2B")["result"]["party_id"]
    assert client.post(f"{C}/interactions", json={"party_id": party_id, "channel": "fax"}).status_code == 400
    other = client.post(f"{C}/interactions", json={"party_id": party_id}).json()
    assert client.post(f"{C}/interactions/{other['id']}/verify", json={"method": "id_check", "verification_id": 999999}).status_code == 400


def test_a_fixed_line_caller_gets_their_services_and_the_fixed_line_actions(client):
    from tests.test_asset_ordering import installed

    from app.models.fulfillment import Asset
    from app.models.orders import Order

    asset_id, order_id = installed(client)
    with client.TestSessionLocal() as db:
        party_id = db.get(Order, order_id).party_id
        identifier = db.get(Asset, asset_id).identifier
    ctx = client.get(f"{C}/customers/{party_id}").json()
    service = next(s for s in ctx["services"] if s["id"] == asset_id)
    assert service["kind"] == "fixed" and not ctx["lines"]
    codes = {a["code"] for a in ctx["actions"]}
    assert {"INT-11", "INT-12", "INT-113", "INT-107"} <= codes and "INT-09" not in codes  # changes act on the asset
    assert not codes & {"INT-131", "INT-129", "INT-137"}  # no mobile line, no mobile actions
    # the caller quotes their service ID
    found = client.get(f"{C}/customers", params={"q": identifier}).json()
    assert any(c["id"] == party_id and c["matched_on"] == f"service {identifier}" for c in found)


def test_a_mobile_caller_brings_their_line_and_service_for_the_actions(client):
    from tests.test_mobile_subscribers import catalog, consumer, ok, run as run_mobile

    catalog(client)
    party = consumer(client, "Anand Biradar")
    msisdn = ok(run_mobile(client, "INT-136", party_id=party, offering_name="Prepaid Smart 28", initial_recharge=400, sim_type="esim"))["msisdn"]
    ctx = client.get(f"{C}/customers/{party}").json()
    line = ctx["lines"][0]
    assert line["msisdn"] == msisdn and line["asset_id"] and line["plan"] == "Prepaid Smart 28"
    assert any(s["id"] == line["asset_id"] for s in ctx["services"])
    fields = {a["code"]: a["fields"] for a in ctx["actions"]}
    assert "msisdn" in fields["INT-131"] and "asset_id" in fields["INT-107"] and "invoice" in fields["INT-90"]
    # the form shows the customer's number - a plain number field, not the free-number picker of a new order
    form = client.post("/api/intents/prepare", json={"intent_type": "INT-131", "entities": {"party_id": party, "msisdn": msisdn}, "text": ""}).json()
    spec = next(f for f in form["fields"] if f["key"] == "msisdn")
    assert spec["type"] == "text" and not spec.get("source") and "free" not in spec.get("help", "").lower()
    assert form["values"]["msisdn"] == msisdn and not form.get("missing")
    # what the desk fills in runs straight away - and says what the customer called about, in plain words
    ok(run_mobile(client, "INT-144", msisdn=msisdn, event_type="data", quantity=500))
    checked = run_mobile(client, "INT-131", msisdn=line["msisdn"])
    story = ok(checked)["explanation"]
    assert checked["summary"] == story["headline"] and msisdn in story["headline"] and "Prepaid Smart 28" in story["headline"]
    assert any(p.startswith("Left to use:") and "GB" in p for p in story["points"])
    assert any("Recent usage: 500 MB" in p for p in story["points"]) and story["by"] == "rules"


def test_the_desk_suggests_why_they_called_lays_out_the_actions_and_picks_up_an_open_call(client):
    party_id = run(client, "INT-15", name="Suggest Corp Pvt Ltd", email="ops@suggest.in", phone="+91 9811144455", segment="B2B")["result"]["party_id"]
    ticket = run(client, "INT-10", description="Internet slow at the Pune branch", party_id=party_id, sla_class="enterprise")
    ctx = client.get(f"{C}/customers/{party_id}").json()
    # every action sits in a group with an icon; the groups are the desk's tabs
    assert ctx["groups"][0] == "Billing & payments" and all(a["group"] in ctx["groups"] and a["icon"] for a in ctx["actions"])
    # the open ticket and the missing ID check are suggested, each with why
    labels = [s["label"] for s in ctx["suggestions"]]
    assert f"Update ticket #{ticket['result']['ticket_id']}" in labels and "Verify their identity" in labels
    assert all(s["why"] for s in ctx["suggestions"])
    # one stream of what happened, newest first
    assert any(t["kind"] == "ticket" and t["ticket_id"] == ticket["result"]["ticket_id"] for t in ctx["timeline"])
    assert ctx["open_interaction"] is None
    i = client.post(f"{C}/interactions", json={"party_id": party_id, "channel": "chat", "reason": "technical"}).json()
    again = client.get(f"{C}/customers/{party_id}").json()
    assert again["open_interaction"]["id"] == i["id"]  # left mid-call: picked up again
    assert any(t["kind"] == "contact" for t in again["timeline"])
    client.post(f"{C}/interactions/{i['id']}/wrap", json={"wrap_code": "resolved"})
    assert client.get(f"{C}/customers/{party_id}").json()["open_interaction"] is None


def test_the_desk_gives_answers_to_check_insights_and_a_reason_that_follows_the_call(client):
    party_id = run(client, "INT-15", name="Insight Traders Pvt Ltd", email="desk@insight.in", phone="+91 9811144466", segment="B2B")["result"]["party_id"]
    ctx = client.get(f"{C}/customers/{party_id}").json()
    # the CSR compares the caller's answers with what is on record - only questions there is an answer for
    facts = {f["question"]: f["answer"] for f in ctx["verify_facts"]}
    assert facts["Registered e-mail"] == "desk@insight.in" and facts["Registered phone"] == "+91 9811144466"
    assert all(facts.values())
    assert ctx["insights"]["contacts_30d"] == 0 and ctx["insights"]["mood"] == "steady" and not ctx["insights"]["flags"]
    # each action says which record it is done on and which call reason it means
    look = {a["label"]: a for a in ctx["actions"]}
    assert look["Take a payment"]["on"] == "bill" and look["Take a payment"]["reason"] == "payment"
    assert look["Raise a ticket"]["reason"] == "technical" and look["Raise a ticket"]["on"] == ""
    # how / why can be corrected on a call still open
    for _ in range(2):
        i = client.post(f"{C}/interactions", json={"party_id": party_id}).json()
        fixed = client.patch(f"{C}/interactions/{i['id']}", json={"reason": "billing", "channel": "chat"}).json()
        assert fixed["reason"] == "billing" and fixed["channel"] == "chat"
        assert client.patch(f"{C}/interactions/{i['id']}", json={"reason": "nonsense"}).status_code == 400
        client.post(f"{C}/interactions/{i['id']}/wrap", json={"wrap_code": "follow_up"})
    assert client.patch(f"{C}/interactions/{i['id']}", json={"reason": "payment"}).status_code == 400  # wrapped up
    ins = client.get(f"{C}/customers/{party_id}").json()["insights"]
    # two contacts this week, both left for a follow-up: a repeat caller to handle with care
    assert ins["contacts_7d"] == 2 and ins["mood"] == "at_risk" and any("Repeat caller" in f for f in ins["flags"])
