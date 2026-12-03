"""Field engineers are people: users holding the Installer Engineer position and/or the Network Team role. Engineers
recorded without a user (the old sample ones) are retired - never offered, matched or bookable - and their booked,
not-started visits go back to unscheduled. Both the order installation path (Field Service dispatch) and the ticket
path (INT-12) use only the roster; nothing seeds engineers any more."""

from app.crm_core import field_service, fs_roster, fs_schedule, fs_service
from app.models.assurance import Technician, TechnicianAssignment, TroubleTicket, WorkOrder
from app.models.auth import User, UserRole
from app.models.org import AppRole, UserAppRole
from app.models.tenant import Tenant
from app.seed import get_or_create_tenant, get_or_create_user, seed_reference_data

FS = "/api/field-service"


def _tid(db):
    return db.query(Tenant).filter(Tenant.slug == "default").first().id if db.query(Tenant).filter(Tenant.slug == "default").first() else db.query(Tenant).first().id


def test_the_roster_is_the_people_holding_the_position_or_role(client):
    db = client.TestSessionLocal()
    try:
        tid = db.query(User).filter(User.email == "dev.prakash@field.test").one().tenant_id
        # an engineer typed in without a user - like the sample ones seeded before - with a visit booked, not started
        dummy = Technician(tenant_id=tid, name="Sample Engineer", skills="fiber_install,network", region="North", status="available")
        db.add(dummy)
        db.flush()
        ticket = TroubleTicket(tenant_id=tid, category="connectivity_high", severity="high", priority="P2", description="Fibre down")
        db.add(ticket)
        db.flush()
        act = fs_service.create_activity(db, tid, ticket_id=ticket.id)
        wo = db.get(WorkOrder, act.work_order_id)
        db.add(TechnicianAssignment(work_order_id=wo.id, technician_id=dummy.id))
        wo.status = "scheduled"
        # a network team member without the position
        nina = get_or_create_user(db, tenant_id=tid, email="nina@field.test", password="x", name="Nina Network", role=UserRole.agent)
        role = AppRole(tenant_id=tid, name="Network Team", pages="")
        db.add(role)
        db.flush()
        db.add(UserAppRole(user_id=nina.id, role_id=role.id))
        db.commit()

        out = fs_roster.sync(db, tid, force=True)
        db.commit()
        assert "Sample Engineer" in out["retired"] and "Nina Network" in out["added"] and out["visits_released"] == 1
        names = {t.name for t, _ in fs_service.engineers(db, tid)}
        assert names == {"Dev Prakash", "Simran Kaur", "general", "Nina Network"}
        assert db.get(WorkOrder, wo.id).status == "unscheduled"
        assert db.query(TechnicianAssignment).filter(TechnicianAssignment.work_order_id == wo.id).count() == 0
        # the ticket path never matches the retired one, even with the right skill in the right region
        assert field_service.match_technician(db, tid, "fiber_install", "North").name == "Dev Prakash"
        # and it can't be booked
        try:
            fs_schedule.book(db, tid, act.id, dummy.id, "2026-12-01T10:00:00", force=True)
            raise AssertionError("a retired engineer was booked")
        except ValueError as exc:
            assert "not a field engineer" in str(exc)
        db.rollback()

        # both needed: only someone with the position AND the role stays
        fs_roster.save_policy(db, tid, {"match": "both"})
        db.commit()
        assert {t.name for t, _ in fs_service.engineers(db, tid)} == set()
        back = fs_roster.save_policy(db, tid, {"match": "either"})  # saving re-reads the roster: everyone is back
        db.commit()
        assert set(back["last_sync"]["rejoined"]) == {"Dev Prakash", "Simran Kaur", "general", "Nina Network"}
        assert {t.name for t, _ in fs_service.engineers(db, tid)} == {"Dev Prakash", "Simran Kaur", "general", "Nina Network"}
        # leaving the role takes them off the roster
        db.query(UserAppRole).filter(UserAppRole.user_id == nina.id).delete()
        db.commit()
        assert "Nina Network" in fs_roster.sync(db, tid, force=True)["retired"]
        db.commit()
    finally:
        db.close()


def test_the_field_service_api_shows_the_roster_and_refuses_made_up_engineers(client):
    roster = client.get(f"{FS}/roster").json()
    assert {e["name"] for e in roster["engineers"]} == {"Dev Prakash", "Simran Kaur", "general"}
    assert roster["engineers"][0]["positions"] == ["Installer Engineer"] and roster["policy"]["roles"] == ["Network Team"]
    refused = client.post(f"{FS}/engineers", json={"name": "Somebody"})
    assert refused.status_code == 400 and "Installer Engineer" in refused.text
    saved = client.put(f"{FS}/roster", json={"positions": ["Installer Engineer", "Field Technician"], "roles": ["Network Team"], "match": "either"})
    assert saved.status_code == 200 and saved.json()["policy"]["positions"] == ["Installer Engineer", "Field Technician"]
    assert client.put(f"{FS}/roster", json={"positions": [], "roles": []}).status_code == 400
    names = {e["name"] for e in client.get(f"{FS}/engineers").json()}
    assert names == {"Dev Prakash", "Simran Kaur", "general"}


def test_a_new_organization_gets_no_sample_engineers(client):
    db = client.TestSessionLocal()
    try:
        tenant = get_or_create_tenant(db, "fresh-org", "Fresh Org")
        seed_reference_data(db, tenant.id)
        db.commit()
        assert db.query(Technician).filter(Technician.tenant_id == tenant.id).count() == 0
        assert fs_service.engineers(db, tenant.id) == []
    finally:
        db.close()
