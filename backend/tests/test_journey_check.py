"""An action run on its own is checked end to end (orchestration/journey_check.py): out of place in its record's
journey it doesn't run - the user gets the journey's steps; a business administrator may override for that one run,
with consent and a reason, and the override is in the audit trail. In place, it runs and says what comes next."""

from test_deal_revisions import _product
from test_sales_to_order import run

from app.models.auth import UserRole
from app.models.crm import Opportunity
from app.models.intent_log import DomainEvent
from app.seed import get_or_create_user


def _configured(client, company):
    _product(client)
    opp = client.post("/api/intents", json={"text": f"Qualify this lead. company_name: {company}, source: referral, region: North"}).json()
    opp_id = opp["result"]["opportunity_id"]
    done = run(client, "INT-37", opportunity_id=opp_id, offering_name="Fiber 900",
               pricing_attributes={"Bandwidth": "100 Mbps", "Contract term": "36 months"}, technical_attributes={"CPE type": "Cisco"})
    assert done["status"] == "executed", done.get("rationale")
    return opp_id


def _agent(client):
    with client.TestSessionLocal() as db:
        user = get_or_create_user(db, tenant_id=1, email="journey-agent@default.local", password="x-not-used", name="Journey Agent",
                                  role=UserRole.agent)
        db.commit()
        return user.id


def _quote(client, opp_id, user_id=None, override=None):
    body = {"text": "Create a quote", "structured": {"intent_type": "INT-05", "entities": {"opportunity_id": opp_id, "offering_name": "Fiber 900"}}}
    if override:
        body["journey_override"] = override
    headers = {"X-Test-User-Id": str(user_id)} if user_id else {}
    return client.post("/api/intents", json=body, headers=headers).json()


def test_an_action_out_of_its_journey_is_held_with_the_journey_to_run(client):
    opp_id = _configured(client, "Journey Fibre")
    agent_id = _agent(client)
    with client.TestSessionLocal() as db:  # the agent's own deal
        from app.crm_core import lifecycle_service

        lifecycle_service.get_meta(db, 1, "opportunity", opp_id).owner_user_id = agent_id
        db.commit()
    held = _quote(client, opp_id, user_id=agent_id)
    # the quote refuses on its own here - its own reason, with the journey that gets it there
    assert held["status"] == "failed" and "Presales" in held["rationale"], held.get("rationale")
    j = held["journey"]
    assert not j["in_journey"] and j["record"]["stage"] == "configured" and "Configured" in j["issues"][0]
    assert [b["intent_type"] for b in j["before"]] == ["INT-38", "INT-18"]  # Presales, then feasibility
    assert [s["intent_type"] for s in j["steps"]] == ["INT-38", "INT-18", "INT-05"]  # the end-to-end way, for the agent
    assert not j["can_override"]  # an agent can't override
    # an agent's consent is not enough
    again = _quote(client, opp_id, user_id=agent_id, override={"consent": True, "reason": "customer insists"})
    assert again["status"] == "failed" and not again["journey"].get("overridden")
    with client.TestSessionLocal() as db:
        assert db.get(Opportunity, opp_id).stage.value == "configured"  # nothing changed


def test_a_business_admin_overrides_with_consent_and_it_is_audited(client):
    opp_id = _configured(client, "Override Fibre")
    held = _quote(client, opp_id)
    assert held["status"] == "failed" and held["journey"]["can_override"]
    assert held["journey"]["place_at"] == "feasible"
    # consent without a reason is refused by the request itself
    assert client.post("/api/intents", json={"text": "x", "structured": {"intent_type": "INT-05", "entities": {"opportunity_id": opp_id}},
                                             "journey_override": {"consent": True, "reason": ""}}).status_code == 422
    done = _quote(client, opp_id, override={"consent": True, "reason": "feasibility confirmed offline by Presales"})
    assert done["status"] == "executed", done.get("rationale")
    assert done["journey"]["overridden"] and "override" in done["summary"]
    with client.TestSessionLocal() as db:
        assert db.get(Opportunity, opp_id).stage.value == "quoted"
        ev = db.query(DomainEvent).filter(DomainEvent.correlation_id == done["intent_execution_id"], DomainEvent.event_type == "journey.override").one()
        assert "offline" in ev.payload_json and "Presales" in ev.payload_json and '"placed_at": "feasible"' in ev.payload_json


def test_a_custom_record_moved_past_its_process_is_guided_and_overridable(client):
    from test_custom_record_types import _party, _site_survey

    _site_survey(client)
    states = [{"code": c, "label": c.title(), "editable": c != "completed", "is_terminal": False} for c in ("open", "scheduled", "completed")]
    transitions = [{"from_state": "open", "to_state": "scheduled", "action": "schedule", "intent_type": None, "allowed_roles": ""},
                   {"from_state": "scheduled", "to_state": "completed", "action": "complete", "intent_type": None, "allowed_roles": ""}]
    assert client.put("/api/admin/state-models/x_site_survey", json={"name": "Survey", "states": states, "transitions": transitions}).status_code == 200
    made = run(client, "INT-151", record_type="Site Survey", record_name="Roof", parent_ref=_party(client), record_fields="survey date=2026-12-01")
    assert made["status"] == "executed", made.get("rationale")
    number = made["result"]["number"]

    jump = run(client, "INT-153", record_ref=number, record_state="completed")
    assert jump["status"] == "failed" and "Scheduled" in jump["rationale"], jump.get("rationale")
    j = jump["journey"]
    assert j["record"]["stage"] == "open" and "Scheduled" in j["issues"][0]
    assert [s["entities"].get("record_state") for s in j["steps"]] == ["scheduled", "completed"]
    body = {"text": "Complete it", "structured": {"intent_type": "INT-153", "entities": {"record_ref": number, "record_state": "completed"}},
            "journey_override": {"consent": True, "reason": "surveyed before the visit was booked"}}
    done = client.post("/api/intents", json=body).json()
    assert done["status"] == "executed" and done["result"]["to_state"] == "completed", done.get("rationale")
    # locked now (completed isn't editable): an edit is held too, and an override lets it through
    edit = run(client, "INT-152", record_ref=number, record_fields="floors=4")
    assert edit["status"] in ("failed", "journey_check") and "locked" in edit["journey"]["issues"][0]
    body = {"text": "fix floors", "structured": {"intent_type": "INT-152", "entities": {"record_ref": number, "record_fields": "floors=4"}},
            "journey_override": {"consent": True, "reason": "typo in the survey report"}}
    assert client.post("/api/intents", json=body).json()["status"] == "executed"


def test_an_action_in_its_place_runs_and_says_what_comes_next(client):
    opp_id = _configured(client, "Inline Fibre")
    sent = run(client, "INT-38", opportunity_id=opp_id, address="12 King Fahd Road")
    assert sent["status"] == "executed"
    assert run(client, "INT-18", opportunity_id=opp_id, decision="feasible")["status"] == "executed"
    quote = _quote(client, opp_id)
    assert quote["status"] == "executed", quote.get("rationale")
    j = quote["journey"]
    assert j["in_journey"] and not j["issues"] and any("Quoted" in e for e in j["effects"])
