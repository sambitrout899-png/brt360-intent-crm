"""INT-29 changes a prospect's type (B2B/B2C) - it lives on the party profile, not the party row."""
import pytest

from app.crm_core import record_service
from app.models.crm import Party


def _run(client, code, **entities):
    return client.post("/api/intents", json={"text": "", "structured": {"intent_type": code, "entities": entities}}).json()


def _prospect(client, name, segment="B2B"):
    out = _run(client, "INT-15", name=name, segment=segment, email=f"ops@{name.split()[0].lower()}.in")
    assert out["status"] == "executed", out
    return out["result"]["party_id"]


def test_int29_changes_the_prospect_type(client):
    party_id = _prospect(client, "Typeflip Ltd")

    # a B2C prospect needs a mobile and an ID proof - the switch says so until they're there (CRM-BUG-016/017)
    out = _run(client, "INT-29", entity_type="party", entity_id=party_id, fields={"prospect_type": "B2C"})
    assert out["status"] == "failed" and "Mobile number is mandatory" in str(out), out
    out = _run(client, "INT-29", entity_type="party", entity_id=party_id,
               fields={"prospect_type": "B2C", "phone": "98450 12345", "id_type": "Aadhaar", "id_number": "2345 6789 0123"})
    assert out["status"] == "executed", out
    with client.TestSessionLocal() as db:
        assert db.get(Party, party_id).profile.segment == "B2C"

    # the loose "field: value" form and the plain key work too
    out = _run(client, "INT-29", entity_type="party", entity_id=party_id, segment="b2b")
    assert out["status"] == "executed", out
    with client.TestSessionLocal() as db:
        assert db.get(Party, party_id).profile.segment == "B2B"

    # the record panel offers it as a B2B/B2C choice
    record = client.get(f"/api/records/party/{party_id}").json()
    assert "segment" in record["updatable_core_fields"], record
    assert record["core_fields"]["segment"] == "B2B"
    assert record["core_field_options"]["segment"] == ["B2B", "B2C"]


def test_bad_or_unchanged_prospect_type(client):
    party_id = _prospect(client, "Steady Ltd")
    with client.TestSessionLocal() as db:
        party = db.get(Party, party_id)
        with pytest.raises(ValueError, match="B2B or B2C"):
            record_service.update_fields(db, party.tenant_id, "party", party, {"prospect_type": "wholesale"})
        # an edit form sends every field back - the same type is not a change
        applied = record_service.update_fields(db, party.tenant_id, "party", party, {"segment": "B2B", "phone": "+91 98450 12345"})
        assert "segment" not in applied and party.profile.segment == "B2B"


def test_prospect_type_is_fixed_once_the_party_has_orders(client):
    party_id = _prospect(client, "Ordered Ltd")
    from app.models.accounts import ServiceAccount
    from app.models.orders import BillingAccount, Order

    with client.TestSessionLocal() as db:
        party = db.get(Party, party_id)
        ba = BillingAccount(tenant_id=party.tenant_id, party_id=party.id)
        db.add(ba)
        db.flush()
        sa = ServiceAccount(tenant_id=party.tenant_id, party_id=party.id, billing_account_id=ba.id, name="Ordered HQ")
        db.add(sa)
        db.flush()
        db.add(Order(tenant_id=party.tenant_id, party_id=party.id, service_account_id=sa.id))
        db.flush()
        with pytest.raises(ValueError, match="already has orders"):
            record_service.update_fields(db, party.tenant_id, "party", party, {"segment": "B2C"})
        db.rollback()
