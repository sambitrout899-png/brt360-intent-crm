"""A process built from the Process Builder always lands on steps of the Functional Map.

The user's "Orders above $10k need sales director approval" showed "0 steps": the approval acts before the order
stage "activating", and no step of the order's lifecycle leads INTO that stage (orders get there through order
capture and fulfilment) - so the map found nowhere to put it. Now it is placed at the step that moves the order on
from that stage, or the step that makes the order; and a process already on the map with no steps gets them from
what was built for it."""

import json

from app.models.approval import ApprovalChainTemplate
from app.orchestration import function_map, process_builder

TEXT = "Orders above $10k need sales director approval"
ANSWERS = {"c1.approver.0": "new:Sales Director", "c1.record_type": "om_order"}


def _built(client):
    bp = client.post("/api/process-builder/design", json={"request": TEXT, "answers": ANSWERS}).json()
    assert not bp["questions"] and [c["kind"] for c in bp["components"]] == ["approval"], bp
    built = client.post("/api/process-builder/build", json={"request": TEXT, "steps": bp["steps"], "answers": bp["answers"], "mode": "execute",
                                                           "graphs": {}, "placement": {"mode": "new", "label": TEXT}}).json()
    assert built["status"] == "built", built
    return built


def test_a_stage_approval_with_no_amount_lands_where_the_order_moves_on(client):
    text = "Orders need sales director approval before activation"
    bp = client.post("/api/process-builder/design", json={"request": text, "answers": {"c1.approver.0": "new:Sales Director", "c1.state": "activating"}}).json()
    assert not bp["questions"], bp["questions"]
    with client.TestSessionLocal() as db:
        steps = process_builder.process_steps(bp, None, db, 1)
    # no lifecycle step leads into or out of "activating" by name, so it sits at the step that makes the order
    assert steps == ["INT-24"], steps
    with client.TestSessionLocal() as db:
        assert set(steps) <= {n["code"] for n in function_map.current(db, 1)["nodes"]}


def _process(db, label=TEXT):
    return next(p for p in function_map.current(db, 1)["processes"] if p["label"] == label)


def test_amounts_in_any_currency_are_read_and_percentages_are_not():
    band = process_builder._amount_band
    assert band("Orders above $10k need sales director approval") == (10000, None)
    assert band("orders over USD 25,000 need approval") == (25000, None)
    assert band("quotes above 50,000 dollars") == (50000, None)
    assert band("deals over 2m need the CFO") == (2000000, None)
    assert band("orders worth over ₹5 lakh") == (500000, None)
    assert band("orders above Rs 1 crore") == (10000000, None)
    assert band("orders above 10k") == (10000, None)
    assert band("quotes with a discount above 20% need approval") is None
    assert band("orders above 20 need approval") is None  # a bare number is not an amount


def test_an_approval_at_a_stage_no_lifecycle_step_enters_lands_on_the_map(client):
    for state in ("activating", "created", "pending_approval"):
        with client.TestSessionLocal() as db:
            assert process_builder._gate(db, 1, "order", state), state  # never nowhere

    _built(client)
    with client.TestSessionLocal() as db:
        rule = db.query(ApprovalChainTemplate).filter_by(tenant_id=1, entity_type="om_order", is_active=True).order_by(ApprovalChainTemplate.id.desc()).first()
        assert rule.min_amount == 10000 and "$10,000" in rule.name  # the $10k is on the rule, in the currency it was said in
        process = _process(db)
        assert process["steps"] == ["INT-59"], process  # held back at "Submit the order"
        nodes = {n["code"] for n in function_map.current(db, 1)["nodes"]}
        assert set(process["steps"]) <= nodes


def test_a_process_already_on_the_map_with_no_steps_gets_them_from_what_was_built(client):
    _built(client)
    with client.TestSessionLocal() as db:
        key = _process(db)["key"]
        # as it was saved before the fix: the process with no steps, in the map in use and in the active version
        from app.models.function_map import FunctionMapVersion

        v = db.query(FunctionMapVersion).filter_by(tenant_id=1, status="active").one()
        pic = json.loads(v.picture_json)
        for o in pic["processes"]:
            if o["key"] == key:
                o["steps"] = []
        v.picture_json = json.dumps(pic)
        saved = function_map.saved(db, 1)
        for o in saved.get("processes") or []:
            if o["key"] == key:
                o["steps"] = []
        function_map.save_picture(db, 1, saved) if hasattr(function_map, "save_picture") else None
        db.commit()
    with client.TestSessionLocal() as db:
        assert _process(db)["steps"]

    # a process with nothing built for it says why, instead of a bare 0
    with client.TestSessionLocal() as db:
        procs = [{"key": "t_po_update_without_order", "label": "PO update without Order", "steps": [], "tenant": True}]
        function_map._fill_empty(db, 1, procs, {"builds": []}, set())
        assert procs[0]["steps"] == [] and "Nothing was built" in procs[0]["empty_reason"]
