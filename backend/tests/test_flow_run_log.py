"""Every run of a flow is logged - Flow Studio's run history and the audit trail (orchestration/flow_logs.py) - and
Flow Studio's integration assistant and plain-words view (hub/flow_assist.py, flow_ai.explain)."""

import datetime as dt
import json

from app.models.flows import FlowRunLog
from app.orchestration import flow_logs, flow_runs
from app.timeutils import utcnow

START = {"id": "s", "type": "start", "label": "Start", "config": {}}
END = {"id": "end", "type": "end", "label": "End", "config": {}}


def _flow(client, name, nodes, edges, timing="after", on_error="fail"):
    graph = {"nodes": [START, *nodes, END], "edges": edges}
    flow = client.post("/api/admin/flows", json={"name": name, "entity_type": "party", "trigger_type": "intent", "trigger_intent_type": "INT-15",
                                                  "timing": timing, "on_error": on_error, "graph": graph}).json()
    activated = client.post(f"/api/admin/flows/{flow['id']}/activate")
    assert activated.status_code == 200, activated.text
    return flow


def _prospect(client, name):
    return client.post("/api/intents", json={"text": "x", "structured": {"intent_type": "INT-15", "entities": {"name": name}}}).json()


def _logs(client):
    db = client.TestSessionLocal()
    try:
        return [(r.flow_name, r.outcome, r.undone, r.trigger) for r in db.query(FlowRunLog).order_by(FlowRunLog.id)]
    finally:
        db.close()


def _set(field="credit_rating", value="A"):
    return {"id": "f", "type": "set_field", "label": "Note it", "config": {"field": f"record.{field}", "value": value}}


def test_a_completed_run_is_in_the_studio_history_and_the_audit_trail(client):
    flow = _flow(client, "Note new prospects", [_set()], [{"id": "e1", "source": "s", "target": "f", "label": ""},
                                                          {"id": "e2", "source": "f", "target": "end", "label": ""}])
    done = _prospect(client, "Logged Co")
    assert done["status"] == "executed", (done.get("summary"), done.get("error"))
    assert _logs(client) == [("Note new prospects", "completed", False, "intent:INT-15:after")]

    runs = client.get("/api/admin/flow-run-log").json()
    item = runs["items"][0]
    assert runs["stats"]["done"] == 1 and item["status"] == "done" and item["flow_id"] == flow["id"]
    assert item["trigger"].startswith("After “") and item["record"]["entity_type"] == "party" and item["steps"] == 1
    assert item["execution_id"] == done["intent_execution_id"] and item["user"]
    story = client.get(f"/api/admin/flow-run-log/{item['id']}").json()
    assert [s["text"] for s in story["steps_detail"]][0] == "Started" and story["flow_active"]
    assert client.get("/api/admin/flow-run-stats").json()[str(flow["id"])]["runs"] == 1

    # the audit trail lists it next to the intent that set it off - and on its own, under flows
    feed = client.get("/api/audit/feed").json()
    kinds = {i["kind"] for i in feed["items"]}
    assert kinds == {"intent", "flow"} and feed["stats"]["flows"] == 1
    flows_only = client.get("/api/audit/feed", params={"kind": "flows"}).json()
    assert [i["label"] for i in flows_only["items"]] == ["Flow: Note new prospects"]
    assert client.get(f"/api/audit/flow-runs/{item['id']}").json()["flow_name"] == "Note new prospects"
    assert client.get(f"/api/audit/{done['intent_execution_id']}/story").json()["flow_runs"][0]["id"] == item["id"]


def test_a_failed_run_is_kept_and_a_run_it_took_back_is_marked_undone(client):
    _flow(client, "Checks first", [], [{"id": "e1", "source": "s", "target": "end", "label": ""}], timing="before")
    boom = {"id": "t", "type": "throw", "label": "Refuse", "config": {"code": "NOT_TODAY", "message": "Billing is closed"}}
    _flow(client, "Always fails", [boom], [{"id": "e1", "source": "s", "target": "t", "label": ""}])
    done = _prospect(client, "Doomed Co")
    assert done["status"] == "failed"
    logs = _logs(client)
    assert ("Checks first", "completed", True, "intent:INT-15:before") in logs  # it ran, then the intent failed and took it back
    assert ("Always fails", "failed", False, "intent:INT-15:after") in logs  # kept although nothing it did stayed
    failed = client.get("/api/admin/flow-run-log", params={"status": "failed"}).json()["items"]
    assert failed[0]["error"]["code"] == "NOT_TODAY" and "Billing is closed" in failed[0]["summary"]
    assert client.get("/api/admin/flow-run-log", params={"status": "undone"}).json()["total"] == 1


def test_a_simulation_leaves_no_entry(client):
    flow = _flow(client, "Only simulated", [_set()], [{"id": "e1", "source": "s", "target": "f", "label": ""},
                                                      {"id": "e2", "source": "f", "target": "end", "label": ""}])
    assert client.post(f"/api/admin/flows/{flow['id']}/simulate", json={"entities": {}, "result": {}}).status_code == 200
    assert _logs(client) == []


def test_a_paused_run_and_its_continuation_are_two_linked_entries(client):
    wait = {"id": "w", "type": "wait", "label": "An hour", "config": {"amount": "1", "unit": "hours"}}
    _flow(client, "Later", [wait, _set()], [{"id": "e1", "source": "s", "target": "w", "label": ""}, {"id": "e2", "source": "w", "target": "f", "label": ""},
                                            {"id": "e3", "source": "f", "target": "end", "label": ""}])
    _prospect(client, "Patient Co")
    assert _logs(client) == [("Later", "waiting", False, "intent:INT-15:after")]
    assert flow_runs.run_due(client.TestSessionLocal, now=utcnow() + dt.timedelta(hours=2)) == 1
    assert _logs(client)[1] == ("Later", "completed", False, "resume:")
    items = client.get("/api/admin/flow-run-log").json()["items"]
    assert items[0]["run_id"] == items[1]["run_id"] is not None
    story = client.get(f"/api/admin/flow-run-log/{items[0]['id']}").json()
    assert story["related"][0]["id"] == items[1]["id"] and story["trigger"] == "Continued after the wait"


def test_runs_from_before_the_log_are_read_back_once(client):
    from app.models.intent_log import DomainEvent, IntentExecutionLog

    flow = _flow(client, "Old flow", [_set()], [{"id": "e1", "source": "s", "target": "f", "label": ""},
                                                {"id": "e2", "source": "f", "target": "end", "label": ""}])
    db = client.TestSessionLocal()
    try:
        log = db.query(IntentExecutionLog).first() or IntentExecutionLog(tenant_id=flow.get("tenant_id") or 1, raw_text="old", intent_type="INT-15",
                                                                          entities_json="{}", context_json="{}", plan_json="[]", confidence=1, status="executed",
                                                                          rationale="")
        if log.id is None:
            from app.models.tenant import Tenant

            log.tenant_id = db.query(Tenant).first().id
            db.add(log)
            db.flush()
        db.add(DomainEvent(correlation_id=log.id, event_type="flow.executed", created_at=utcnow() - dt.timedelta(days=2),
                           payload_json=json.dumps({"flow_id": flow["id"], "flow_name": "Old flow", "entity_type": "party", "entity_id": 3, "outcome": "completed"})))
        db.commit()
        tenant_id = log.tenant_id
        assert flow_logs.backfill(db, tenant_id, force=True) == 1
        assert flow_logs.backfill(db, tenant_id, force=True) == 0  # once
    finally:
        db.close()
    items = client.get("/api/admin/flow-run-log", params={"days": 0}).json()["items"]
    assert [(i["flow_name"], i["source"], i["status"]) for i in items] == [("Old flow", "history", "done")]


def test_the_integration_assistant_picks_maps_and_explains(client):
    text = "register the prospect id and number in the billing system and wait for the acknowledgement"
    # nothing set up yet: it proposes the operation on the system the words name - one click creates it
    first = client.post("/api/admin/flows/integration-assist", json={"text": text, "entity_type": "party", "trigger_intent_type": "INT-15"}).json()
    assert first["operation"] is None and first["waits"] and first["proposal"]["connection_code"] == "stub_billing"
    assert first["payload"] == {"prospect_id": "{{record.id}}", "prospect_number": "{{record.brt_id}}"}
    made = client.post("/api/admin/flows/integration-assist/create", json=first["proposal"])
    assert made.status_code == 200, made.text
    assert made.json()["pattern"] == "request_reply" and made.json()["simulated"]

    # with the ready-made operations, the one that registers a customer in billing is picked - and mapped to its contract
    client.post("/api/integration/simulated/operations")
    got = client.post("/api/admin/flows/integration-assist", json={"text": text, "entity_type": "party", "trigger_intent_type": "INT-15"}).json()
    assert got["operation"] in ("BILLING_REGISTER_CUSTOMER", made.json()["code"]), got["candidates"]
    if got["operation"] == "BILLING_REGISTER_CUSTOMER":
        assert got["payload"] == {"customer_id": "{{record.id}}", "customer_number": "{{record.brt_id}}"}
        assert {m["key"] for m in got["mapping"] if not m["include"]} >= {"name"}  # offered, not sent unless asked for
    assert got["step_type"] == "call_api_wait" and any(r["use"] == "{{reply.id}}" for r in got["reply"])
    send_only = client.post("/api/admin/flows/integration-assist", json={"text": "send an sms to the customer, no reply needed"}).json()
    assert send_only["operation"] == "MARKETING_SEND_MESSAGE" and not send_only["waits"]

    graph = {"nodes": [START, {"id": "c", "type": "call_api_wait", "label": "Bill", "config": {"operation": "BILLING_REGISTER_CUSTOMER",
                                                                                               "payload": got["payload"]}}, END],
             "edges": [{"id": "e1", "source": "s", "target": "c", "label": ""}, {"id": "e2", "source": "c", "target": "end", "label": "replied"},
                       {"id": "e3", "source": "c", "target": "end", "label": "expired"}]}
    lines = client.post("/api/admin/flows/explain", json={"entity_type": "party", "trigger_intent_type": "INT-15", "graph": graph}).json()["lines"]
    texts = [line["text"] for line in lines]
    assert texts[0].startswith("After “") and texts[1].startswith("Send customer id") and "wait up to a day" in texts[1]
    assert "When the reply arrives:" in texts and "If no reply comes in time:" in texts
