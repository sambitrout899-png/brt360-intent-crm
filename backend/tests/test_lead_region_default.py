"""A lead page that makes Region mandatory: a lead generated for a prospect (e.g. a plan's "Generate a lead for the new
prospect" step, which never names a region) takes the customer's own state, so the run doesn't stop on "Region is
mandatory"; and the step's form asks for it before the run when the customer has none."""

from app.models.crm import Lead

ADMIN = "/api/admin/pages"


def _region_mandatory(client):
    page = next(p for p in client.get(ADMIN).json()["pages"] if p["page_key"] == "lead.B2B")
    layout = page["layout"]
    placed = [f for s in layout["sections"] for f in s["fields"] if f["key"] == "region"]
    if placed:
        placed[0]["mandatory"] = True
    else:
        layout["sections"][0]["fields"].append({"key": "region", "mandatory": True})
    assert client.put(f"{ADMIN}/lead.B2B", json={"layout": layout}).status_code == 200


def _prospect(client, name, details):
    out = client.post("/api/intents", json={"text": "", "structured": {"intent_type": "INT-15", "entities": {
        "name": name, "segment": "B2B", "email": f"ops@{name.lower().replace(' ', '')}.com", "details": details}}}).json()
    assert out["status"] == "executed", out.get("rationale")
    return out["result"]["party_id"]


def _lead(client, party):
    return client.post("/api/intents", json={"text": "", "structured": {"intent_type": "INT-46", "entities": {"party_id": party}}}).json()


def test_a_lead_for_a_prospect_takes_the_customers_state_as_its_region(client):
    _region_mandatory(client)
    party = _prospect(client, "Haldiram Foods", {"city": "CUTTACK", "state": "Odisha", "postal_code": "753001", "country": "India"})
    out = _lead(client, party)
    assert out["status"] == "executed", out.get("rationale")
    with client.TestSessionLocal() as db:
        assert db.get(Lead, out["result"]["lead_id"]).region == "Odisha"


def test_without_a_region_anywhere_it_is_still_asked_for(client):
    _region_mandatory(client)
    party = _prospect(client, "Nowhere Co", {})
    out = _lead(client, party)
    assert out["status"] != "executed" and "Region is mandatory" in (out.get("rationale") or ""), out
    form = client.post("/api/intents/prepare", json={"intent_type": "INT-46", "entities": {"party_id": party}}).json()
    region = next((f for f in form["fields"] if f["key"] == "region"), None)
    assert region is not None and region["required"], form["fields"]
