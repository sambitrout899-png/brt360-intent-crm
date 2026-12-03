"""Admins edit a user's record: name, email, role, a new password, and reactivate a deactivated user -
without ever leaving the organization with no active admin."""
from app.auth import verify_password
from app.models.auth import User, UserRole


def _new_user(client, email="rep@default.local", role="agent"):
    resp = client.post("/api/admin/users", json={"email": email, "password": "Str0ng-Passw0rd!", "name": "Rita Rep", "role": role})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def test_admin_edits_a_users_name_email_role_and_password(client):
    uid = _new_user(client)

    resp = client.patch(f"/api/admin/users/{uid}", json={"name": "Rita Manager", "email": "rita@default.local", "role": "admin"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert (body["name"], body["email"], body["role"]) == ("Rita Manager", "rita@default.local", "admin")

    # only the fields given change
    assert client.patch(f"/api/admin/users/{uid}", json={"role": "viewer"}).json()["name"] == "Rita Manager"

    assert client.patch(f"/api/admin/users/{uid}", json={"password": "N3w-Secret-Phrase!"}).status_code == 200
    with client.TestSessionLocal() as db:
        assert verify_password("N3w-Secret-Phrase!", db.get(User, uid).password_hash)


def test_bad_edits_are_refused(client):
    uid = _new_user(client)
    _new_user(client, email="taken@default.local")

    assert client.patch(f"/api/admin/users/{uid}", json={"email": "taken@default.local"}).status_code == 400
    assert client.patch(f"/api/admin/users/{uid}", json={"email": "not-an-email"}).status_code == 422
    assert client.patch(f"/api/admin/users/{uid}", json={"role": "superuser"}).status_code == 400
    assert client.patch(f"/api/admin/users/{uid}", json={"password": "short"}).status_code == 400
    assert client.patch("/api/admin/users/999999", json={"name": "Nobody"}).status_code == 404
    # nothing was half-saved
    with client.TestSessionLocal() as db:
        assert db.get(User, uid).email == "rep@default.local"


def test_deactivate_and_reactivate(client):
    uid = _new_user(client)
    assert client.patch(f"/api/admin/users/{uid}", json={"is_active": False}).json()["is_active"] is False
    assert client.patch(f"/api/admin/users/{uid}", json={"is_active": True}).json()["is_active"] is True


def test_the_last_active_admin_stays(client):
    with client.TestSessionLocal() as db:
        me = db.query(User).filter(User.email == "test-admin@default.local").one()
        # this test is about the only admin - any other admins of the seed tenant step aside
        for other in db.query(User).filter(User.tenant_id == me.tenant_id, User.role == UserRole.admin, User.id != me.id):
            other.role = UserRole.agent
        db.commit()
        my_id = me.id

    demote = client.patch(f"/api/admin/users/{my_id}", json={"role": "agent"})
    assert demote.status_code == 400 and "only active admin" in demote.json()["detail"], demote.text
    assert client.patch(f"/api/admin/users/{my_id}", json={"is_active": False}).status_code == 400  # not your own account

    # with a second admin, the change is fine
    _new_user(client, email="second@default.local", role="admin")
    assert client.patch(f"/api/admin/users/{my_id}", json={"role": "agent"}).status_code == 200
