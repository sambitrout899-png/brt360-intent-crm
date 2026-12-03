"""Phone numbers (and emails) are checked wherever an account's contact details are saved - adding a prospect or
consumer, editing the account, a bulk load - and the form says so before anything runs."""
import pytest

from app.crm_core import contact_format
from app.models.crm import Party


@pytest.mark.parametrize("good", ["+91 98450 12345", "9845012345", "080-2345 6789", "(080) 23456789", "+1 (415) 555-0100", "+44 20 7946 0958"])
def test_real_phone_numbers_pass(good):
    assert contact_format.phone_problem(good) is None


@pytest.mark.parametrize("bad", ["abc", "98450abc12", "12345", "+91 98450 12345 67890 1", "0000000000", "98-45", "++919845012345",
                                 "9845012345#", "phone: 9845012345"])
def test_malformed_phone_numbers_are_refused(bad):
    assert contact_format.phone_problem(bad), bad


@pytest.mark.parametrize("bad", ["+91 98450 123456", "+91 98450 1234", "+91 0 98450 1234"])
def test_a_plus_91_number_has_ten_national_digits(bad):
    assert contact_format.phone_problem(bad), bad
    assert contact_format.phone_problem("+91 080 2345 6789") is None  # trunk 0 after +91 tolerated


@pytest.mark.parametrize("good", ["9845012345", "+91 98450 12345", "098450 12345", "919845012345", "+44 7700 900123", "+1 415 555 0100"])
def test_mobile_numbers(good):
    assert contact_format.mobile_problem(good) is None, good


@pytest.mark.parametrize("bad", ["5845012345", "044-2345 6789", "984501234", "98450123456", "0000000000"])
def test_bad_mobile_numbers(bad):
    assert contact_format.mobile_problem(bad), bad


@pytest.mark.parametrize("good", ["ops@phoneful.in", "first.last+crm@mail.example.co.uk", "a_b-c@sub-domain.example.com", "admin@default.local"])
def test_real_emails_pass(good):
    assert contact_format.email_problem(good) is None, good


@pytest.mark.parametrize("bad", ["plainaddress", "a@b", "a@b.c", "a b@c.com", "a@@b.com", "a..b@c.com", ".a@c.com", "a@-c.com",
                                 "a@c..com", "a@c.com.", "a@c_d.com", "x" * 65 + "@c.com", "name@company.123"])
def test_malformed_emails_are_refused(bad):
    assert contact_format.email_problem(bad), bad


def test_identifiers_and_dates():
    ok = {"postal_code": "560 001", "tax_id": "27AAPFU0939F1ZV", "pan": "abcde1234f", "registration_number": "U72900KA2010PTC054321",
          "aadhaar": "2345 6789 0123", "ifsc": "SBIN0001234", "website": "https://www.acme.co.in/about", "date_of_birth": "1990-04-01",
          "first_name": "Mary-Anne", "last_name": "O'Brien", "contact_name": "Dr. R. K. Sharma"}
    assert contact_format.check(ok) == []
    bad = contact_format.check({"postal_code": "05600", "tax_id": "12345", "pan": "ABCD1234F", "aadhaar": "1234 5678 9012",
                                "ifsc": "SBIN1001234", "website": "not a site", "date_of_birth": "2999-01-01", "first_name": "R2D2"})
    assert len(bad) == 8, bad
    # abroad: no Indian formats, a general postal code
    assert contact_format.check({"postal_code": "SW1A 1AA", "tax_id": "GB123456789", "pan": "x"}, context={"country": "UK"}) == []
    # ID number against its type
    assert contact_format.check({"id_number": "K1234567"}, context={"id_type": "Passport"}) == []
    assert contact_format.check({"id_number": "1234"}, context={"id_type": "Aadhaar"})
    # a consumer's phone is their mobile; the alternate must differ
    assert contact_format.check({"phone": "044-2345 6789"}, segment="B2C")
    assert contact_format.check({"phone": "080-2345 6789"}, segment="B2B") == []
    assert contact_format.check({"phone": "9845012345", "alternate_phone": "+91 98450 12345"})
    assert contact_format.check({"alternate_phone": "+91 98450 12345"}, context={"phone": "9845012345"})


def test_users_get_a_real_email(client):
    for bad in ("a@b", "a b@c.com", "a@c..com"):
        r = client.post("/api/admin/users", json={"email": bad, "password": "Long-Enough-Pass-2026!", "name": "Bad Email"})
        assert r.status_code == 422, (bad, r.text)
    r = client.post("/api/admin/users", json={"email": "  good.user@default.local ", "password": "Long-Enough-Pass-2026!", "name": "Good User"})
    assert r.status_code in (200, 201), r.text
    assert r.json()["email"] == "good.user@default.local"
    assert client.post("/api/admin/users", json={"email": "sym@default.local", "password": "Long-Enough-Pass-2026!", "name": "!!!"}).status_code == 422


def _run(client, code, **entities):
    return client.post("/api/intents", json={"text": "", "structured": {"intent_type": code, "entities": entities}}).json()


def test_an_account_cannot_be_saved_with_a_bad_phone_number(client):
    bad = _run(client, "INT-15", name="Phoneless Ltd", phone="98450abc")
    assert bad["status"] == "failed" and "phone number" in str(bad).lower(), bad
    bad_consumer = _run(client, "INT-41", name="Asha Bad", phone="0000000000")
    assert bad_consumer["status"] == "failed", bad_consumer

    good = _run(client, "INT-15", name="Phoneful Ltd", phone="+91 98450 12345", email="ops@phoneful.in")
    assert good["status"] == "executed", good
    party_id = good["result"]["party_id"]

    # editing the account
    from app.crm_core import record_service

    with client.TestSessionLocal() as db:
        party = db.get(Party, party_id)
        with pytest.raises(ValueError, match="Phone"):
            record_service.update_fields(db, party.tenant_id, "party", party, {"phone": "call me"})
        record_service.update_fields(db, party.tenant_id, "party", party, {"phone": " 080-2345 6789 "})
        assert party.phone == "080-2345 6789"

    # the form shows it before anything runs
    prepared = client.post("/api/intents/prepare", json={"intent_type": "INT-15", "entities": {"name": "X Co", "phone": "12ab"}}).json()
    assert any("Phone" in b["message"] for b in prepared["blockers"]), prepared["blockers"]
    assert not prepared["ready"]
    # a consumer needs a mobile number, not a landline
    landline = _run(client, "INT-41", name="Asha Rao", phone="044-2345 6789")
    assert landline["status"] == "failed" and "mobile" in str(landline).lower(), landline
    assert _run(client, "INT-41", name="Asha Rao", phone="98450 12345", email="asha@example.com")["status"] == "executed"
    # page details are checked by what they are
    bad_pin = _run(client, "INT-15", name="Pin Co", segment="B2B", details={"postal_code": "12"})
    assert bad_pin["status"] == "failed" and "PIN code" in str(bad_pin), bad_pin
    with client.TestSessionLocal() as db:
        party = db.get(Party, party_id)
        with pytest.raises(ValueError, match="PAN"):
            record_service.update_fields(db, party.tenant_id, "party", party, {"pan": "12345"})
