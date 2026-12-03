"""The Page Designer studio: a page is edited as a draft (users keep the published version), published as a new version
with a note of what changed, compared and rolled back; pages join change-control workspaces and go live with a release;
the record's ER model drives joined fields and related-record lists; the assistant configures the draft as INT-103."""

from app.models.pages import PageVersion
from test_change_control import _as, _root, _workspace
from test_standard_fulfillment_plans import _order

P = "/api/admin/pages"
KEY = "opportunity"


def _state(client, key=KEY):
    out = client.get(f"{P}/{key}/draft")
    assert out.status_code == 200, out.text
    return out.json()


def _layout(state):
    return (state["draft"] or state["page"])["layout"]


def _keys(layout):
    return [f.get("key") for s in layout["sections"] for f in s["fields"]]


def test_a_draft_is_not_live_until_published_and_every_version_is_kept(client):
    before = _state(client)
    assert before["draft"] is None and before["versions"] == []
    live_keys = _keys(before["page"]["layout"])
    layout = _layout(before)
    moved = layout["sections"][0]["fields"].pop(0)
    layout["sections"].append({"title": "Commercials", "columns": 3, "tab": "Deal", "fields": [{**moved, "mandatory": True}]})

    saved = client.put(f"{P}/{KEY}/draft", json={"layout": layout, "name": "Opportunity (new)"})
    assert saved.status_code == 200, saved.text
    state = saved.json()
    assert state["has_draft"] and state["draft"]["name"] == "Opportunity (new)"
    commercials = next(s for s in state["draft"]["layout"]["sections"] if s["title"] == "Commercials")
    assert commercials["columns"] == 3 and commercials["tab"] == "Deal"
    # users still get the live page
    assert _keys(client.get(f"{P}").json()["pages"][[p["page_key"] for p in client.get(f"{P}").json()["pages"]].index(KEY)]["layout"]) == live_keys

    diff = client.get(f"{P}/{KEY}/diff", params={"before": "live", "after": "draft"}).json()["changes"]
    assert any(c["kind"] == "section" and "Commercials" in c["text"] for c in diff)
    assert any(c["kind"] == "moved" for c in diff)

    out = client.post(f"{P}/{KEY}/publish", json={"note": "Commercials up front"})
    assert out.status_code == 200, out.text
    body = out.json()
    assert body["target"] == "live" and body["version"]["number"] == 2 and "Commercials up front" in body["version"]["note"]
    versions = client.get(f"{P}/{KEY}/versions").json()
    assert [(v["number"], v["status"]) for v in versions] == [(2, "published"), (1, "retired")]  # v1 = as it was before versions
    live = _state(client)
    assert live["draft"] is None and live["live_version"] == 2 and live["page"]["name"] == "Opportunity (new)"
    assert client.post(f"{P}/{KEY}/publish", json={}).status_code == 400  # no draft, nothing to publish

    # roll back: v1 into the draft, publish -> v3 is the old layout
    assert client.post(f"{P}/{KEY}/versions/1/restore").status_code == 200
    assert client.post(f"{P}/{KEY}/publish", json={"note": "Back"}).json()["version"]["number"] == 3
    assert _keys(_state(client)["page"]["layout"]) == live_keys


def test_the_er_model_joined_fields_and_related_lists(client):
    er = client.get(f"{P}/er", params={"entity_type": "party", "depth": 2})
    assert er.status_code == 200, er.text
    model = er.json()
    types = {n["entity_type"] for n in model["nodes"]}
    assert {"party", "order", "lead"} <= types
    assert any(e["from"] == "order" and e["to"] == "party" and e["cardinality"] == "N:1" for e in model["edges"])
    rel = next(r for r in model["relations"] if r["kind"] == "column" and r["entity_type"] == "order" and r["field"] == "party_id")

    # a customer's orders on the customer's page - in the draft, then live
    state = _state(client, "party.B2B")
    layout = _layout(state)
    layout["sections"].append({"title": "Orders", "columns": 1, "fields": [
        {"kind": "related", "relation": rel["key"], "title": "Orders", "columns": ["status", "monthly_price"], "limit": 5}]})
    saved = client.put(f"{P}/party.B2B/draft", json={"layout": layout})
    assert saved.status_code == 200, saved.text
    assert client.put(f"{P}/party.B2B/draft", json={"layout": {"sections": [{"title": "X", "fields": [
        {"kind": "related", "relation": "col:order:nothing"}]}]}}).status_code == 400
    assert client.post(f"{P}/party.B2B/publish", json={}).status_code == 200

    with client.TestSessionLocal() as db:
        order = _order(db, "Fiber500", "B2B", name="Related Orders Co")
        db.commit()
        party_id, order_id = order.party_id, order.id
    form = client.get("/api/pages/party/form", params={"segment": "B2B"}).json()
    element = next(f for s in form["sections"] for f in s["fields"] if f.get("kind") == "related")
    assert element["relation"] == rel["key"] and element["columns"] == ["status", "monthly_price"]
    rows = client.get(f"/api/pages/party/{party_id}/related", params={"relation": rel["key"], "columns": "status,monthly_price"}).json()
    assert rows["total"] == 1 and rows["rows"][0]["id"] == order_id and rows["rows"][0]["values"]["monthly_price"] == 500


def test_the_assistant_configures_the_draft_as_an_intent(client):
    plan = client.post(f"{P}/order/assist/plan", json={"message": "show the customer's name; put the Order section on the Main tab"})
    assert plan.status_code == 200, plan.text
    ops = plan.json()["ops"]
    assert any(o["op"] == "add_joined_field" for o in ops) and any(o["op"] == "set_tab" for o in ops), ops

    applied = client.post(f"{P}/order/assist/apply", json={"ops": ops, "message": "show the customer's name"})
    assert applied.status_code == 200, applied.text
    state = applied.json()["state"]
    assert state["has_draft"] and state["live_version"] is None  # in the draft - not live
    joined = [k for k in _keys(state["draft"]["layout"]) if k and k.startswith("customer") or k and "name" in k]
    assert joined, _keys(state["draft"]["layout"])
    from app.models.intent_log import IntentExecutionLog

    with client.TestSessionLocal() as db:
        assert db.query(IntentExecutionLog).order_by(IntentExecutionLog.id.desc()).first().intent_type == "INT-103"

    # "publish" goes live
    more = client.post(f"{P}/order/assist/plan", json={"message": "publish"}).json()["ops"]
    assert more == [{"op": "publish"}]
    done = client.post(f"{P}/order/assist/apply", json={"ops": more, "message": "publish"}).json()["state"]
    assert done["has_draft"] is False and done["live_version"] == 2


def test_a_live_change_by_intent_is_versioned(client):
    out = client.post("/api/intents", json={"text": "", "structured": {"intent_type": "INT-103", "entities": {
        "page": "lead", "instruction": "add Referral code as text in Basics"}}}).json()
    assert out.get("status") == "executed", out
    with client.TestSessionLocal() as db:
        key = out["result"]["page_key"] if out.get("result") else next(k for (k,) in db.query(PageVersion.page_key).distinct())
        rows = db.query(PageVersion).filter(PageVersion.page_key == key).order_by(PageVersion.number).all()
        assert [(r.number, r.source) for r in rows] == [(1, "baseline"), (2, "intent")]


def test_a_page_published_in_a_workspace_goes_live_with_the_release(client):
    root = _root(client)
    ws = _workspace(client, root, "Quote page rework")
    state = _state(client, "quote")
    layout = _layout(state)
    layout["sections"][0]["title"] = "Quote basics"
    assert client.put(f"{P}/quote/draft", json={"layout": layout}, headers=_as(root, ws)).status_code == 200
    out = client.post(f"{P}/quote/publish", json={"note": "rename"}, headers=_as(root, ws))
    assert out.status_code == 200, out.text
    assert out.json()["target"] == "workspace"
    after = _state(client, "quote")
    assert after["page"]["layout"]["sections"][0]["title"] != "Quote basics"  # not live yet
    assert after["lock"] and after["lock"]["workspace_id"] == ws
    # locked: a direct publish is refused while the workspace holds the page
    client.put(f"{P}/quote/draft", json={"layout": layout})
    refused = client.post(f"{P}/quote/publish", json={})
    assert refused.status_code == 409 and "locked" in refused.json()["detail"]
    client.delete(f"{P}/quote/draft")

    assert client.post(f"/api/admin/change/workspaces/{ws}/submit", headers=_as(root)).status_code == 200
    rel = client.post("/api/admin/change/releases", json={"name": "Pages", "workspace_ids": [ws]}).json()
    deployed = client.post(f"/api/admin/change/releases/{rel['id']}/deploy")
    assert deployed.status_code == 200, deployed.text
    live = _state(client, "quote")
    assert live["page"]["layout"]["sections"][0]["title"] == "Quote basics"
    assert any(v["source"] == "release" for v in live["versions"])
    back = client.post(f"/api/admin/change/releases/{rel['id']}/rollback")
    assert back.status_code == 200, back.text
    assert _state(client, "quote")["page"]["layout"]["sections"][0]["title"] != "Quote basics"


def test_the_assistant_survives_whatever_shape_the_model_answers_in(client, monkeypatch):
    """A model's ops come in every shape - keys as objects, lists as strings, unknown ops, columns in words. The plan
    is cleaned (one preview line per op), applying refuses rather than fails, and the studio never sees a 500."""
    from types import SimpleNamespace

    from app.crm_core import llm

    weird = {"reply": {"text": "not a string"}, "ops": [
        "not an op", {"op": "fly_to_the_moon"}, {"op": "Set Tab", "section": ["Basics"], "tab": 7},
        {"op": "set_columns", "section": "Basics", "columns": "three"},
        {"op": "add_related_list", "relation": {"key": "nope"}, "columns": "status, date"},
        {"op": "add_joined_field", "via": "party_id -> nowhere", "field": {"key": "segment"}},
        {"op": "mandatory", "key": {"key": "name"}, "section": {"title": "x"}},
        {"op": "add_field", "key": "x_weird", "label": None, "values": "a, b", "data_type": "picklist", "mandatory": "yes"},
        {"op": "roles", "roles": "Sales, Nobody", "mode": "add"},
    ]}
    monkeypatch.setattr(llm, "resolve", lambda *a, **k: SimpleNamespace(label="own model (test)"))
    monkeypatch.setattr(llm, "chat_json", lambda *a, **k: weird)

    out = client.post(f"{P}/{KEY}/assist/plan", json={"message": "do it all", "conversation": [{"role": "user", "text": "hi"}],
                                                      "layout": {"sections": "broken"}})
    assert out.status_code == 200, out.text
    plan = out.json()
    assert plan["engine"] == "ai" and isinstance(plan["reply"], str) and plan["ops"]
    assert len(plan["preview"]) == len(plan["ops"]) and all(isinstance(x, str) for x in plan["preview"])
    assert plan["problems"]  # what the page can't take is said, not dropped silently

    from app.crm_core.page_service import normalize_ops

    cleaned = normalize_ops(weird["ops"])
    assert [o["op"] for o in cleaned] == ["set_tab", "set_columns", "add_related_list", "add_joined_field", "mandatory", "add_field", "roles"]
    assert cleaned[1]["columns"] == 3 and cleaned[2]["columns"] == ["status", "date"] and cleaned[0]["section"] == "Basics"

    for op in plan["ops"]:  # each one applies or is refused with a reason - never a server error
        done = client.post(f"{P}/{KEY}/assist/apply", json={"ops": [op], "message": "one"})
        assert done.status_code in (200, 400), (op, done.text)
    assert client.post(f"{P}/{KEY}/assist/apply", json={"ops": [{"op": "set_columns", "section": "Basics", "columns": "x"}]}).status_code in (200, 400)


def _plan(client, message, key=KEY, conversation=None):
    out = client.post(f"{P}/{key}/assist/plan", json={"message": message, "conversation": conversation or []})
    assert out.status_code == 200, out.text
    return out.json()


def test_the_assistant_reads_numbered_requests_with_er_joins_and_context(client):
    """The request from the studio screenshot: a numbered list, a new section and a named field that shows a value two
    records up (opportunity -> lead -> customer : BRT ID) - placed in the section just added - and it applies."""
    plan = _plan(client, '1- Add a new section "Customer Info" 2- Add a new field "Customer No" and show the customer number of the lead')
    assert plan["not_understood"] == [] and plan["problems"] == [], plan
    assert plan["ops"] == [
        {"op": "add_section", "title": "Customer Info"},
        {"op": "add_joined_field", "label": "Customer No", "via": ["lead_id", "party_id"], "field": "brt_id", "section": "Customer Info"},
    ]
    assert len(plan["preview"]) == 2
    done = client.post(f"{P}/{KEY}/assist/apply", json={"ops": plan["ops"], "message": "customer no"})
    assert done.status_code == 200, done.text
    section = next(s for s in done.json()["state"]["draft"]["layout"]["sections"] if s["title"] == "Customer Info")
    assert [f["key"] for f in section["fields"]] == ["customer_no"]


def test_the_assistant_understands_many_ways_of_saying_it(client):
    cases = {
        "show the lead's customer's segment": ("add_joined_field", "segment"),
        "add the customer number of the lead as Cust Ref": ("add_joined_field", "brt_id"),
        "add a field Lead Source that shows the source of the lead": ("add_joined_field", "source"),
        "bring in the lead's budget": ("add_joined_field", "budget"),
    }
    for message, (op, field) in cases.items():
        plan = _plan(client, message)
        assert plan["ops"] and plan["ops"][0]["op"] == op and plan["ops"][0].get("field") == field, (message, plan)

    # several steps, "it" and a section carried along
    plan = _plan(client, "add a section Commercials with 3 columns; add a field PO Number; make it mandatory\nput the Commercials section on a Deal tab")
    kinds = [o["op"] for o in plan["ops"]]
    assert kinds == ["add_section", "add_field", "set_tab"], plan
    assert plan["ops"][0]["columns"] == 3 and plan["ops"][1]["mandatory"] is True and plan["ops"][1]["section"] == "Commercials"

    # a section with its contents in one sentence
    plan = _plan(client, "Add a section Customer Info with a field Customer No showing the customer number of the lead, and the lead's budget")
    assert [(o["op"], o.get("field"), o.get("section")) for o in plan["ops"]] == [
        ("add_section", None, None), ("add_joined_field", "brt_id", "Customer Info"), ("add_joined_field", "budget", "Customer Info")], plan

    # a question is answered, not turned into changes
    plan = _plan(client, "what can I show from the lead?")
    assert plan["ops"] == [] and "Lead" in plan["reply"] and "Budget" in plan["reply"]

    # what it can't do is said, with the closest thing it can
    plan = _plan(client, "set the Nowhere section to 2 columns")
    assert plan["ops"] == [] and "no section 'Nowhere'" in plan["reply"]


def test_a_model_answer_is_checked_and_sent_back_once_to_fix(client, monkeypatch):
    """The built-in reader can't place something -> the model is asked; a wrong join path is sent back with the
    problem, and the corrected answer is used."""
    from types import SimpleNamespace

    from app.crm_core import llm

    calls = []
    answers = [
        {"ops": [{"op": "add_joined_field", "label": "Q", "via": ["nowhere_id"], "field": "zzz"}], "reply": "first"},
        {"ops": [{"op": "add_joined_field", "label": "Cust Ref", "via": ["lead_id", "party_id"], "field": "brt_id"}], "reply": "Fixed it."},
    ]
    monkeypatch.setattr(llm, "resolve", lambda *a, **k: SimpleNamespace(label="own model (test)"))
    monkeypatch.setattr(llm, "chat_json", lambda target, system, user, **k: calls.append(user) or answers[len(calls) - 1])

    plan = _plan(client, "I'd like the identifier of whoever is buying, taken over from where this deal started")
    assert plan["engine"] == "ai" and plan["reply"].startswith("Fixed it."), plan
    assert plan["ops"][0]["via"] == ["lead_id", "party_id"]
    assert len(calls) == 2 and "could not be done" in calls[1] and "brt_id=BRT ID" in calls[0]


def test_a_join_through_a_link_users_fill_in_is_flagged_and_never_preferred(client):
    """The screenshot's empty "Customer No": joined through a custom "Customer Id" link nobody fills in. The built-in
    path (Lead -> Customer) wins for the assistant, and the user-filled path carries a warning for the designer."""
    made = client.post(f"{P}/fields", json={"entity_type": "opportunity", "label": "Customer Id", "data_type": "lookup", "values": ["party"]})
    assert made.status_code == 200, made.text
    paths = client.get(f"{P}/joins", params={"entity_type": "opportunity"}).json()["paths"]
    custom = next(p for p in paths if p["via"] == [made.json()["key"]])
    builtin = next(p for p in paths if p["via"] == ["lead_id", "party_id"])
    assert custom["filled_by_users"] == ["Customer Id"] and "Empty until Customer Id" in custom["note"]
    assert builtin["filled_by_users"] == [] and paths.index(builtin) < paths.index(custom)

    plan = _plan(client, "add a field Customer No showing the customer number")
    assert plan["ops"][0]["via"] == ["lead_id", "party_id"], plan


def _opportunity_with_customer(client, name="Joined Co"):
    from app.models.crm import Lead, Opportunity, Party

    with client.TestSessionLocal() as db:
        party = Party(tenant_id=1, name=name, party_type="organization")
        db.add(party)
        db.flush()
        lead = Lead(tenant_id=1, party_id=party.id, source="web", owner_name="Test", propensity_score=0.5)
        db.add(lead)
        db.flush()
        opp = Opportunity(tenant_id=1, lead_id=lead.id, name=f"{name} deal")
        db.add(opp)
        db.commit()
        return opp.id, party.id, party.brt_id


def _joined_value(client, entity_type, record_id, key):
    from app.crm_core import joined_fields
    from app.models.custom_fields import CustomFieldDefinition

    with client.TestSessionLocal() as db:
        defn = db.query(CustomFieldDefinition).filter_by(tenant_id=1, entity_type=entity_type, key=key).one()
        return joined_fields.values_of(db, 1, entity_type, record_id, [defn])[key]


def test_a_joined_field_through_an_empty_user_link_falls_back_to_the_built_in_path_and_can_be_remapped(client):
    """The user's "Customer No" (via the custom "Customer Id" link nobody picked) shows the customer's number anyway -
    through Opportunity -> Lead -> Customer - and the picked link wins once someone fills it in."""
    link = client.post(f"{P}/fields", json={"entity_type": "opportunity", "label": "Customer Id", "data_type": "lookup", "values": ["party"]}).json()
    joined = client.post(f"{P}/fields", json={"entity_type": "opportunity", "label": "Customer No", "key": "customer_no", "data_type": "joined",
                                               "via": [link["key"]], "source_field": "brt_id"})
    assert joined.status_code == 200, joined.text
    opp_id, _party_id, brt = _opportunity_with_customer(client)
    assert brt and _joined_value(client, "opportunity", opp_id, "customer_no") == brt

    _other_opp, other_party, other_brt = _opportunity_with_customer(client, "Picked Co")
    from app.models.custom_fields import CustomFieldValue

    with client.TestSessionLocal() as db:
        db.add(CustomFieldValue(tenant_id=1, entity_type="opportunity", field_id=link["id"], entity_id=opp_id, value=str(other_party)))
        db.commit()
    assert _joined_value(client, "opportunity", opp_id, "customer_no") == other_brt

    # re-map it in place: the built-in path
    moved = client.patch(f"{P}/fields/{joined.json()['id']}", json={"via": ["lead_id", "party_id"], "source_field": "brt_id"})
    assert moved.status_code == 200, moved.text
    assert moved.json()["joined"]["via"] == ["lead_id", "party_id"] and moved.json()["label"] == "Customer No"
    assert _joined_value(client, "opportunity", opp_id, "customer_no") == brt
    assert client.patch(f"{P}/fields/{link['id']}", json={"via": ["lead_id"]}).status_code == 400  # not a joined field


def test_deleting_a_custom_field_shows_what_it_affects_takes_consent_and_cleans_every_page(client):
    link = client.post(f"{P}/fields", json={"entity_type": "opportunity", "label": "Customer Id", "data_type": "lookup", "values": ["party"]}).json()
    joined = client.post(f"{P}/fields", json={"entity_type": "opportunity", "label": "Customer No", "key": "customer_no", "data_type": "joined",
                                               "via": [link["key"]], "source_field": "brt_id"}).json()
    # both on the opportunity page, live
    layout = _layout(_state(client))
    layout["sections"][0]["fields"] += [{"key": link["key"]}, {"key": "customer_no", "readonly": True}]
    assert client.put(f"{P}/{KEY}/draft", json={"layout": layout}).status_code == 200
    assert client.post(f"{P}/{KEY}/publish", json={}).status_code == 200
    # the customer's page (draft) lists the opportunities picked through the link
    party_layout = _layout(_state(client, "party.B2B"))
    party_layout["sections"].append({"title": "Picked deals", "columns": 1, "fields": [
        {"kind": "related", "relation": f"lookup:opportunity:{link['key']}", "title": "Picked deals", "columns": ["name"]}]})
    assert client.put(f"{P}/party.B2B/draft", json={"layout": party_layout}).status_code == 200, "related list on the link"
    opp_id, party_id, _ = _opportunity_with_customer(client)
    from app.models.custom_fields import CustomFieldDefinition, CustomFieldValue

    with client.TestSessionLocal() as db:
        db.add(CustomFieldValue(tenant_id=1, entity_type="opportunity", field_id=link["id"], entity_id=opp_id, value=str(party_id)))
        db.commit()

    impact = client.get(f"{P}/fields/{link['id']}/impact").json()
    assert impact["blocked"] is None and impact["values"] == 1
    assert [j["key"] for j in impact["joined"]] == ["customer_no"]
    where = {(p["page_key"], p["where"]) for p in impact["pages"]}
    assert (KEY, "live") in where and ("party.B2B", "draft") in where, impact["pages"]
    assert any("can't be undone" in w for w in impact["warnings"])

    refused = client.delete(f"{P}/fields/{link['id']}")
    assert refused.status_code == 409 and refused.json()["detail"]["impact"]["field"]["key"] == link["key"]
    with client.TestSessionLocal() as db:
        assert db.get(CustomFieldDefinition, link["id"]) is not None  # nothing happened without consent

    done = client.delete(f"{P}/fields/{link['id']}", params={"confirm": "true"})
    assert done.status_code == 200, done.text
    with client.TestSessionLocal() as db:
        assert db.get(CustomFieldDefinition, link["id"]) is None and db.get(CustomFieldDefinition, joined["id"]) is None
        assert db.query(CustomFieldValue).filter_by(field_id=link["id"]).count() == 0
        live = db.query(PageVersion).filter_by(tenant_id=1, page_key=KEY, status="published").one()
        assert live.source == "field_removal" and link["key"] not in live.layout_json and "customer_no" not in live.layout_json
    from app.models.pages import PageLayout

    with client.TestSessionLocal() as db:
        row = db.query(PageLayout).filter_by(tenant_id=1, page_key=KEY).one()
        assert link["key"] not in row.layout_json and "customer_no" not in row.layout_json
        draft = db.query(PageVersion).filter_by(tenant_id=1, page_key="party.B2B", status="draft").one()
        assert "Picked deals" in draft.layout_json and f"lookup:opportunity:{link['key']}" not in draft.layout_json
    assert client.get(f"{P}/{KEY}/draft").status_code == 200 and client.get(f"{P}/party.B2B/draft").status_code == 200
