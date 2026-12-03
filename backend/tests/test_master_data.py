"""Admin -> Master data (crm_core/master_data.py): an administrator corrects every value of a prospect / customer,
contact, billing profile, address or premises - whatever state the record is in - with the record's own rules
kept and every change remembered. Transactions are refused: they change through their processes."""

from app.crm_core import comm_service
from app.models.comms import CmBillingProfile
from app.models.crm import Party
from test_account_hierarchy import _tata
from test_prospect_type_update import _prospect, _run

MD = "/api/admin/master-data"


def _put(client, kind, rid, reason="", **fields):
    return client.put(f"{MD}/{kind}/{rid}", json={"fields": fields, "reason": reason})


def _fields(view):
    return {f["key"]: f for s in view["sections"] for f in s["fields"]}


def test_an_admin_corrects_every_value_of_a_customer_even_a_locked_one(client):
    party_id = _prospect(client, "Globex Steel")
    # inactive = locked: the ordinary edit (INT-29) refuses it...
    assert _run(client, "INT-31", entity_type="party", entity_id=party_id, action="deactivate")["status"] == "executed"
    locked = _run(client, "INT-29", entity_type="party", entity_id=party_id, fields={"name": "Globex Steel Ltd"})
    assert locked["status"] in ("failed", "needs_review") and "locked" in str(locked).lower(), locked

    # ...the admin's master-data editor shows and changes every value: core, profile, hierarchy and page fields
    view = client.get(f"{MD}/party/{party_id}").json()
    f = _fields(view)
    assert {"name", "segment", "industry", "price_list_id", "account_class", "good_standing", "tax_id", "city"} <= set(f), sorted(f)
    assert view["state"] == "inactive"

    out = _put(client, "party", party_id, reason="Registered name per GST certificate",
               name="Globex Steel Ltd", industry="Manufacturing", city="Pune", tax_id="27AAPFU0939F1ZV", region="West")
    assert out.status_code == 200, out.text
    changed = out.json()["changed"]
    assert changed["name"] == {"label": "Name", "from": "Globex Steel", "to": "Globex Steel Ltd"}
    assert {"industry", "city", "tax_id", "region"} <= set(changed)
    hist = client.get(f"{MD}/party/{party_id}").json()["history"]
    assert hist[0]["reason"] == "Registered name per GST certificate" and hist[0]["by"] == "Test Admin"

    # the record's rules still hold - and a refused save keeps nothing
    bad = _put(client, "party", party_id, name="Should not stick", email="not-an-email")
    assert bad.status_code == 422 and "email" in bad.json()["detail"].lower(), bad.text
    bad = _put(client, "party", party_id, tax_id="12345")
    assert bad.status_code == 422, bad.text
    bad = _put(client, "party", party_id, good_standing=False)
    assert bad.status_code == 422 and "Block reason" in bad.json()["detail"], bad.text
    assert _put(client, "party", party_id, good_standing=False, block_reason="Unpaid dues").status_code == 200
    assert _put(client, "party", party_id, name="").status_code == 422
    with client.TestSessionLocal() as db:
        assert db.get(Party, party_id).name == "Globex Steel Ltd"
    # an edit form sends everything back: unchanged values aren't a change
    same = _put(client, "party", party_id, name="Globex Steel Ltd", city="Pune")
    assert same.status_code == 422 and "Nothing changed" in same.json()["detail"]


def test_a_b2c_customer_keeps_its_mandatory_details(client):
    party_id = _prospect(client, "Asha Rao")
    assert _put(client, "party", party_id, segment="B2C").status_code == 422  # no mobile / ID proof yet
    ok = _put(client, "party", party_id, segment="B2C", phone="98450 12345", id_type="Aadhaar", id_number="2345 6789 0123")
    assert ok.status_code == 200, ok.text
    blank = _put(client, "party", party_id, phone="")
    assert blank.status_code == 422 and "mandatory" in blank.json()["detail"], blank.text


def test_contacts_billing_profiles_and_the_hierarchy(client):
    t = _tata(client)
    with client.TestSessionLocal() as db:
        contact_id = comm_service.add_contact(db, 1, {"party_id": t["tata"], "first_name": "Ravi", "last_name": "Kumar",
                                                      "email": "ravi@tatasteel.example"})["contact_id"]
        db.commit()

    # the customer's related master data opens from it
    related = {(r["entity_type"], r["id"]) for r in client.get(f"{MD}/party/{t['tata']}").json()["related"]}
    assert ("contact", contact_id) in related and ("party", t["agg"]) in related

    # a contact
    assert _put(client, "contact", contact_id, phone="12").status_code == 422
    ok = _put(client, "contact", contact_id, title="CIO", phone="+91 98450 12345", preferred_channel="phone")
    assert ok.status_code == 200 and set(ok.json()["changed"]) == {"title", "phone", "preferred_channel"}, ok.text

    # a billing profile - the billing system's rules
    pid = t["profile"]
    bad = _put(client, "billing_profile", pid, payment_method="credit_card")
    assert bad.status_code == 422 and "last 4" in bad.json()["detail"], bad.text
    bad = _put(client, "billing_profile", pid, card_last4="4111111111111111")
    assert bad.status_code == 422, bad.text
    ok = _put(client, "billing_profile", pid, payment_method="credit_card", card_last4="4242", bill_day=5, name="Monthly card bill")
    assert ok.status_code == 422 and "need an email" in ok.json()["detail"], ok.text  # it bills by email - to nobody
    ok = _put(client, "billing_profile", pid, payment_method="credit_card", card_last4="4242", bill_day=5, name="Monthly card bill",
              email="accounts@tatasteel.example")
    assert ok.status_code == 200, ok.text
    with client.TestSessionLocal() as db:
        p = db.get(CmBillingProfile, pid)
        assert (p.payment_method, p.card_last4, p.bill_day, p.name) == ("credit_card", "4242", 5, "Monthly card bill")
    assert _put(client, "billing_profile", pid, prepaid_balance=999).status_code == 422  # kept by billing

    # the hierarchy: moves keep its rules
    bad = _put(client, "party", t["agg"], account_class="service")
    assert bad.status_code == 422 and "move it first" in bad.json()["detail"], bad.text
    bad = _put(client, "party", t["tata"], parent_party_id=t["plant"])
    assert bad.status_code == 422 and "loop" in bad.json()["detail"], bad.text
    moved = _put(client, "party", t["plant"], parent_party_id=t["bill"])  # a service account may sit under its payer
    assert moved.status_code == 200 and moved.json()["changed"]["parent_party_id"]["to"] == "Tata Steel Bill", moved.text
    # the primary contact is one of the account's contacts
    assert _put(client, "party", t["tata"], primary_contact_id=str(contact_id + 99)).status_code == 422


def test_only_admins_and_only_master_data(client):
    party_id = _prospect(client, "Initech")
    agent = client.post("/api/admin/users", json={"email": "agent@default.local", "name": "Ann Agent",
                                                  "password": "Str0ng-Passw0rd!", "role": "agent"}).json()["id"]
    as_agent = {"X-Test-User-Id": str(agent)}
    assert client.get(f"{MD}/party/{party_id}", headers=as_agent).status_code == 403
    assert client.put(f"{MD}/party/{party_id}", json={"fields": {"name": "x"}}, headers=as_agent).status_code == 403

    for kind in ("order", "quote", "opportunity", "lead"):
        r = client.get(f"{MD}/{kind}/1")
        assert r.status_code == 404 and "transaction" in r.json()["detail"], (kind, r.text)
    found = client.get(MD + "/customer", params={"q": "Initech"}).json()
    assert [r["id"] for r in found] == [party_id]
    assert [k["key"] for k in client.get(MD).json()] == ["party", "contact", "billing_profile", "address", "premise"]
