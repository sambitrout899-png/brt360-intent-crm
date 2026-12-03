"""The autopilot: a business question and what to do about each record it finds, in one sentence - read, the records
found, the action planned once and run record by record; safe steps run alone, the rest wait for one click
(orchestration/autopilot.py, orchestration/autonomy.py). And our own model hands what it can't do to the stronger
external model (llm.chat_json_smart)."""

import pytest

from app.crm_core import llm
from app.models.crm import Lead
from app.orchestration import autonomy, autopilot
from tests.test_answers import world  # noqa: F401 - the fixture


def _ask(client, text, **more):
    r = client.post("/api/assistant/understand", json={"text": text, **more})
    assert r.status_code == 200, r.text
    return r.json()


def _run(client, task, mode="execute", **more):
    r = client.post("/api/assistant/task/run", json={"task": task, "mode": mode, **more})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("text, question, action", [
    ("Customers at high risk of churning: open a retention ticket for each", "Show me Customers at high risk of churning?", "open a retention ticket"),
    ("For each prospect created today, generate a lead", "Show me prospect created today?", "generate a lead"),
    ("Send a duplicate bill to every customer with overdue invoices", "Show me customer with overdue invoices?", "Send a duplicate bill"),
    ("Find the open tickets of Acme and assign them to Ravi", "Show me open tickets of Acme?", "assign to Ravi"),
    ("Which prospects were created today? Generate a lead for each of them", "Which prospects were created today?", "Generate a lead"),
])
def test_a_question_and_its_action_are_read_apart(text, question, action):
    assert autopilot.split(text) == (question, action)


@pytest.mark.parametrize("text", [
    'Create a new Prospect "Globex" with address "5 MG Road" - add a lead for a product "Fiber 500 Bundle" - auto qualify the lead',
    "Add prospect Globex: ops@globex.com, then generate a lead for them",
    "Approve quote 5, then generate the proposal",
    "How many prospects were created today?",
    "Which customers are at risk of churning?",
])
def test_chains_and_plain_questions_are_not_tasks(text):
    assert autopilot.split(text) is None


def test_the_autonomy_policy():
    assert autonomy.step_risk("INT-46")[0] == autonomy.AUTO  # a lead: recorded, safe
    assert autonomy.step_risk("INT-10")[0] == autonomy.AUTO  # a ticket
    assert autonomy.step_risk("INT-84") == (autonomy.CONFIRM, "runs a bill")  # money
    assert autonomy.step_risk("INT-61")[0] == autonomy.CONFIRM  # cancels
    assert autonomy.step_risk("INT-22")[0] == autonomy.CONFIRM  # to the customer
    assert autonomy.step_risk("INT-17", text="approve the lead")[0] == autonomy.CONFIRM  # a decision ...
    assert autonomy.step_risk("INT-17", text="auto approve the lead")[0] == autonomy.AUTO  # ... unless asked to make it automatically
    assert autonomy.step_risk("INT-107", {"asset_operation": "terminate"})[0] == autonomy.CONFIRM
    assert autonomy.step_risk("FLOW-12", label="Our process")[0] == autonomy.CONFIRM  # not known to be safe
    risk = autonomy.annotate([{"n": 1, "intent_type": "INT-46", "label": "Generate a lead"}], targets=autonomy.AUTO_LIMIT + 1)
    assert risk["level"] == autonomy.CONFIRM and "more than" in risk["reasons"][0]


def _business(client):
    """The fixture's prospects of today are consumers - a consumer is sold through the B2C order journey, not leads."""
    from app.models.crm import Party, PartyProfile

    with client.TestSessionLocal() as db:
        for p in db.query(Party).filter(Party.name.like("Today Prospect %")):
            db.query(PartyProfile).filter(PartyProfile.party_id == p.id).update({"segment": "B2B"})
        db.commit()


def test_a_safe_task_is_found_planned_and_run_for_every_record(client, world):  # noqa: F811
    _business(client)
    out = _ask(client, "Prospects created today: generate a lead for each")
    assert out["route"] == "task", out
    task = out["task"]
    assert task["total"] == 3 and {t["title"] for t in task["targets"]} == {f"Today Prospect {i}" for i in range(3)}
    assert [s["intent_type"] for s in task["steps"]] == ["INT-46"] and task["auto"], task
    assert not task["steps"][0]["entities"].get("party_id")  # the first record's id is not baked into the plan
    assert "runs straight away" in out["why"]

    rehearsed = _run(client, task, "rehearse")
    assert rehearsed["status"] == "rehearsed" and rehearsed["done"] == 3, [r["message"] for r in rehearsed["results"]]
    with client.TestSessionLocal() as db:
        assert db.query(Lead).count() == 0 or all(lead.party_id not in {t["id"] for t in task["targets"]} for lead in db.query(Lead))

    done = _run(client, task, journal_id=out["journal_id"])
    assert done["status"] == "done" and done["done"] == 3, done
    with client.TestSessionLocal() as db:
        assert {lead.party_id for lead in db.query(Lead)} >= {t["id"] for t in task["targets"]}
    journal = client.get("/api/assistant/journal").json()
    assert journal[0]["route"] == "task" and journal[0]["outcome"]["status"] == "done"


def test_a_task_that_costs_money_waits_for_one_click(client, world):  # noqa: F811
    out = _ask(client, "Run a bill for every prospect created today")
    assert out["route"] == "task" and out["task"]["steps"][0]["intent_type"] == "INT-84", out
    task = out["task"]
    assert not task["auto"] and task["risk"]["level"] == "confirm" and "runs a bill" in out["why"]
    held = _run(client, task)
    assert held["status"] == "needs_confirmation" and held["done"] == 0
    # the page can't talk the server out of it: the policy is read again from the steps
    held = _run(client, {**task, "risk": {"level": "auto"}, "auto": True})
    assert held["status"] == "needs_confirmation"


def test_a_question_without_records_to_act_on_stays_a_question(client, world):  # noqa: F811
    out = _ask(client, "How many prospects were created today?")
    assert out["route"] == "answer"


def test_plans_carry_the_policy(client):
    r = client.post("/api/agent/plan", json={"goal": "Add prospect Globex Ltd, then generate a lead for them interested in Fiber 500, then approve the lead"})
    assert r.status_code == 200, r.text
    plan = r.json()
    assert plan["risk"]["level"] == "confirm"
    by_code = {s["intent_type"]: s["risk"] for s in plan["steps"]}
    assert by_code["INT-15"] == "auto" and by_code["INT-17"] == "confirm"


def test_our_own_model_hands_what_it_cant_do_to_the_external_model(monkeypatch):
    local = llm.LlmTarget("local", "brt360-telecom", "local", "http://gpu", 10.0, 1)
    strong = llm.LlmTarget("external", "gpt-4o", "key", None, 30.0, 1)
    monkeypatch.setattr(llm, "resolve", lambda db, tid, live=False: local)
    monkeypatch.setattr(llm, "resolve_strong", lambda db, tid: strong)
    asked = []

    def chat(target, system, user, temperature=0.0, max_tokens=None):
        asked.append(target.provider)
        if target.provider == "local":
            return {"task": False}  # our model couldn't read it
        return {"task": True, "question": "Which customers have overdue invoices?", "action": "Send a duplicate bill"}

    monkeypatch.setattr(llm, "chat_json", chat)
    answer, by = llm.chat_json_smart(None, 1, "s", "u", check=lambda a: a.get("task") is True)
    assert asked == ["local", "external"] and by is strong and answer["action"] == "Send a duplicate bill"

    monkeypatch.setattr(llm, "resolve_strong", lambda db, tid: None)  # escalation off / no key: only our model, and the rules after it
    with pytest.raises(llm.LlmUnavailable):
        llm.chat_json_smart(None, 1, "s", "u", check=lambda a: a.get("task") is True)


def test_escalation_is_a_tenant_setting(client):
    r = client.put("/api/admin/ai-settings", json={"model": "gpt-4o-mini", "provider": "local", "escalate_external": False})
    assert r.status_code == 200 and r.json()["escalate_external"] is False
    r = client.get("/api/admin/ai-settings")
    assert r.json()["escalate_external"] is False and r.json()["escalation_label"] is None
