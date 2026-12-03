"""Campaign management, campaign to lead: a campaign gets its audience (contacts, or a rule over the customer
base), is launched (its messages go out through the simulated marketing gateway), and each response becomes a
lead in the standard pathway - a new contact is first made a PROSPECT (INT-15), then the LEAD is generated for it
(INT-46, source "campaign", the campaign on the lead) - and the campaign's results add up."""

from app.models.crm import Lead, Party

C = "/api/campaigns"


def _campaign(client, **extra):
    body = {"name": "Fibre for SMEs - Q4", "segment": "B2B", "channel": "email", "objective": "acquisition", "budget": 50000,
            "actual_cost": 20000, "target_leads": 4, "subject": "Faster fibre for {{company}}", "message": "Hi {{first_name}}, try {{offer}}.",
            "region": "Karnataka", **extra}
    made = client.post(C, json=body)
    assert made.status_code == 200, made.text
    return made.json()


def test_a_campaign_runs_from_audience_to_prospect_and_lead(client):
    c = _campaign(client)
    assert c["status"] == "draft" and "add its audience" in c["launch_problems"]
    assert client.post(f"{C}/{c['id']}/status/active").status_code == 400  # nothing to send to yet

    added = client.post(f"{C}/{c['id']}/audience", json={"contacts": [
        {"name": "Asha Rao", "company": "Rao Textiles", "email": "asha@raotextiles.in"},
        {"name": "Vikram Iyer", "company": "Iyer Logistics", "email": "vikram@iyerlogistics.in"},
        {"name": "Asha Rao", "company": "Rao Textiles", "email": "asha@raotextiles.in"},  # the same person twice
        {"name": "No Contact"},  # nothing to reach them on
    ]}).json()
    assert (added["added"], added["skipped"]) == (2, 2)

    live = client.post(f"{C}/{c['id']}/status/active").json()
    assert live["status"] == "active" and {m["status"] for m in live["members"]} == {"sent"}
    systems = {s["code"]: s for s in client.get("/api/integration/simulated").json()}
    assert systems["stub_marketing"]["calls"] == 2  # each message went out through the gateway

    asha = next(m for m in live["members"] if m["name"] == "Asha Rao")
    assert client.post(f"{C}/members/{asha['id']}/opened").json()["status"] == "opened"
    out = client.post(f"{C}/{c['id']}/responses", json={"member_id": asha["id"], "note": "Needs 200 Mbps at two sites"})
    assert out.status_code == 200, out.text
    out = out.json()
    assert out["prospect_created"] and out["member"]["status"] == "lead"

    db = client.TestSessionLocal()
    try:
        party = db.get(Party, out["party_id"])
        assert party.name == "Rao Textiles" and party.profile.segment == "B2B" and party.profile.account_status == "prospect"
        lead = db.get(Lead, out["lead_id"])
        assert lead.party_id == party.id and lead.source == "campaign" and lead.region == "Karnataka"
        from app.crm_core import page_service

        values = page_service.record_values(db, 1, "lead", lead)
        assert values.get("campaign") == "Fibre for SMEs - Q4" and "200 Mbps" in (values.get("requirement_summary") or "")
    finally:
        db.close()

    again = client.post(f"{C}/{c['id']}/responses", json={"member_id": asha["id"]}).json()
    assert again["already"] and again["lead_id"] == out["lead_id"]  # one lead per response, never two

    # someone who was not in the audience answers the web form: added, made a prospect, a lead
    walk_in = client.post(f"{C}/{c['id']}/responses", json={"name": "Meera Nair", "company": "Nair Clinics", "email": "meera@nairclinics.in"}).json()
    assert walk_in["prospect_created"] and walk_in["lead_id"]

    results = client.get(f"{C}/{c['id']}").json()["results"]
    assert (results["audience"], results["reached"], results["leads"]) == (3, 2, 2)
    assert results["cost_per_lead"] == 10000 and results["target_pct"] == 50


def test_an_existing_customer_responding_gets_a_lead_not_a_second_prospect(client):
    from tests.test_sales_to_order import run

    party_id = run(client, "INT-15", name="Known Co", email="it@known.co", segment="B2B")["result"]["party_id"]
    c = _campaign(client, name="Upsell SD-WAN", objective="upsell")
    client.post(f"{C}/{c['id']}/audience", json={"rule": {"segment": "B2B", "limit": 50}})
    detail = client.get(f"{C}/{c['id']}").json()
    known = next(m for m in detail["members"] if m["email"] == "it@known.co")
    assert known["party_id"] == party_id  # picked from the customer base, linked to its party
    client.post(f"{C}/{c['id']}/status/active")
    out = client.post(f"{C}/{c['id']}/responses", json={"member_id": known["id"]}).json()
    assert not out["prospect_created"] and out["party_id"] == party_id


def test_rules_of_a_campaign(client):
    assert client.post(C, json={"name": ""}).status_code == 400
    assert client.post(C, json={"name": "X", "channel": "pigeon"}).status_code == 400
    assert client.post(C, json={"name": "X", "offerings": ["No Such Product"]}).status_code == 400
    assert client.post(C, json={"name": "X", "start_date": "2026-12-10", "end_date": "2026-12-01"}).status_code == 400
    c = _campaign(client, name="Opt out test")
    client.post(f"{C}/{c['id']}/audience", json={"contacts": [{"name": "Ravi", "email": "ravi@example.com"}]})
    client.post(f"{C}/{c['id']}/status/active")
    ravi = client.get(f"{C}/{c['id']}").json()["members"][0]
    client.post(f"{C}/members/{ravi['id']}/opted_out")
    assert client.post(f"{C}/{c['id']}/responses", json={"member_id": ravi["id"]}).status_code == 400
    done = client.post(f"{C}/{c['id']}/status/completed").json()
    assert done["status"] == "completed" and client.post(f"{C}/{c['id']}/status/active").status_code == 400
    assert client.put(f"{C}/{c['id']}", json={"name": "renamed"}).status_code == 400
