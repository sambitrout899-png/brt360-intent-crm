"""KYC from the provider (crm_core/kyc_service.py, integration/stub_kyc.py): a prospect's or consumer's details filled
from a KYC lookup through the Integration Hub, the identity check recorded when the customer is created from it."""

from test_sales_to_order import run

from app.models.crm import Party
from app.models.identity import IdentityVerification
from app.models.integration_hub import HubMessage

K = "/api/kyc"


def test_no_lookup_until_a_provider_is_connected_then_a_gstin_fills_the_business(client):
    st = client.get(f"{K}/status").json()
    assert st["connected"] is False and {t["key"] for t in st["id_types"]["B2B"]} == {"gstin", "pan", "cin"}
    body = {"id_type": "gstin", "id_number": "29AABCS1429B1ZB", "segment": "B2B", "consent": True}
    assert "No KYC provider" in client.post(f"{K}/lookup", json=body).json()["detail"]
    assert client.post(f"{K}/connect-simulated").json()["connected"] is True
    # consent first, and the number's own format
    assert "agreed" in client.post(f"{K}/lookup", json={**body, "consent": False}).json()["detail"]
    assert "GSTIN" in client.post(f"{K}/lookup", json={**body, "id_number": "29AABCS1429"}).json()["detail"]
    found = client.post(f"{K}/lookup", json=body)
    assert found.status_code == 200, found.text
    out = found.json()
    d, v = out["details"], out["values"]
    assert d["tax_id"] == "29AABCS1429B1ZB" and d["pan"] == "AABCS1429B" and d["state"] == "Karnataka"
    assert d["company_type"] in ("Private Limited", "Public Limited") and d["legal_name"].startswith(d["trading_name"])
    assert v["segment"] == "B2B" and v["name"] == d["trading_name"] and v["email"] and v["phone"].startswith("+91")
    assert out["verified"]["status"] == "VERIFIED" and out["token"]
    # the same number answers the same company (a repeatable demo); the exchange is in the Hub's message log
    assert client.post(f"{K}/lookup", json=body).json()["details"]["legal_name"] == d["legal_name"]
    with client.TestSessionLocal() as db:
        assert db.query(HubMessage).filter(HubMessage.source == "KYC lookup").count() >= 2
    # no record (a number ending 0000 in the simulated registry) / the wrong kind of customer
    assert "no record" in client.post(f"{K}/lookup", json={"id_type": "aadhaar", "id_number": "234567890000", "consent": True}).json()["detail"].lower()
    assert "business" in client.post(f"{K}/lookup", json={"id_type": "pan", "id_number": "AABCS1429B", "segment": "B2C", "consent": True}).json()["detail"]


def test_a_prospect_created_from_the_lookup_is_kyc_verified_and_keeps_what_was_typed(client):
    client.post(f"{K}/connect-simulated")
    out = client.post(f"{K}/lookup", json={"id_type": "gstin", "id_number": "27AAPFU0939F1ZV", "segment": "B2B", "consent": True}).json()
    details = {**out["details"], "contact_designation": "Head of Procurement"}  # changed on the form
    res = run(client, "INT-15", name=out["values"]["name"], email=out["values"]["email"], phone=out["values"]["phone"], segment="B2B",
              details=details, kyc_token=out["token"])
    assert res["status"] == "executed", res
    with client.TestSessionLocal() as db:
        party = db.query(Party).filter(Party.name == out["values"]["name"]).one()
        check = db.query(IdentityVerification).filter(IdentityVerification.party_id == party.id).one()
        assert check.status.value == "verified" and check.id_type == "gstin" and check.id_last4 == "F1ZV"
    # a forged token is ignored - the customer is added, nothing is recorded as verified
    forged = out["token"][:-3] + ("aaa" if not out["token"].endswith("aaa") else "bbb")
    res2 = run(client, "INT-15", name="Forged Co", segment="B2B", kyc_token=forged)
    assert res2["status"] == "executed", res2
    with client.TestSessionLocal() as db:
        party = db.query(Party).filter(Party.name == "Forged Co").one()
        assert db.query(IdentityVerification).filter(IdentityVerification.party_id == party.id).count() == 0


def test_a_consumer_from_aadhaar_gets_the_registered_details_and_int13_asks_the_provider(client):
    client.post(f"{K}/connect-simulated")
    out = client.post(f"{K}/lookup", json={"id_type": "aadhaar", "id_number": "2345 6789 0123", "segment": "B2C", "consent": True}).json()
    d = out["details"]
    assert d["id_type"] == "Aadhaar" and d["kyc_status"] == "Verified" and d["first_name"] and d["date_of_birth"]
    assert out["verified"]["id_masked"] == "XXXX XXXX 0123"
    res = run(client, "INT-41", name=out["values"]["name"], phone=out["values"]["phone"], email=out["values"]["email"], kyc_token=out["token"])
    assert res["status"] == "executed", res
    with client.TestSessionLocal() as db:
        party = db.query(Party).filter(Party.name == out["values"]["name"]).order_by(Party.id.desc()).first()
        assert db.query(IdentityVerification).filter(IdentityVerification.party_id == party.id).one().status.value == "verified"
        party_id = party.id
    # INT-13 on the same customer: the connected provider decides (a number with no record is rejected)
    ok = run(client, "INT-13", party_id=party_id, provider="DigiLocker", id_type="aadhaar", id_number="234567890123")
    bad = run(client, "INT-13", party_id=party_id, provider="DigiLocker", id_type="aadhaar", id_number="234567890000")
    with client.TestSessionLocal() as db:
        rows = db.query(IdentityVerification).filter(IdentityVerification.party_id == party_id).order_by(IdentityVerification.id).all()
        assert [r.status.value for r in rows][-2:] == ["verified", "rejected"], (ok, bad)
        assert "KYC provider" in rows[-2].detail
