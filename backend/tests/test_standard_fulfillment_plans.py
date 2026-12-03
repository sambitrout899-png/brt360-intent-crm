"""The out-of-the-box fulfillment plans (fulfillment_engine.standard_patterns): B2B / B2C fixed line, B2B / B2C fixed
line with VoIP and mobile - each prepaid and postpaid - active for every tenant, picked by the order's service type
(its products' product lines), segment and payment type, and editable / restorable by the admin. A mobile order is
never sent to installation."""

from app.models.accounts import ServiceAccount
from app.models.assurance import WorkOrder
from app.models.catalog import OfferingStatus, ProductOffering
from app.models.comms import CmBillingProfile
from app.models.crm import Party, PartyProfile
from app.models.fulfillment_orders import FulfillmentOrder, FulfillmentTask
from app.models.orders import BillingAccount, Order, OrderItem
from app.orchestration import fulfillment_engine
from test_sales_to_order import _approved_quote, _launch, run

FA = "/api/admin/fulfillment"


def _patterns(client):
    return {p["standard_key"]: p for p in client.get(f"{FA}/patterns").json() if p["standard_key"]}


def test_every_tenant_has_the_ten_plans_and_mobile_has_no_field_work(client):
    plans = _patterns(client)
    assert set(plans) == {f"{s}_{t}_{p}" for s in ("b2b", "b2c") for t in ("fixed", "fixed_voip", "fixed_wireless") for p in ("prepaid", "postpaid")} \
        | {"mobile_prepaid", "mobile_postpaid", "change_installed_service"}
    change = plans.pop("change_installed_service")  # change orders of installed services (asset-based ordering)
    assert change["is_active"] and change["validation_errors"] == [] and change["order_type"] == "change", change
    assert "INT-107" in change["trigger_intents"] and "INT-159" in change["trigger_intents"]
    assert not any(n["function"] == "create_assets" for n in change["graph"]["nodes"])  # the asset is updated, never made again
    fwa = plans["b2c_fixed_wireless_postpaid"]["graph"]["nodes"]
    taken = ",".join(n["config"].get("resources", "") for n in fwa)
    assert "fwa_cpe" in taken and "sim" in taken and "ont" not in taken and "port" not in taken  # 5G/4G: no fibre
    tom = [n for n in fwa if n["layer"] == "TOM"]  # always: installed, tested and accepted in the field
    assert [n["config"]["kind"] for n in tom] == ["installation", "connectivity_test", "acceptance"]
    assert not any(n["config"].get("when_field") for n in tom)
    for key, p in plans.items():
        assert p["is_active"] and p["validation_errors"] == [], (key, p["validation_errors"])
        functions = [(n["layer"], n["function"], n["config"]) for n in p["graph"]["nodes"]]
        profile = next(c for _, f, c in functions if f == "create_billing_profile")
        assert profile["payment_type"] == p["payment_type"]
        tom = [c for layer, _, c in functions if layer == "TOM"]
        if p["service_type"] == "mobile":
            assert tom == [] and p["segment"] == "", key  # number + SIM + activation - no installation, ever
            continue
        if p["service_type"] == "fixed_wireless":
            # 5G / 4G: installation, signal test and acceptance - for every customer, business or consumer
            assert [c["kind"] for c in tom] == ["installation", "connectivity_test", "acceptance"], key
            assert not any(c.get("when_operator") for c in tom), key
            continue
        assert tom[0]["kind"] == "installation"
        assert any(c["kind"] == "acceptance" for c in tom) == (p["segment"] == "B2B"), key
        logical = next(c["resources"] for _, f, c in functions if f == "assign_logical")
        assert ("phone_number" in logical) == (p["service_type"] == "fixed_voip"), key
        assert any(c.get("subject") == "Voice line test" for c in tom) == (p["service_type"] == "fixed_voip"), key
    assert plans["b2b_fixed_voip_postpaid"]["name"] == "B2B fixed line with VoIP - postpaid"


def _order(db, composition, segment="B2C", prepaid_profile=False, name=None):
    party = Party(tenant_id=1, name=name or f"{segment} {composition}", party_type="organization")
    db.add(party)
    db.flush()
    db.add(PartyProfile(party_id=party.id, segment=segment))
    ba = BillingAccount(tenant_id=1, party_id=party.id)
    db.add(ba)
    db.flush()
    sa = ServiceAccount(tenant_id=1, party_id=party.id, billing_account_id=ba.id, name="Home")
    offering = ProductOffering(tenant_id=1, name=f"Plan {composition} {party.id}", segment=segment, status=OfferingStatus.active,
                               price=500, composition=composition)
    db.add_all([sa, offering])
    db.flush()
    order = Order(tenant_id=1, party_id=party.id, service_account_id=sa.id, monthly_price=500)
    db.add(order)
    db.flush()
    db.add(OrderItem(order_id=order.id, product_offering_id=offering.id))
    if prepaid_profile:
        p = CmBillingProfile(tenant_id=1, party_id=party.id, billing_account_id=ba.id, name="Prepaid", is_primary=True, payment_type="prepaid")
        db.add(p)
        db.flush()
        order.billing_profile_id = p.id
    db.flush()
    db.refresh(order)
    return order


def test_each_kind_of_order_gets_its_plan(client):
    cases = [
        (("Fiber500", "B2B"), "b2b_fixed_postpaid"),
        (("Fiber500", "B2C"), "b2c_fixed_postpaid"),
        (("Fiber500", "B2C", True), "b2c_fixed_prepaid"),
        (("Fiber500, VOIP", "B2B"), "b2b_fixed_voip_postpaid"),
        (("Fiber100, VOIP", "B2C", True), "b2c_fixed_voip_prepaid"),
        (("MobileLine", "B2B"), "mobile_postpaid"),
        (("MobileLine", "B2C", True), "mobile_prepaid"),
    ]
    with client.TestSessionLocal() as db:
        for args, key in cases:
            order = _order(db, *args)
            pattern = fulfillment_engine.matching_pattern(db, 1, order, fulfillment_engine.APPROVAL_INTENT)
            assert pattern is not None and pattern.standard_key == key, (args, pattern and pattern.standard_key)
        db.rollback()


def test_a_mobile_order_is_activated_without_any_installation(client):
    with client.TestSessionLocal() as db:
        order = _order(db, "MobileLine", "B2C", True, name="Mobile Only")
        com = fulfillment_engine.receive(db, 1, order)
        layers = {f.layer for f in db.query(FulfillmentOrder).filter(FulfillmentOrder.crm_order_id == order.id)}
        assert layers == {"COM", "SOM"}, layers  # no technical (field) order
        assert db.query(WorkOrder).filter(WorkOrder.order_id == order.id).count() == 0
        assert com.status != "fallout", fulfillment_engine.view(db, com)
        db.rollback()


def test_the_installation_method_is_read_from_the_configuration():
    of = fulfillment_engine.installation_of
    assert of({"Installation": "Technician visit"}) == "technician"
    assert of({"Installation type": "Self install"}) == "self"
    assert of({"Installation Method": "Professional installation"}) == "technician"
    assert of({"Technician installation": "Yes"}) == "technician"
    assert of({"Technician installation": False}) == "self"
    assert of({"Self installation": True}) == "self"
    assert of({"Speed": "300 Mbps"}) == ""
    assert of({}, ["Vi 5G Home Broadband", "Professional Installation"]) == "technician"


def _task_kind(task):
    import json as _json

    return _json.loads(task.config_json or "{}").get("kind")


def _configure(db, order, technical):
    from app.models.product_config import OrderItemConfig
    import json as _json

    db.add(OrderItemConfig(order_item_id=order.items[0].id, pricing_attributes_json="{}", technical_attributes_json=_json.dumps(technical)))
    db.flush()


def test_every_5g_order_is_installed_activated_tested_and_accepted_in_that_order(client):
    with client.TestSessionLocal() as db:
        for segment, name, choice in (("B2C", "Home Five G", {"Installation": "Self install"}), ("B2B", "Office Five G Ltd", {})):
            order = _order(db, "5G FWA", segment, name=name)
            if choice:
                _configure(db, order, choice)  # even a consumer who asked to self-install gets the field visits
            com = fulfillment_engine.receive(db, 1, order)
            tasks = lambda: {t.label: t for t in db.query(FulfillmentTask).join(FulfillmentOrder, FulfillmentOrder.id == FulfillmentTask.fulfillment_order_id)
                             .filter(FulfillmentOrder.crm_order_id == order.id)}
            field = sorted((t for t in tasks().values() if t.function == "field_work_order"), key=lambda t: t.id)
            assert [_task_kind(t) for t in field] == ["installation", "connectivity_test", "acceptance"], [t.label for t in field]
            act = next(t for t in tasks().values() if t.function == "activate_service")
            assert act.status == "pending" and com.status not in ("completed", "fallout")  # nothing live before the engineer installs it
            for step, (kind, label) in enumerate((("installation", "5G/4G router installation"), ("connectivity_test", "5G/4G signal and speed test"),
                                                  ("acceptance", "Customer acceptance signing"))):
                now = tasks()
                assert now[label].status == "waiting" and now[label].work_order_id, (kind, {k: t.status for k, t in now.items()})
                if kind == "connectivity_test":
                    assert now[act.label].status == "completed"  # activated after the installation, before the test
                wo = db.get(WorkOrder, now[label].work_order_id)
                wo.status = "completed"
                fulfillment_engine.on_work_order_closed(db, wo)
            db.refresh(com)
            assert com.status == "completed", fulfillment_engine.view(db, com)
        db.rollback()


def test_an_unedited_5g_plan_takes_the_field_visits_and_acceptance(client):
    import json as _json

    with client.TestSessionLocal() as db:
        from app.models.fulfillment_orders import FulfillmentPattern

        plan = db.query(FulfillmentPattern).filter(FulfillmentPattern.tenant_id == 1, FulfillmentPattern.standard_key == "b2c_fixed_wireless_postpaid").one()
        plan.graph_json = _json.dumps(fulfillment_engine._fwa_graph_conditional("B2C", "postpaid"))  # as shipped 2026-11-18
        version = plan.version
        db.flush()
        fulfillment_engine.ensure_standard(db, 1)
        kinds = [n["config"].get("kind") for n in _json.loads(plan.graph_json)["nodes"] if n["layer"] == "TOM"]
        assert kinds == ["installation", "connectivity_test", "acceptance"] and plan.version == version + 1
        db.rollback()


def test_network_activation_runs_after_the_installation_and_before_the_connectivity_test(client):
    with client.TestSessionLocal() as db:
        order = _order(db, "Fiber500", "B2B", name="Activation Order Co")
        com = fulfillment_engine.receive(db, 1, order)
        tasks = lambda: {t.label: t for t in db.query(FulfillmentTask).join(FulfillmentOrder, FulfillmentOrder.id == FulfillmentTask.fulfillment_order_id)
                         .filter(FulfillmentOrder.crm_order_id == order.id)}
        act = next(t for t in tasks().values() if t.function == "activate_service")
        assert act.status == "pending", fulfillment_engine.view(db, com)  # nothing is switched on before the engineer has installed it
        assert tasks()["Connectivity test"].status == "pending"
        install = next(t for t in tasks().values() if _task_kind(t) == "installation")
        assert install.status == "waiting" and install.work_order_id
        wo = db.get(WorkOrder, install.work_order_id)
        wo.status = "completed"
        fulfillment_engine.on_work_order_closed(db, wo)
        now = tasks()
        assert now[act.label].status == "completed", fulfillment_engine.view(db, com)
        assert now["Connectivity test"].status == "waiting"  # the test is sent to the field only once the line is live
        db.rollback()


def test_an_unedited_fixed_plan_takes_the_new_order_an_edited_one_keeps_its_own(client):
    import json as _json

    with client.TestSessionLocal() as db:
        from app.models.fulfillment_orders import FulfillmentPattern

        plans = {p.standard_key: p for p in db.query(FulfillmentPattern).filter(FulfillmentPattern.tenant_id == 1)}
        old = plans["b2c_fixed_postpaid"]
        old.graph_json = _json.dumps(fulfillment_engine.fixed_graph("B2C", False, "postpaid", _as_shipped_2026_11_13=True))
        edited = plans["b2b_fixed_postpaid"]
        graph = fulfillment_engine.fixed_graph("B2B", False, "postpaid", _as_shipped_2026_11_13=True)
        graph["nodes"][0]["config"] = {"note": "ours"}
        edited.graph_json = _json.dumps(graph)
        version = old.version
        db.flush()
        fulfillment_engine.ensure_standard(db, 1)
        waits = lambda p: {(e["source"], e["target"]) for e in _json.loads(p.graph_json)["edges"]}
        assert ("t1", "s4") in waits(old) and ("s4", "t3") in waits(old) and old.version == version + 1
        assert ("t1", "s4") not in waits(edited)
        db.rollback()


def test_an_unedited_5g_plan_from_the_earlier_release_is_upgraded_an_edited_one_is_not(client):
    import json as _json

    with client.TestSessionLocal() as db:
        from app.models.fulfillment_orders import FulfillmentPattern

        plans = {p.standard_key: p for p in db.query(FulfillmentPattern).filter(FulfillmentPattern.tenant_id == 1,
                                                                                   FulfillmentPattern.standard_key.like("%fixed_wireless%"))}
        old = plans["b2c_fixed_wireless_postpaid"]
        old.graph_json = _json.dumps(fulfillment_engine._fwa_graph_2026_11_15("B2C", "postpaid"))
        edited = plans["b2c_fixed_wireless_prepaid"]
        graph = fulfillment_engine._fwa_graph_2026_11_15("B2C", "prepaid")
        graph["nodes"][0]["config"] = {"note": "ours"}
        edited.graph_json = _json.dumps(graph)
        version = old.version
        db.flush()
        fulfillment_engine.ensure_standard(db, 1)
        assert [n for n in _json.loads(old.graph_json)["nodes"] if n["layer"] == "TOM"] and old.version == version + 1
        assert not [n for n in _json.loads(edited.graph_json)["nodes"] if n["layer"] == "TOM"]
        db.rollback()


def test_an_approved_fixed_order_runs_its_plan_and_never_offers_the_classic_installation_step(client):
    _launch(client)
    quote_id = _approved_quote(client, "Plan Co")
    total = client.get(f"/api/quotes/{quote_id}").json()["total_price"]
    run(client, "INT-39", quote_id=quote_id, po_number="PO-1", po_amount=total)
    order_id = run(client, "INT-40", quote_id=quote_id)["result"]["order_id"]
    approved = run(client, "INT-25", order_id=order_id, decision="approve")
    assert approved["status"] == "executed", approved["rationale"]
    assert approved["result"]["fulfillment_pattern"] == "B2B fixed line - postpaid", approved["result"]
    assert "INT-26" not in [n["code"] for n in approved["next_actions"]]


def test_the_admin_changes_a_plan_and_can_restore_it(client):
    plan = _patterns(client)["mobile_prepaid"]
    edited = {**{k: plan[k] for k in ("name", "description", "products", "segment", "order_type", "service_type", "payment_type",
                                      "priority", "mode", "trigger_intents")}, "name": "Mobile prepaid - our way", "graph": plan["graph"]}
    r = client.put(f"{FA}/patterns/{plan['id']}", json=edited)
    assert r.status_code == 200 and r.json()["name"] == "Mobile prepaid - our way", r.text
    # seeding again (every start) keeps the admin's version
    with client.TestSessionLocal() as db:
        assert fulfillment_engine.ensure_standard(db, 1) == 0
        db.commit()
    assert _patterns(client)["mobile_prepaid"]["name"] == "Mobile prepaid - our way"
    assert client.delete(f"{FA}/patterns/{plan['id']}").status_code == 400  # deactivate it instead
    restored = client.post(f"{FA}/patterns/{plan['id']}/restore").json()
    assert restored["name"] == "Mobile - prepaid" and restored["version"] == plan["version"] + 2
    bad = client.put(f"{FA}/patterns/{plan['id']}", json={**edited, "service_type": "satellite"})
    assert bad.status_code == 400
