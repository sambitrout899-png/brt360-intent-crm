"""The customer portal: a consumer registers themselves (and becomes a B2C prospect in the standard pathway); a
business gets its sign-in from its Account Manager (a one-time password handed over offline, replaced at the
first sign-in); a portal session sees only that customer's own records, raises tickets through INT-10, and is
refused by every staff API; wrong passwords lock the sign-in."""

from app.models.crm import Party
from app.models.tenant import Tenant

P = "/api/portal"


def _slug(client):
    db = client.TestSessionLocal()
    try:
        return db.query(Tenant).order_by(Tenant.id).first().slug
    finally:
        db.close()


KYC = {"id_type": "PAN", "id_number": "ABCPE1234F"}  # the B2C prospect page makes ID proof mandatory


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_a_consumer_registers_and_becomes_a_prospect(client):
    slug = _slug(client)
    meta = client.get(f"{P}/{slug}").json()
    assert meta["slug"] == slug and meta["phone_required"] and {"id_type", "id_number"} <= {f["key"] for f in meta["signup_fields"]}
    weak = client.post(f"{P}/{slug}/register", json={"name": "Priya Sharma", "email": "priya@example.com", "password": "abc"})
    assert weak.status_code == 400
    made = client.post(f"{P}/{slug}/register", json={"name": "Priya Sharma", "email": "Priya@Example.com", "phone": "9876543210",
                                                      "password": "Sunrise#Garden2026", "marketing_consent": True, "details": KYC})
    assert made.status_code == 200, made.text
    out = made.json()
    assert out["account"]["kind"] == "b2c" and out["account"]["customer"]["segment"] == "B2C" and out["account"]["customer"]["status"] == "prospect"
    db = client.TestSessionLocal()
    try:
        party = db.get(Party, out["account"]["customer"]["id"])
        assert party.email == "priya@example.com" and party.phone
    finally:
        db.close()
    assert client.post(f"{P}/{slug}/register", json={"name": "Priya S", "email": "priya@example.com", "password": "Sunrise#Garden2026"}).status_code == 400

    home = client.get(f"{P}/{slug}/me", headers=_bearer(out["token"])).json()
    assert home["account"]["email"] == "priya@example.com" and home["orders"] == [] and home["services"] == []
    ticket = client.post(f"{P}/{slug}/tickets", headers=_bearer(out["token"]), json={"description": "My broadband drops every evening after 8 pm"})
    assert ticket.status_code == 200, ticket.text
    assert [t["id"] for t in client.get(f"{P}/{slug}/me", headers=_bearer(out["token"])).json()["tickets"]] == [ticket.json()["ticket_id"]]

    again = client.post(f"{P}/{slug}/login", json={"email": "priya@example.com", "password": "Sunrise#Garden2026"})
    assert again.status_code == 200 and again.json()["account"]["customer"]["name"] == "Priya Sharma"


def test_a_business_gets_its_sign_in_from_the_account_manager(client):
    from tests.test_sales_to_order import run

    slug = _slug(client)
    party_id = run(client, "INT-15", name="Portal Business Ltd", email="it@portalbiz.in", segment="B2B")["result"]["party_id"]
    assert client.post(f"{P}/{slug}/register", json={"name": "Portal Business Ltd", "email": "boss@portalbiz.in", "password": "x"}).status_code in (400, 422)
    issued = client.post("/api/portal-admin/accounts", json={"party_id": party_id, "email": "cfo@portalbiz.in", "name": "Ravi Menon"})
    assert issued.status_code == 200, issued.text
    one_time = issued.json()["one_time_password"]
    assert issued.json()["account"]["must_change_password"] and issued.json()["portal_path"] == f"/portal/{slug}"

    signed = client.post(f"{P}/{slug}/login", json={"email": "cfo@portalbiz.in", "password": one_time}).json()
    first = client.get(f"{P}/{slug}/me", headers=_bearer(signed["token"])).json()
    assert first["account"]["must_change_password"] and "orders" not in first  # nothing until the password is theirs
    assert client.post(f"{P}/{slug}/tickets", headers=_bearer(signed["token"]), json={"description": "Link down at the Pune branch office"}).status_code == 403
    changed = client.post(f"{P}/{slug}/password", headers=_bearer(signed["token"]), json={"current": one_time, "new": "Harbour!Lights2026"})
    assert changed.status_code == 200 and not changed.json()["account"]["must_change_password"]
    assert "orders" in client.get(f"{P}/{slug}/me", headers=_bearer(signed["token"])).json()
    assert [a["email"] for a in client.get(f"/api/portal-admin/parties/{party_id}").json()] == ["cfo@portalbiz.in"]

    # a consumer can't be issued a business sign-in
    home = client.post(f"{P}/{slug}/register", json={"name": "Home User", "email": "home@user.in", "phone": "9876500004", "password": "Quiet#River2026", "details": KYC})
    consumer = home.json()["account"]["customer"]["id"]
    assert client.post("/api/portal-admin/accounts", json={"party_id": consumer, "email": "other@user.in"}).status_code == 400


def test_a_portal_session_is_only_ever_the_customers_own(client):
    slug = _slug(client)
    token = client.post(f"{P}/{slug}/register", json={"name": "Asha Kulkarni", "email": "asha.k@example.com", "phone": "9876500002", "password": "Monsoon#Rains2026", "details": KYC}).json()["token"]
    # staff APIs refuse a portal session: the real staff check (the tests' client signs every call in as an admin)
    import pytest
    from fastapi import HTTPException
    from fastapi.security import HTTPAuthorizationCredentials
    from starlette.requests import Request

    from app.auth import get_current_user

    db = client.TestSessionLocal()
    try:
        request = Request({"type": "http", "headers": [], "method": "GET", "path": "/api/parties"})
        with pytest.raises(HTTPException) as refused:
            get_current_user(request, HTTPAuthorizationCredentials(scheme="Bearer", credentials=token), db)
        assert refused.value.status_code == 401
    finally:
        db.close()
    assert client.get(f"{P}/{slug}/me").status_code == 401
    assert client.get(f"{P}/{slug}/me", headers=_bearer("not-a-token")).status_code == 401


def test_wrong_passwords_lock_the_sign_in(client):
    slug = _slug(client)
    client.post(f"{P}/{slug}/register", json={"name": "Lock Test", "email": "lock@example.com", "phone": "9876500003", "password": "Winter#Snow2026", "details": KYC})
    for _ in range(5):
        assert client.post(f"{P}/{slug}/login", json={"email": "lock@example.com", "password": "wrong"}).status_code == 401
    locked = client.post(f"{P}/{slug}/login", json={"email": "lock@example.com", "password": "Winter#Snow2026"})
    assert locked.status_code == 401 and "Too many" in locked.json()["detail"]
