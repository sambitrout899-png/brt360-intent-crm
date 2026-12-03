"""A complaint about a mobile service is tied to the customer's own mobile line and fixed remotely -
the diagnosis never says "send a technician", INT-12 and a field activity are refused, and the
service request lists only that customer's services (crm_core/fs_service.link_service)."""

from tests.test_mobile_subscribers import catalog, consumer, line, ok, refused, run


def test_a_mobile_complaint_is_linked_to_the_line_and_never_dispatches_a_technician(client):
    catalog(client)
    party = consumer(client, "Suvendhu Mobile")
    msisdn = ok(run(client, "INT-136", party_id=party, offering_name="Prepaid Smart 28", initial_recharge=400, sim_type="esim"))["msisdn"]
    mine = line(client, msisdn)["asset_id"]
    other = consumer(client, "Someone Else")
    ok(run(client, "INT-136", party_id=other, offering_name="Prepaid Smart 28", initial_recharge=400, sim_type="esim"))

    logged = client.post("/api/intents", json={"text": "", "structured": {"intent_type": "INT-10", "entities": {
        "party_id": party, "description": "I am having issues with the data speed for the plan given to me"}}}).json()
    ticket_id = ok(logged)["ticket_id"]
    assert logged["result"]["product_line"] == "mobile"

    request = client.get(f"/api/field-service/requests/{ticket_id}").json()
    assert request["asset_id"] == mine and request["mobile"] is True
    assert [a["id"] for a in request["customer_assets"]] == [mine]  # only this customer's services

    diagnosed = client.post("/api/intents", json={"text": "", "structured": {"intent_type": "INT-11", "entities": {"ticket_id": ticket_id}}}).json()
    result = ok(diagnosed)
    assert result["field_dispatch_required"] is False and result["mobile"] is True and "mobile" in result["probable_cause"].lower()
    nxt = [a["code"] for a in diagnosed["next_actions"]]
    assert "INT-12" not in nxt and "INT-137" in nxt
    check = next(a for a in diagnosed["next_actions"] if a["code"] == "INT-131")
    assert check["entities"].get("msisdn") == line(client, msisdn)["msisdn"]  # the complaint's line - not asked again

    # any mobile action that knows the customer (or the ticket) finds their line itself
    for known in ({"party_id": party}, {"ticket_id": ticket_id}):
        form = client.post("/api/intents/prepare", json={"intent_type": "INT-131", "entities": known, "text": ""}).json()
        assert form["values"].get("msisdn") == msisdn and not form.get("missing"), (known, form.get("values"), form.get("missing"))

    refused(run(client, "INT-12", ticket_id=ticket_id), "mobile service")
    added = client.post(f"/api/field-service/requests/{ticket_id}/activities", json={"subject": "Visit"})
    assert added.status_code >= 400 and "mobile service" in added.text
