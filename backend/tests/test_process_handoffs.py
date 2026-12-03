"""Who receives a process's hand-overs (Presales, Sales Ops, CPMO, BSD) is set per process in the Functional Map - in a
map version, live when it is activated, promoted with it - instead of the old Admin -> Process Roles page."""

from app.crm_core import process_service
from app.models.lifecycle import Position
from app.models.process import ProcessRole
from app.models.tenant import Tenant

MAP = "/api/admin/function-map"


def _tenant(db):
    return db.query(Tenant.id).first()[0]


def _position(client, name):
    assert client.post("/api/admin/positions", json={"name": name, "data_scope": "org"}).status_code in (200, 201)


def _b2b(graph):
    return next(p for p in graph["processes"] if p["key"] == "b2b_sto")


def _version_with(client, handoffs, key="b2b_sto"):
    vid = client.post(f"{MAP}/versions", json={"source": "active"}).json()["version"]["id"]
    steps = next(p for p in client.get(f"{MAP}/versions/{vid}").json()["processes"] if p["key"] == key)["steps"]
    saved = client.put(f"{MAP}/versions/{vid}", json={"processes": [{"key": key, "steps": steps, "handoffs": handoffs}]})
    assert saved.status_code == 200, saved.text
    return vid


def test_the_map_shows_who_receives_each_hand_over(client):
    graph = client.get(MAP).json()
    b2b = _b2b(graph)
    assert set(b2b["handoff_specs"]) == {"account_manager", "presales", "sales_ops", "cpmo", "bsd"}
    assert b2b["handoffs"]["presales"] == "Presales" and b2b["handoffs"]["cpmo"] == "CPMO"
    assert "Presales" in graph["org_positions"]
    assert client.get("/api/admin/process-roles").status_code in (404, 405)  # the old page's API is gone


def test_a_version_hands_presales_to_another_position_only_once_activated(client):
    _position(client, "Solutions Team")
    vid = _version_with(client, {"presales": "Solutions Team"})
    with client.TestSessionLocal() as db:  # a draft changes nothing
        assert process_service.role_position(db, _tenant(db), "presales").name == "Presales"
    plan = client.post(f"{MAP}/versions/{vid}/plan").json()
    assert any(c["kind"] == "handoff" and c["role"] == "presales" and c["value"] == "Solutions Team" for c in plan["changes"]), plan["changes"]
    assert client.post(f"{MAP}/versions/{vid}/activate").status_code == 200
    with client.TestSessionLocal() as db:
        t = _tenant(db)
        assert process_service.role_position(db, t, "presales").name == "Solutions Team"
        assert process_service.role_position(db, t, "presales", "b2c").name == "Solutions Team"  # B2C takes B2B's unless it sets its own
        assert process_service.role_position(db, t, "cpmo").name == "CPMO"
    assert _b2b(client.get(MAP).json())["handoffs"]["presales"] == "Solutions Team"


def test_b2c_can_have_its_own_presales(client):
    _position(client, "Home Presales")
    vid = _version_with(client, {"presales": "Home Presales"}, key="b2c")
    assert client.post(f"{MAP}/versions/{vid}/activate").status_code == 200
    with client.TestSessionLocal() as db:
        t = _tenant(db)
        assert process_service.role_position(db, t, "presales", "b2c").name == "Home Presales"
        assert process_service.role_position(db, t, "presales").name == "Presales"


def test_a_position_that_does_not_exist_is_a_problem(client):
    vid = _version_with(client, {"cpmo": "Nobody Here"})
    problems = client.post(f"{MAP}/versions/{vid}/plan").json()["problems"]
    assert any("Nobody Here" in p["text"] for p in problems), problems


def test_the_old_process_roles_choice_is_carried_into_the_map(client):
    _position(client, "Legacy Ops")
    with client.TestSessionLocal() as db:  # chosen on the old page before this release
        t = _tenant(db)
        legacy = db.query(Position).filter(Position.tenant_id == t, Position.name == "Legacy Ops").one()
        row = db.query(ProcessRole).filter(ProcessRole.tenant_id == t, ProcessRole.role_key == "sales_ops").first()
        if row is None:
            db.add(ProcessRole(tenant_id=t, role_key="sales_ops", position_id=legacy.id))
        else:
            row.position_id = legacy.id
        db.commit()
        assert process_service.role_position(db, t, "sales_ops").name == "Legacy Ops"
    assert _b2b(client.get(MAP).json())["handoffs"]["sales_ops"] == "Legacy Ops"
    vid = _version_with(client, {"presales": "Presales"})  # a version that doesn't touch Sales Ops
    assert client.post(f"{MAP}/versions/{vid}/activate").status_code == 200
    with client.TestSessionLocal() as db:
        t = _tenant(db)
        db.query(ProcessRole).filter(ProcessRole.tenant_id == t).delete()
        db.commit()
        assert process_service.role_position(db, t, "sales_ops").name == "Legacy Ops"  # the map in use holds it now
