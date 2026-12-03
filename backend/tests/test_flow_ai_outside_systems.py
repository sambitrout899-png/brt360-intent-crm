"""Flow Studio's "Describe the flow": sending data to an outside system (billing, provisioning ...) drafts an Integration Hub
step - Call API and wait for reply when an acknowledgement is expected - both from the built-in parser and when a model's
draft names a table that doesn't exist (it is repaired, not thrown away)."""

from app.orchestration import flow_ai

PROMPT = ("create a flow which will be called after the prospect is saved - it would publish the prospect Id and number to the "
          "billing system and receive an acknowledgement")
FIELDS = [{"path": "record.id", "label": "Id"}, {"path": "record.brt_id", "label": "BRT ID"}, {"path": "record.name", "label": "Name"},
          {"path": "record.email", "label": "Email"}]
OPS = [{"code": "BILL_ACCOUNT", "name": "Create billing account", "description": "", "pattern": "request_reply", "system": "Billing"},
       {"code": "PROV_ORDER", "name": "Provision", "description": "", "pattern": "request_only", "system": "Provisioning"}]


def _types(draft):
    return [n["type"] for n in draft["nodes"]]


def test_publish_to_billing_and_wait_for_the_acknowledgement():
    trigger, rest = flow_ai.detect_after_intent(PROMPT)
    assert trigger["trigger_intent_type"] == "INT-15"
    draft = flow_ai.heuristic_generate(rest, [], OPS, FIELDS)
    assert _types(draft) == ["start", "call_api_wait", "end"]
    step = draft["nodes"][1]
    assert step["config"]["operation"] == "BILL_ACCOUNT"
    assert step["config"]["payload"] == {"prospect_id": "{{record.id}}", "prospect_number": "{{record.brt_id}}"}
    assert {e["label"] for e in draft["edges"] if e["source"] == step["id"]} == {"replied", "failed", "expired"}
    assert "Could not interpret" not in draft["notes"]

    # no billing operation set up yet: the step is still drafted, and the admin is told to pick one
    draft = flow_ai.heuristic_generate(rest, [], [], FIELDS)
    assert _types(draft) == ["start", "call_api_wait", "end"] and draft["nodes"][1]["config"]["operation"] == ""
    assert "Choose the Integration Hub operation" in draft["notes"]


def test_send_only_and_a_reply_said_separately():
    draft = flow_ai.heuristic_generate("push the customer name and email to the billing system", [], OPS, FIELDS)
    assert _types(draft) == ["start", "call_api", "end"]
    assert draft["nodes"][1]["config"]["payload"] == {"customer_name": "{{record.name}}", "customer_email": "{{record.email}}"}
    # "..., and wait for a confirmation": the step waits - and a send-only operation isn't used for it
    draft = flow_ai.heuristic_generate("send the order id to the provisioning system, and wait for a confirmation", [], OPS, FIELDS)
    assert _types(draft) == ["start", "call_api_wait", "end"] and draft["nodes"][1]["config"]["operation"] == ""


def test_a_model_draft_with_a_made_up_table_is_repaired(monkeypatch):
    graph = {"nodes": [{"id": "n1", "type": "start", "label": "Start", "config": {}},
                       {"id": "n2", "type": "record", "label": "Publish to billing system", "config": {"entity": "billing_system", "operation": "insert",
                                                                                                     "values": {"id": "{{record.id}}"}}},
                       {"id": "n3", "type": "record", "label": "Read prospect", "config": {"entity": "Prospect", "operation": "read", "match": {"id": "{{record.id}}"}}},
                       {"id": "n4", "type": "end", "label": "End", "config": {}}],
             "edges": [{"id": "e1", "source": "n1", "target": "n2", "label": ""}, {"id": "e2", "source": "n2", "target": "n3", "label": ""},
                       {"id": "e3", "source": "n3", "target": "n4", "label": ""}]}
    notes = flow_ai._repair(graph, PROMPT, OPS, FIELDS)
    by_id = {n["id"]: n for n in graph["nodes"]}
    assert by_id["n2"]["type"] == "call_api_wait" and by_id["n2"]["config"]["operation"] == "BILL_ACCOUNT"
    assert by_id["n2"]["config"]["payload"] == {"id": "{{record.id}}"}
    assert by_id["n3"]["config"]["entity"] == "parties"  # "Prospect" is the parties table
    assert any(e["source"] == "n2" and e["label"] == "replied" for e in graph["edges"]) and notes


def test_a_bare_model_draft_gets_names_payload_and_every_branch():
    """What a local model returned: unnamed steps, nothing to send, only the replied branch - and no operation set up."""
    graph = {"nodes": [{"id": "n1", "type": "start", "config": {}}, {"id": "n2", "type": "call_api_wait", "config": {"operation": "", "payload": ""}},
                       {"id": "n3", "type": "end", "config": {}}],
             "edges": [{"id": "e1", "source": "n1", "target": "n2", "label": ""}, {"id": "e2", "source": "n2", "target": "n3", "label": "replied"}]}
    notes = flow_ai._repair(graph, PROMPT, [], FIELDS)
    by_id = {n["id"]: n for n in graph["nodes"]}
    assert by_id["n1"]["label"] == "Start" and by_id["n3"]["label"] == "End"
    assert by_id["n2"]["label"].startswith("Send prospect id, prospect number to Billing")
    assert by_id["n2"]["config"]["payload"] == {"prospect_id": "{{record.id}}", "prospect_number": "{{record.brt_id}}"}
    assert {e["label"] for e in graph["edges"] if e["source"] == "n2"} == {"replied", "failed", "expired"}
    assert any("Admin → Integration Hub → Outbound" in n for n in notes)
    # with a billing operation that replies, it is picked
    graph["nodes"][1]["config"]["operation"] = ""
    flow_ai._repair(graph, PROMPT, OPS, FIELDS)
    assert graph["nodes"][1]["config"]["operation"] == "BILL_ACCOUNT"


def test_ready_made_operations_on_the_simulated_systems_answer(client, monkeypatch):
    from app.crm_core import llm

    body = client.post("/api/integration/simulated/operations").json()
    assert "BILLING_REGISTER_CUSTOMER" in body["added"]
    assert client.post("/api/integration/simulated/operations").json()["added"] == []  # only once
    op = next(o for o in body["operations"] if o["code"] == "BILLING_REGISTER_CUSTOMER")
    assert op["connection"] == "stub_billing" and op["pattern"] == "request_reply"
    # a call to the simulated billing system is acknowledged, without any network
    sent = client.post(f"/api/integration/operations/{op['id']}/send", json={"payload": {"prospect_id": 7, "prospect_number": "BRT-1"}}).json()
    assert sent.get("status") != "failed", sent
    assert "acknowledged" in str(sent)
    # and the draft now picks it by itself
    monkeypatch.setattr(llm, "resolve", lambda *args, **kwargs: None)
    draft = client.post("/api/admin/flows/ai-generate", json={"prompt": PROMPT}).json()
    step = next(n for n in draft["graph"]["nodes"] if n["type"] == "call_api_wait")
    assert step["config"]["operation"] == "BILLING_REGISTER_CUSTOMER", draft["notes"]


def test_ai_generate_endpoint_drafts_the_api_step(client, monkeypatch):
    from app.crm_core import llm

    monkeypatch.setattr(llm, "resolve", lambda *args, **kwargs: None)
    draft = client.post("/api/admin/flows/ai-generate", json={"prompt": PROMPT}).json()
    assert "call_api_wait" in _types(draft["graph"]), draft
    assert draft["trigger"]["trigger_intent_type"] == "INT-15"
