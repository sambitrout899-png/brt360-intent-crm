"""Switching off, rolling back and restoring one use case of a committed set
(orchestration/use_case_rollback.py): only what is its own goes, what another
use case shares is kept, conflicts come with fixes, every other use case is
checked for regressions, and restore puts back exactly what was taken."""

import json

from tests.test_use_cases import UC, _docx, _upload

MAP = "/api/admin/function-map"

DOC = [
    "BRT 360 Use Cases - Deal desk",
    "Use case: Big discount review",
    "Business function", "B2B Sales to Order",
    "Actor", "Sales agent",
    "Main flow",
    "1. Sales agent checks feasibility",
    "2. Sales agent generates the quote",
    "Business rules", "Quotes with discount above 25% need approval from the Sales Director",
    "Use case: Won deal follow-up",
    "Business function", "B2B Sales to Order",
    "Actor", "Sales agent",
    "Main flow",
    "1. Sales agent checks feasibility",
    "Notifications", "When a quote is approved, notify the account manager that the quote is cleared",
]


def _live(client):
    out = _upload(client, "desk.docx", _docx(DOC)).json()
    done = client.post(f"{UC}/{out['id']}/commit", json={"activate": True}).json()
    assert done["committed"] and done["status"] == "live", done
    return out["id"], done["version"]["id"]


def _made(client, version_id):
    from app.models.function_map import FunctionMapVersion
    from app.orchestration import function_map

    with client.TestSessionLocal() as db:
        pic = function_map._read(db.get(FunctionMapVersion, version_id))
    return {(m["kind"], m["id"]): m for b in pic.get("builds") or [] for m in b.get("made") or []}, pic


def _active(client, kind, row_id):
    from app.models.approval import ApprovalChainTemplate
    from app.models.flows import FlowDefinition

    with client.TestSessionLocal() as db:
        return bool(db.get({"approval": ApprovalChainTemplate, "flow": FlowDefinition}[kind], row_id).is_active)


def test_one_use_case_is_switched_off_and_restored_without_touching_the_other(client):
    set_id, version_id = _live(client)
    made, _ = _made(client, version_id)
    approvals = [k for k in made if k[0] == "approval"]
    flows = [k for k in made if k[0] == "flow"]
    assert approvals and flows, made
    assert all(_active(client, *k) for k in approvals + flows)

    plan = client.post(f"{UC}/{set_id}/cases/UC-01/rollback-plan", json={}).json()
    assert plan["ready"] and plan["version"]["id"] == version_id and not plan["in_place"], plan
    assert any(r["kind"] == "approval" for r in plan["removes"]), plan["removes"]
    assert not plan["regression"]["broken"] and plan["regression"]["use_cases"] >= 1
    assert client.get(f"{MAP}/versions").json()["active_id"] == version_id  # a plan changes nothing

    done = client.post(f"{UC}/{set_id}/cases/UC-01/rollback", json={"activate": True}).json()
    assert done["done"] and done["activated"] and done["state"] == "off", done
    new_id = done["version"]["id"]
    assert client.get(f"{MAP}/versions").json()["active_id"] == new_id
    # UC-01's approval is off; UC-02's automation still runs
    assert not any(_active(client, *k) for k in approvals)
    assert all(_active(client, *k) for k in flows)
    case = next(c for c in done["set"]["use_cases"] if c["id"] == "UC-01")
    assert case["switch"]["state"] == "off" and done["set"]["switched_off"] == 1
    _, pic = _made(client, new_id)
    assert pic["switched_off"][f"{set_id}:UC-01"]["use_case"] == "UC-01"
    assert any(e.get("key") == f"{set_id}:UC-01" for b in pic["builds"] for e in b.get("off") or [])

    # twice is refused; the set left out of later commits
    assert client.post(f"{UC}/{set_id}/cases/UC-01/rollback", json={}).status_code == 409
    from app.models.use_cases import UseCaseSet
    from app.orchestration import use_cases

    with client.TestSessionLocal() as db:
        s = db.get(UseCaseSet, set_id)
        assert [d["summary"] for d in use_cases.designs(db, s.tenant_id, s.name, json.loads(s.use_cases_json))] == ["Use cases UC-02 on the Functional Map."]

    # restore: exactly what went comes back
    again = client.post(f"{UC}/{set_id}/cases/UC-01/restore-plan").json()
    assert any(p["kind"] == "approval" for p in again["puts"]), again
    back = client.post(f"{UC}/{set_id}/cases/UC-01/restore", json={"activate": True}).json()
    assert back["activated"] and back["state"] == "on", back
    assert all(_active(client, *k) for k in approvals + flows)
    assert "switch" not in next(c for c in back["set"]["use_cases"] if c["id"] == "UC-01")

    # and the version before the switch-off can still be activated - the undo of the undo
    assert client.post(f"{MAP}/versions/{new_id}/activate").status_code in (200, 201)
    assert not any(_active(client, *k) for k in approvals)


def test_a_shared_piece_is_kept_and_a_conflict_offers_its_fix(client):
    from app.models.flows import FlowDefinition
    from app.orchestration import function_map

    set_id, version_id = _live(client)
    made, _ = _made(client, version_id)
    uc2_flow = next(k for k in made if k[0] == "flow")
    # someone wires a Flow Studio flow to start UC-02's automation: switching UC-02 off would strand it
    with client.TestSessionLocal() as db:
        f = db.get(FlowDefinition, uc2_flow[1])
        other = FlowDefinition(tenant_id=f.tenant_id, name="Chained follow-up", entity_type=f.entity_type, trigger_type="intent",
                               trigger_intent_type=f"FLOW-{f.id}", timing="after", graph_json=json.dumps({"nodes": [], "edges": []}), is_active=True)
        db.add(other)
        db.commit()
        other_id = other.id
    plan = client.post(f"{UC}/{set_id}/cases/UC-02/rollback-plan", json={}).json()
    dep = next(c for c in plan["conflicts"] if c["kind"] == "dependents")
    assert dep["default"] == "keep" and {o["value"] for o in dep["options"]} == {"keep", "cascade"}
    assert any("Flow" in k["text"] for k in plan["keeps"])  # the default keeps it running
    # choosing the cascade: both go, and come back together
    cascade = client.post(f"{UC}/{set_id}/cases/UC-02/rollback", json={"activate": True, "resolutions": {dep["id"]: "cascade"}}).json()
    assert cascade["activated"], cascade
    assert not _active(client, "flow", uc2_flow[1]) and not _active(client, "flow", other_id)
    client.post(f"{UC}/{set_id}/cases/UC-02/restore", json={"activate": True})
    assert _active(client, "flow", uc2_flow[1]) and _active(client, "flow", other_id)
    with client.TestSessionLocal() as db:
        assert function_map._active(db, db.get(FlowDefinition, other_id).tenant_id).status == "active"


def test_a_committed_draft_is_changed_in_place_and_the_staged_piece_is_not_built(client):
    out = _upload(client, "desk.docx", _docx(DOC)).json()
    done = client.post(f"{UC}/{out['id']}/commit", json={}).json()
    assert done["status"] == "committed"
    plan = client.post(f"{UC}/{out['id']}/cases/UC-01/rollback-plan", json={}).json()
    assert plan["in_place"] and any(r["kind"] == "staged piece" for r in plan["removes"]), plan
    switched = client.post(f"{UC}/{out['id']}/cases/UC-01/rollback", json={"mode": "rollback"}).json()
    assert switched["in_place"] and switched["state"] == "rolled_back" and switched["version"]["id"] == done["version"]["id"]
    activated = client.post(f"{MAP}/versions/{done['version']['id']}/activate").json()
    kinds = [m["kind"] for b in activated["built"] for m in b["made"]]
    assert "approval" not in kinds and "flow" in kinds, activated["built"]
    restored = client.post(f"{UC}/{out['id']}/cases/UC-01/restore", json={}).json()
    assert restored["state"] == "on"


def test_business_users_and_production_cannot_switch_use_cases(client, monkeypatch):
    from app.config import get_settings
    from tests.test_promotion import _signed

    set_id, _ = _live(client)
    monkeypatch.setattr(get_settings(), "brt_environment", "production")
    refused = client.post(f"{UC}/{set_id}/cases/UC-01/rollback", json={}, headers=_signed(client))
    assert refused.status_code == 403 and "production system" in refused.json()["detail"]
    # the plan stays open - to see what it would do
    assert client.post(f"{UC}/{set_id}/cases/UC-01/rollback-plan", json={}, headers=_signed(client)).status_code == 200
