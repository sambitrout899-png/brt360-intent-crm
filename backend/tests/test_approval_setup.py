"""Approvals: the check-up names what is wrong with a tenant's setup, and the standard B2B / B2C setup fixes it -
automatic bands that really are automatic, bands that meet without overlapping, stage approvals per segment (a B2B
order-control gate never holds a consumer's order), one B2C limit for every channel."""

from app.crm_core import approval_service as svc
from app.models.approval import ApprovalChainTemplate

A = "/api/admin/approvals"


def test_bands_meet_without_overlapping_and_auto_is_automatic(client):
    db = client.TestSessionLocal()
    try:
        assert svc.in_band(0, 0, 10) and svc.in_band(10, 0, 10) and not svc.in_band(10, 10, 20) and svc.in_band(10.5, 10, 20)
        assert svc.segment_family("B2B-Enterprise") == "B2B"
        auto = svc.add_rule(db, 1, name="t auto", kind=svc.MONETARY, entity_type="adjustment", tiers=[("Auto-Approved", None)])
        assert svc.is_auto(auto) and not svc.needs_approval(auto)
        made = svc.instantiate_chain(db, "adjustment", 999, auto)
        assert made.status.value == "approved" and all(s.status.value == "approved" for s in made.steps)
        db.rollback()
    finally:
        db.close()


def test_the_checkup_finds_the_mess_and_the_standard_fixes_it(client):
    # a messy setup: a B2B quote gap, an overlap, a consent-word step, an order-control gate for every segment
    rules = client.get("/api/admin/approval-rules").json()
    for r in rules:
        client.patch(f"/api/admin/approval-rules/{r['id']}/active", json={"is_active": False})
    db = client.TestSessionLocal()
    try:
        svc.add_rule(db, 1, name="Quote low", kind=svc.MONETARY, entity_type="quote", tiers=[("Auto-Approved", None)], max_discount_pct=15)
        svc.add_rule(db, 1, name="Quote mid", kind=svc.MONETARY, entity_type="quote", tiers=[("Yes", None)], min_discount_pct=10, max_discount_pct=40)
        svc.add_rule(db, 1, name="Order control", kind=svc.RECORD, entity_type="order", trigger_state="activating", tiers=[("CPMO", None)])
        db.commit()
    finally:
        db.close()
    check = client.get(f"{A}/checkup").json()
    texts = " | ".join(f["text"] for f in check["findings"])
    assert "40-100% discount matches no rule" in texts, texts
    assert "overlap" in texts and "not an approver" in texts and "holds consumers' records" in texts
    assert check["counts"]["error"] >= 2
    b2c_gate = next(s for s in check["journeys"]["b2c"]["steps"] if s["what"] == "Order -> fulfilment")
    assert "CPMO" in b2c_gate["flow"][0]  # the gate holds consumers' orders too

    plan = client.post(f"{A}/standard/plan", json={"limits": {"b2b_manager": 15}}).json()
    assert any(r["name"] == "B2B quote 10-15%" for r in plan["rules"]) and len(plan["switch_off"]) == 3
    bad = client.post(f"{A}/standard/plan", json={"limits": {"b2b_auto": 30}})
    assert bad.status_code == 400
    done = client.post(f"{A}/standard/apply", json={}).json()
    assert done["created"] >= 15 and done["switched_off"] == 3
    after = done["check"]
    assert after["standard_applied"] and after["counts"]["error"] == 0, after["findings"]
    b2b = {s["what"]: s["flow"] for s in after["journeys"]["b2b"]["steps"]}
    assert b2b["Order -> fulfilment"][0].startswith("CPMO") and b2b["Lead -> opportunity"][0].startswith("Sales Director")
    assert b2b["Quote discount"][0].startswith("from 0%: approved automatically")
    b2c = {s["what"]: s["flow"] for s in after["journeys"]["b2c"]["steps"]}
    assert b2c["Order -> fulfilment"] == ["no approval"]  # Presales checks B2C fixed line; no order-control gate
    assert b2c["Consumer order discount"][1].startswith("from 10.5%: Retail Sales Manager")
    # the rules switched off are kept, not deleted
    db = client.TestSessionLocal()
    try:
        assert db.query(ApprovalChainTemplate).filter(ApprovalChainTemplate.name == "Quote mid").one().is_active is False
    finally:
        db.close()
    policy = client.get("/api/admin/approval-policy").json()
    assert policy["unstaffed"] == "admins" and policy["self_approval"] is False


def test_a_segment_gate_holds_only_its_segment(client):
    db = client.TestSessionLocal()
    try:
        svc.add_rule(db, 1, name="B2B gate", kind=svc.RECORD, entity_type="order", trigger_state="activating", segment="B2B", tiers=[("CPMO", None)])
        db.flush()
        assert svc.resolve_order_control_template(db, 1, "B2B").name == "B2B gate"
        assert svc.resolve_order_control_template(db, 1, "B2B-Enterprise").name == "B2B gate"
        assert svc.resolve_order_control_template(db, 1, "B2C") is None
        db.rollback()
    finally:
        db.close()
