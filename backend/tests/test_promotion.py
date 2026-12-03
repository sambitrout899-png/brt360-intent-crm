"""Customizations: only administrators commit them, never directly on production; approved changes go from staging to
production by promotion (app/governance.py, orchestration/promotion.py)."""
import pytest

from app.config import get_settings

MAP = "/api/admin/function-map"
MESSAGE_BOX = "I want a message box to be invoked on the screen with a message \"Hello Sambit\" everytime a prospect gets saved"


@pytest.fixture()
def env(monkeypatch):
    """Switch this server between development / staging / production for the test."""
    settings = get_settings()

    def to(name: str, **extra):
        monkeypatch.setattr(settings, "brt_environment", name)
        for k, v in extra.items():
            monkeypatch.setattr(settings, k, v)
    return to


def _user(client, role, email):
    from app.auth import hash_password
    from app.models.auth import User, UserRole

    with client.TestSessionLocal() as db:
        admin = db.query(User).filter(User.role == UserRole.admin).first()
        u = User(tenant_id=admin.tenant_id, email=email, password_hash=hash_password("x" * 12), name=email.split("@")[0], role=UserRole(role))
        db.add(u)
        db.commit()
        db.refresh(u)
        db.expunge(u)
        return u


def _signed(client, user=None):
    """Headers as the real browser sends them - a signed session token (the gate reads it) - plus the test's user pick."""
    from app.auth import create_access_token
    from app.models.auth import User, UserRole

    if user is None:
        with client.TestSessionLocal() as db:
            user = db.query(User).filter(User.role == UserRole.admin).order_by(User.id).first()
            db.expunge(user)
    return {"Authorization": f"Bearer {create_access_token(user)}", "X-Test-User-Id": str(user.id)}


FLOW = {"name": "Welcome call", "entity_type": "party", "trigger_type": "intent", "trigger_intent_type": "INT-15", "timing": "after",
        "graph": {"nodes": [{"id": "n1", "type": "start", "label": "Start", "config": {}},
                            {"id": "n2", "type": "notify", "label": "Box", "config": {"channel": "popup", "audience": "me", "message": "Call them"}},
                            {"id": "n3", "type": "end", "label": "End", "config": {}}],
                  "edges": [{"id": "e1", "source": "n1", "target": "n2", "label": ""}, {"id": "e2", "source": "n2", "target": "n3", "label": ""}]}}


def test_business_users_are_refused_gently_everywhere(client, env):
    env("staging")
    agent = _user(client, "agent", "sales.rep@x.test")
    headers = _signed(client, agent)
    for method, path, body in [("post", "/api/admin/flows", FLOW), ("post", f"{MAP}/versions", {"source": "active"}),
                               ("post", "/api/process-builder/build", {"request": MESSAGE_BOX, "mode": "execute"}),
                               ("put", "/api/admin/pages/party.B2B", {"name": "x"}), ("post", "/api/admin/custom-fields", {"key": "x"})]:
        out = getattr(client, method)(path, json=body, headers=headers)
        assert out.status_code == 403 and "administrators look after" in out.json()["detail"], (path, out.text)
    # the command bar says so too, instead of designing it for them
    said = client.post("/api/assistant/understand", json={"text": MESSAGE_BOX}, headers=headers).json()
    assert said["route"] == "process" and said["needs_admin"] and "administrators look after" in said["why"] and not said.get("blueprint")
    # what they may do is untouched
    assert client.post("/api/intents", headers=headers, json={"text": "x", "structured": {"intent_type": "INT-15", "entities": {"name": "Rep Co"}}}
                       ).json()["status"] == "executed"


DISCOUNT_PROCESS = "Build a new process which Apply for a discount of 10 percent for all quotes for the product Vi Business Broadband"


def test_any_wording_of_a_change_to_the_system_gets_the_gentle_refusal_for_business_users(client, env):
    """Not "not understood": a Credit Controller asking to build a process is told who does that."""
    env("staging")
    controller = _user(client, "agent", "credit.controller@x.test")
    for text in (DISCOUNT_PROCESS, "create an approval rule for quotes above 20% discount", "add a custom field Credit limit to the account page",
                 "set up an automation that emails finance when an invoice is overdue"):
        said = client.post("/api/assistant/understand", json={"text": text}, headers=_signed(client, controller)).json()
        assert said["route"] == "process" and said.get("refused") and "administrators look after" in said["why"], (text, said)
    # their everyday requests aren't caught by it
    said = client.post("/api/assistant/understand", json={"text": "How many prospects were created today?"}, headers=_signed(client, controller)).json()
    assert said["route"] == "answer"


def test_production_refuses_direct_customization_even_for_admins(client, env):
    env("production", staging_url="https://staging.brt360-tech.com")
    headers = _signed(client)
    out = client.post("/api/admin/flows", json=FLOW, headers=headers)
    assert out.status_code == 403 and "production system" in out.json()["detail"] and "staging.brt360-tech.com" in out.json()["detail"]
    assert client.post(f"{MAP}/versions", json={"source": "active"}, headers=headers).status_code == 403
    assert client.post("/api/process-builder/build", json={"request": MESSAGE_BOX, "mode": "execute"}, headers=headers).status_code == 403
    # previews stay open, and so does the daily work
    assert client.post("/api/process-builder/design", json={"request": MESSAGE_BOX}, headers=headers).status_code == 200
    assert client.post("/api/intents", headers=headers, json={"text": "x", "structured": {"intent_type": "INT-15", "entities": {"name": "Live Co"}}}
                       ).json()["status"] == "executed"
    said = client.post("/api/assistant/understand", json={"text": MESSAGE_BOX}, headers=headers).json()
    assert said.get("refused") and "production system" in said["why"] and not said.get("blueprint")
    status = client.get("/api/environment", headers=headers).json()
    assert status["environment"] == "production" and not status["customizable"] and status["refusal"]
    # staging: the same admin may
    env("staging")
    assert client.post("/api/admin/flows", json=FLOW, headers=headers).status_code in (200, 201)


def _second_org(client, slug="prod-twin"):
    """Production's copy of the organization, in this one test database."""
    from app.auth import hash_password
    from app.models.auth import User, UserRole
    from app.models.tenant import Tenant

    with client.TestSessionLocal() as db:
        t = Tenant(name="Production twin", slug=slug)
        db.add(t)
        db.flush()
        db.add(User(tenant_id=t.id, email=f"root@{slug}.test", password_hash=hash_password("x" * 12), name="Prod Root", role=UserRole.admin))
        db.commit()
        return t.id


def test_approved_changes_go_from_staging_to_production_together(client, env, monkeypatch):
    from app.models.auth import User
    from app.models.flows import FlowDefinition
    from app.models.function_map import FunctionMapVersion
    from app.models.intent_catalog import IntentSetting
    from app.orchestration import function_map, promotion

    env("staging", promotion_target_url="https://prod.example", promotion_token="t0ken")
    # on staging: a process through the Process Builder (it runs here, in an active map version) ...
    built = client.post("/api/process-builder/build", json={"request": MESSAGE_BOX, "mode": "execute"})
    assert built.status_code == 200, built.text
    # ... and a direct Flow Studio edit with its own action settings
    flow = client.post("/api/admin/flows", json={**FLOW, "trigger_type": "custom_intent", "trigger_intent_type": None,
                                                 "trigger_phrases": "welcome call"}).json()
    code = f"FLOW-{flow['id']}"
    assert client.put(f"/api/admin/intents/{code}", json={"phrases": ["ring the new customer"], "label": "Welcome call"}).status_code == 200

    over = client.get("/api/admin/promotion").json()
    active = next(v for v in over["versions"] if v["status"] == "active")
    assert over["pending"] is None and over["can_promote"]
    # nothing goes before it is approved; approving needs it running here
    assert client.post("/api/admin/promotion/approve/999999").status_code == 409
    assert client.post(f"/api/admin/promotion/approve/{active['id']}").status_code == 200
    over = client.get("/api/admin/promotion").json()
    assert over["pending"]["id"] == active["id"] and over["contents"]["processes"] == 1 and over["contents"]["flows"] >= 1

    # what travels: the version's designs, and the direct flow - never the flow the version's process built
    with client.TestSessionLocal() as db:
        staging_tid = db.query(User).first().tenant_id
        pkg = promotion.package(db, staging_tid, promotion._approved(db, staging_tid))
    names = [f["name"] for f in pkg["flows"]]
    assert "Welcome call" in names and len(pkg["version"]["picture"]["builds"]) == 1
    built_names = [p["title"] for b in pkg["version"]["picture"]["builds"] for p in b["pieces"]]
    assert not set(built_names) & set(names)
    assert any(i["code"] == "FLOW@Welcome call" for i in pkg["intents"])

    # production (here: a second organization standing in for the production server) takes it
    prod = _second_org(client)
    sent: list[dict] = []

    def fake_post(url, json, headers, timeout):  # staging -> production over HTTPS, short-circuited into this database
        assert url == "https://prod.example/api/promotion/receive" and headers["X-Promotion-Token"] == "t0ken"
        sent.append(json)
        body = {**json["package"], "tenant": "prod-twin"}
        with client.TestSessionLocal() as db:
            out = promotion.receive(db, body, json["dry_run"])

        class R:
            status_code = 200

            def json(self):
                return out
        return R()

    import httpx

    monkeypatch.setattr(httpx, "post", fake_post)
    checked = client.post("/api/admin/promotion/check").json()
    assert checked["dry_run"] and checked["plan"] and not checked["plan"]["problems"], checked
    with client.TestSessionLocal() as db:  # the check kept nothing
        assert function_map._active(db, prod) is None and not db.query(FlowDefinition).filter(FlowDefinition.tenant_id == prod).count()

    done = client.post("/api/admin/promotion/deploy")
    assert done.status_code == 200, done.text
    result = done.json()
    assert result["version"] and "map version" in " ".join(result["created"])
    with client.TestSessionLocal() as db:
        live = function_map._active(db, prod)
        assert live is not None and "from staging" in live.name
        build = function_map._read(live)["builds"][0]
        assert build["status"] == "built" and build["made"]
        welcome = db.query(FlowDefinition).filter(FlowDefinition.tenant_id == prod, FlowDefinition.name == "Welcome call").one()
        # its action settings point at production's own flow id; its phrases travel with the flow
        setting = db.query(IntentSetting).filter(IntentSetting.tenant_id == prod, IntentSetting.code == f"FLOW-{welcome.id}").one()
        assert setting.label == "Welcome call" and "ring the new customer" in welcome.trigger_phrases
        boxes = [f for f in db.query(FlowDefinition).filter(FlowDefinition.tenant_id == prod) if "Hello Sambit" in f.graph_json]
        assert len(boxes) == 1 and boxes[0].is_active
    over = client.get("/api/admin/promotion").json()
    assert over["pending"] is None and over["history"] and next(v for v in over["versions"] if v["id"] == active["id"])["promoted_at"]

    # sent again (approved again later): nothing is built twice, the direct edits just match
    with client.TestSessionLocal() as db:
        v = db.get(FunctionMapVersion, active["id"])
        meta = promotion._meta(v)
        meta.pop("promoted_at")
        promotion._set_meta(v, meta)
        db.commit()
    again = client.post("/api/admin/promotion/deploy").json()
    assert any("already running" in k for k in again["kept"]), again
    with client.TestSessionLocal() as db:
        assert len([f for f in db.query(FlowDefinition).filter(FlowDefinition.tenant_id == prod) if "Hello Sambit" in f.graph_json]) == 1


def test_the_receiving_end_answers_only_production_and_the_token(client, env):
    env("staging", promotion_token="t0ken")
    assert client.post("/api/promotion/receive", json={"package": {}}, headers={"X-Promotion-Token": "t0ken"}).status_code == 404
    env("production", promotion_token="t0ken")
    assert client.post("/api/promotion/receive", json={"package": {}}, headers={"X-Promotion-Token": "nope"}).status_code == 401
    assert client.post("/api/promotion/receive", json={"package": {"format": 99}}, headers={"X-Promotion-Token": "t0ken"}).status_code == 409
    # and production can't approve or deploy - it only receives
    assert client.post("/api/admin/promotion/deploy").status_code == 409
