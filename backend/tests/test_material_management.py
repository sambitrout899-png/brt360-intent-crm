"""Material Management - a module of its own (licence material_management), like the LMS - and its integration with the
order journeys: an order's materials are reserved when fulfilment receives it, go out with the engineer on the installation
job (the pick list on the job sheet), are installed when the job closes, and are given back when the order is cancelled;
a shortage raises a purchase requisition, and receiving the goods fills the waiting orders and moves a plan that waits."""

import json

from app.crm_core import material_orders, material_service as mm
from app.licensing import LEGACY_MODULES
from app.models.assurance import WorkOrder
from app.models.fulfillment_orders import FulfillmentOrder, FulfillmentPattern, FulfillmentTask
from app.models.materials import MmOrderEvent, MmReservation, MmSerial
from app.models.tenant import Tenant
from app.orchestration import fulfillment_engine
from test_standard_fulfillment_plans import _order

M = "/api/materials"


def _license(client, on=True):
    with client.TestSessionLocal() as db:
        tenant = db.get(Tenant, 1)
        tenant.licensed_modules = [*LEGACY_MODULES, *(["material_management"] if on else [])]
        db.commit()


def _tasks(db, order):
    return (db.query(FulfillmentTask).join(FulfillmentOrder, FulfillmentOrder.id == FulfillmentTask.fulfillment_order_id)
            .filter(FulfillmentOrder.crm_order_id == order.id).order_by(FulfillmentTask.id).all())


def _close_field_jobs(db, order):
    for _ in range(6):
        waiting = [t for t in _tasks(db, order) if t.function == "field_work_order" and t.status == "waiting"]
        if not waiting:
            return
        wo = db.get(WorkOrder, waiting[0].work_order_id)
        wo.status = "completed"
        fulfillment_engine.on_work_order_closed(db, wo)


def _status(db, order_id):
    return {r.material_id: r.status for r in db.query(MmReservation).filter(MmReservation.order_id == order_id)}


def test_without_the_licence_nothing_changes_and_the_pages_are_closed(client):
    _license(client, on=False)
    assert client.get(f"{M}/overview").status_code == 403
    with client.TestSessionLocal() as db:
        order = _order(db, "Fiber500", "B2B", name="No Materials Co")
        fulfillment_engine.receive(db, 1, order)
        assert db.query(MmReservation).count() == 0 and db.query(MmOrderEvent).count() == 0
        db.rollback()
    from app.crm_core import access_service
    from app.models.auth import User

    with client.TestSessionLocal() as db:
        admin = db.query(User).filter(User.tenant_id == 1, User.role == "admin").first()
        assert "materials" not in access_service.resolve(db, admin).pages
    _license(client)
    with client.TestSessionLocal() as db:
        admin = db.query(User).filter(User.tenant_id == 1, User.role == "admin").first()
        assert "materials" in access_service.resolve(db, admin).pages


def test_the_starter_catalog_stock_and_purchasing(client):
    _license(client)
    assert client.get(f"{M}/overview").json()["set_up"] is False
    made = client.post(f"{M}/setup/starter", json={"with_stock": True}).json()
    assert made["materials"] >= 9 and made["lists"] >= 10 and made["stock"] >= 9
    again = client.post(f"{M}/setup/starter", json={"with_stock": True}).json()
    assert again == {"materials": 0, "locations": 0, "lists": 0, "vendors": 0, "stock": 0}  # nothing already there is changed
    ov = client.get(f"{M}/overview").json()
    assert ov["set_up"] and ov["kpis"]["stock_value"] > 0 and ov["kpis"]["below_reorder"] == 0

    items = {m["code"]: m for m in client.get(f"{M}/items").json()}
    ont = items["ONT-GPON"]
    assert ont["serialised"] and ont["on_hand"] == 70 and ont["available"] == 70
    detail = client.get(f"{M}/items/{ont['id']}").json()
    assert len(detail["serials"]) == 70 and detail["stock"][0]["location"] == "WH-CENTRAL"

    # goods in (INT-185): a serialised material needs one serial per unit
    bad = client.post(f"{M}/stock/receive", json={"material": "ONT-GPON", "location": "WH-CENTRAL", "quantity": 2, "serials": "X1"})
    assert bad.status_code == 400 and "serial" in bad.json()["detail"]
    ok = client.post(f"{M}/stock/receive", json={"material": "ONT-GPON", "location": "WH-CENTRAL", "quantity": 2, "serials": "NEW-1 NEW-2"})
    assert ok.status_code == 200, ok.text
    assert client.get(f"{M}/items/{ont['id']}").json()["on_hand"] == 72

    # a count, a transfer to a new store, and good stock never below zero
    assert client.post(f"{M}/locations", json={"code": "ST-BLR", "name": "Bengaluru store", "kind": "store", "region": "Bengaluru"}).status_code == 201
    moved = client.post(f"{M}/stock/transfer", json={"material": "CBL-DROP-30", "location": "WH-CENTRAL", "to_location": "ST-BLR", "quantity": 10})
    assert moved.status_code == 200, moved.text
    too_many = client.post(f"{M}/stock/transfer", json={"material": "CBL-DROP-30", "location": "ST-BLR", "to_location": "WH-CENTRAL", "quantity": 999})
    assert too_many.status_code == 400 and "free" in too_many.json()["detail"]
    assert client.post(f"{M}/stock/adjust", json={"material": "CBL-DROP-30", "location": "ST-BLR", "quantity": 8, "reason": "cycle count"}).status_code == 200
    rows = {(r["material"], r["location"]): r for r in client.get(f"{M}/stock").json()}
    assert rows[("CBL-DROP-30", "ST-BLR")]["on_hand"] == 8

    # a requisition (INT-186) -> approved -> ordered -> received in two parts
    raised = client.post(f"{M}/purchase-orders", json={"material": "SPL-1X8", "quantity": 5})
    assert raised.status_code == 200, raised.text
    po = client.get(f"{M}/purchase-orders").json()[0]
    assert po["status"] == "requested" and po["vendor"] == "Default equipment supplier"
    assert client.post(f"{M}/purchase-orders/{po['id']}/decide", json={"action": "order"}).json()["status"] == "ordered"
    line = po["lines"][0]
    part = client.post(f"{M}/purchase-orders/{po['id']}/receive", json={"lines": [{"line_id": line["id"], "quantity": 2}]})
    assert part.status_code == 200, part.text
    assert client.get(f"{M}/purchase-orders/{po['id']}").json()["status"] == "partially_received"
    client.post(f"{M}/purchase-orders/{po['id']}/receive", json={"lines": []})
    assert client.get(f"{M}/purchase-orders/{po['id']}").json()["status"] == "received"
    moves = client.get(f"{M}/movements", params={"kind": "receipt"}).json()
    assert any(mv["purchase_order"] == po["number"] for mv in moves)


def test_a_fixed_line_order_reserves_issues_and_installs_its_materials(client):
    _license(client)
    client.post(f"{M}/setup/starter", json={"with_stock": True})
    with client.TestSessionLocal() as db:
        order = _order(db, "Fiber500", "B2B", name="Materials Fibre Co")
        com = fulfillment_engine.receive(db, 1, order)
        need = {r["material"]: r for r in material_orders.order_view(db, 1, order.id)["lines"]}
        # the fixed-line list for a technician installation (a fixed order with no say is installed by an engineer)
        assert set(need) == {"ONT-GPON", "RTR-WIFI6", "CBL-DROP-30", "PATCH-SCAPC", "KIT-WALL"}, need
        ont = mm.material(db, 1, "ONT-GPON")
        # reserved at receipt - and, the installation job already raised, out with the engineer
        install = next(t for t in _tasks(db, order) if t.function == "field_work_order" and json.loads(t.config_json).get("kind") == "installation")
        wo = db.get(WorkOrder, install.work_order_id)
        assert "Materials:" in (wo.technical_parameters or "") and "ONT-GPON" in wo.technical_parameters
        assert all(r["status"] == "issued" for r in need.values()), need
        issued = db.query(MmSerial).filter(MmSerial.order_id == order.id, MmSerial.status == "issued").all()
        assert {s.material_id for s in issued} >= {ont.id}
        assert mm.totals_of(db, 1, ont.id)["on_hand"] == 69 and mm.totals_of(db, 1, ont.id)["reserved"] == 0

        _close_field_jobs(db, order)
        db.refresh(com)
        assert com.status == "completed", fulfillment_engine.view(db, com)
        view = material_orders.order_view(db, 1, order.id)
        assert view["status"] == "installed" and all(r["status"] == "consumed" for r in view["lines"]), view["lines"]
        assert db.query(MmSerial).filter(MmSerial.order_id == order.id, MmSerial.status == "installed").count() == len(issued)
        assert [e["event"] for e in reversed(view["events"])][:3] == ["reserve", "issue", "consume"]
        db.rollback()


def test_a_cancelled_order_gives_its_materials_back(client):
    _license(client)
    client.post(f"{M}/setup/starter", json={"with_stock": True})
    with client.TestSessionLocal() as db:
        order = _order(db, "Fiber500", "B2C", name="Cancel Materials Home")
        mm.settings(db, 1).issue_on_dispatch = False  # set aside, not yet out with the engineer
        fulfillment_engine.receive(db, 1, order)
        ont = mm.material(db, 1, "ONT-GPON")
        assert mm.totals_of(db, 1, ont.id)["reserved"] == 1
        out = material_orders.order_event(db, 1, order, "cancelled", source="test")
        assert out["status"] == "ok" and "Released" in out["note"]
        assert mm.totals_of(db, 1, ont.id)["reserved"] == 0 and mm.totals_of(db, 1, ont.id)["on_hand"] == 70
        assert set(_status(db, order.id).values()) == {"released"}
        db.rollback()


def test_a_shortage_raises_a_requisition_and_the_goods_fill_the_waiting_order_and_plan(client):
    _license(client)
    client.post(f"{M}/setup/starter", json={"with_stock": False})  # materials and lists, no stock at all
    with client.TestSessionLocal() as db:
        mm.settings(db, 1).approve_requisitions = False
        # the B2C fixed plan waits for its materials before anything else
        plan = db.query(FulfillmentPattern).filter(FulfillmentPattern.tenant_id == 1, FulfillmentPattern.standard_key == "b2c_fixed_postpaid").one()
        graph = json.loads(plan.graph_json)
        first = [n for n in graph["nodes"] if n["layer"] == "COM"]
        graph["nodes"].append({"id": "mat", "layer": "COM", "function": "reserve_materials", "label": "Reserve materials (wait for stock)",
                               "config": {"on_shortage": "wait"}})
        graph["edges"] += [{"id": f"mat-{n['id']}", "source": "mat", "target": n["id"]} for n in first]
        assert fulfillment_engine.validate_graph(graph) == []
        plan.graph_json = json.dumps(graph)
        db.flush()
        order = _order(db, "Fiber500", "B2C", name="Short Materials Home")
        com = fulfillment_engine.receive(db, 1, order)
        mat_task = next(t for t in _tasks(db, order) if t.function == "reserve_materials")
        assert mat_task.status == "waiting" and "Waiting for materials" in mat_task.note
        assert not any(t.status == "waiting" for t in _tasks(db, order) if t.function == "field_work_order")
        view = material_orders.order_view(db, 1, order.id)
        assert view["status"] == "short" and view["purchase_orders"], view
        po = mm.get_po(db, 1, view["purchase_orders"][0]["number"])
        assert po.reason == "shortage" and po.order_id == order.id and po.status == "approved"
        # every shortage's requisition is received: the order gets its materials and the plan goes on
        for p in view["purchase_orders"]:
            mm.receive_po(db, 1, mm.get_po(db, 1, p["number"]))
        db.refresh(mat_task)
        assert mat_task.status == "completed", mat_task.note
        assert material_orders.order_view(db, 1, order.id)["status"] in ("reserved", "issued")
        assert com.status != "fallout"
        db.rollback()


def test_mobile_orders_take_a_sim_only_when_it_is_physical(client):
    _license(client)
    client.post(f"{M}/setup/starter", json={"with_stock": True})
    with client.TestSessionLocal() as db:
        order = _order(db, "MobileLine", "B2C", True, name="Mobile SIM Person")
        need = material_orders.requirements(db, 1, order)["lines"]
        assert [n["material"] for n in need] == ["SIM-USIM"]
        from app.crm_core import material_orders as mo

        orig = mo._facts
        mo._facts = lambda d, o: {**orig(d, o), "sim_type": "esim"}
        try:
            assert mo.requirements(db, 1, order)["lines"] == []
        finally:
            mo._facts = orig
        # a mobile order has no installation job: the SIM goes to the customer when the order completes
        com = fulfillment_engine.receive(db, 1, order)
        db.refresh(com)
        view = material_orders.order_view(db, 1, order.id)
        assert com.status == "completed" and view["status"] == "installed", (com.status, view)
        db.rollback()


def test_the_order_panel_actions_run_as_intents(client):
    _license(client)
    client.post(f"{M}/setup/starter", json={"with_stock": True})
    with client.TestSessionLocal() as db:
        order = _order(db, "5G FWA", "B2C", name="Panel Five G Home")
        db.commit()
        oid = order.id
    view = client.get(f"{M}/orders/{oid}").json()
    assert view["status"] == "none" and {n["material"] for n in view["needs"]} == {"CPE-FWA-5G", "SIM-USIM"}
    reserved = client.post(f"{M}/orders/{oid}/reserve", json={}).json()
    assert reserved["status"] == "reserved", reserved
    issued = client.post(f"{M}/orders/{oid}/issue", json={"to": "customer"}).json()
    assert issued["status"] == "installed"  # shipped to the customer and used
    from app.models.intent_log import IntentExecutionLog

    with client.TestSessionLocal() as db:
        codes = [c for (c,) in db.query(IntentExecutionLog.intent_type).order_by(IntentExecutionLog.id.desc()).limit(2)]
        assert set(codes) == {"INT-182", "INT-183"}  # audited like every other change
    listing = client.get(f"{M}/orders").json()
    assert listing and listing[0]["order_id"] == oid and listing[0]["status"] == "installed"
    # the command bar knows the words
    said = client.post("/api/intents", json={"text": f"Release the materials of order {oid}"}).json()
    assert said.get("intent_type") == "INT-184" or said.get("classification", {}).get("intent_type") == "INT-184", said
