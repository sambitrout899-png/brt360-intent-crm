"""When the network comes back the outage closes by itself: the INC, the network ticket, the CSR tickets it raised and the
customers' own tickets it linked are resolved, technician visits nobody needs any more are cancelled, and every affected
customer gets the all-clear - saying their ticket is closed, how long it was down and how to have it reopened.
Immediately, or once no alarm came back for the quiet time; or off (a person resolves it)."""

import datetime as dt

from tests.test_service_ops import dispatch, network, outage

from app.crm_core import inventory_service as inv, svcops_service as ops
from app.models.assurance import TroubleTicket, WorkOrder
from app.models.svcops import SoOutage
from app.timeutils import utcnow

OLT = "BLR-EX-01-OLT-01"


def _setup(client, **settings):
    w = network(client)
    db = client.TestSessionLocal()
    try:
        ops.save_settings(db, w["tenant_id"], settings)
        # Ravi rang in first: his own ticket, with a technician visit booked for it
        own = TroubleTicket(tenant_id=w["tenant_id"], party_id=w["ravi"], category="connectivity_critical", severity="critical", priority="P1",
                            status="open", description="Internet down since this morning")
        db.add(own)
        db.flush()
        visit = WorkOrder(tenant_id=w["tenant_id"], ticket_id=own.id, kind="field_dispatch", status="scheduled", scheduled_window="Tue 10:00-11:00")
        db.add(visit)
        db.commit()
        w.update(own_ticket=own.id, visit=visit.id)
        return w
    finally:
        db.close()


def _status(client, w, status):
    db = client.TestSessionLocal()
    try:
        inv.set_oper_status(db, w["tenant_id"], inv.resolve_item(db, w["tenant_id"], OLT), status, source="nms")
        db.commit()
    finally:
        db.close()


def test_the_network_back_closes_the_inc_and_tickets_and_tells_the_customers(client):
    w = _setup(client, auto_close="immediately")
    _status(client, w, "down")
    db = client.TestSessionLocal()
    try:
        number = db.query(SoOutage).one().number
    finally:
        db.close()
    o = outage(client, number)
    ravi = next(c for c in o["customers_list"] if c["party_id"] == w["ravi"])
    assert ravi["ticket_id"] == w["own_ticket"]  # his own ticket was linked, not a second one
    dispatch(client)
    _status(client, w, "up")  # the network is back
    o = outage(client, number)
    assert o["status"] == "resolved" and o["resolved_at"]
    db = client.TestSessionLocal()
    try:
        tickets = [db.get(TroubleTicket, c["ticket_id"]) for c in o["customers_list"]] + [db.get(TroubleTicket, o["parent_ticket_id"])]
        assert all(t.status == "resolved" for t in tickets)
        assert db.get(WorkOrder, w["visit"]).status == "cancelled"  # nobody needs to go any more
    finally:
        db.close()
    assert any("technician visit" in t["text"] and "customers raised" in t["text"] for t in o["timeline"])
    dispatch(client)
    resolved = [m for m in client.get("/api/service-ops/notifications").json() if m["stage"] == "resolved"]
    assert {m["party_id"] for m in resolved} == {w["acme"], w["ravi"], w["meera"]}
    acme = next(m for m in resolved if m["party_id"] == w["acme"] and m["channel"] == "email")
    assert "is now closed" in acme["body"] and "affected for about" in acme["body"] and "reopen your ticket" in acme["body"]
    assert "closed" in acme["subject"]
    for m in resolved:
        assert "{" not in m["body"] and m["status"] == "simulated"
        if m["channel"] == "sms":
            assert len(m["body"]) <= 160


def test_after_a_quiet_time(client):
    w = _setup(client, auto_close="after_quiet", auto_resolve_minutes=15)
    _status(client, w, "down")
    _status(client, w, "up")
    db = client.TestSessionLocal()
    try:
        o = db.query(SoOutage).one()
        assert o.status == "monitoring"  # waits in case it flaps
        ops.tick(db, w["tenant_id"])
        db.commit()
        assert db.query(SoOutage).one().status == "monitoring"  # not quiet long enough yet
        o = db.query(SoOutage).one()
        o.last_event_at = utcnow() - dt.timedelta(minutes=16)
        db.commit()
        assert ops.tick(db, w["tenant_id"])["auto_resolved"] == 1
        db.commit()
        o = db.query(SoOutage).one()
        assert o.status == "resolved" and db.get(TroubleTicket, w["own_ticket"]).status == "resolved"
    finally:
        db.close()


def test_customers_own_tickets_can_wait_for_their_confirmation(client):
    w = _setup(client, auto_close="immediately", close_customer_tickets=False, cancel_field_visits=False)
    _status(client, w, "down")
    _status(client, w, "up")
    db = client.TestSessionLocal()
    try:
        from app.models.comms import CmTicketDetail

        assert db.query(SoOutage).one().status == "resolved"
        own = db.get(TroubleTicket, w["own_ticket"])
        assert own.status == "open" and db.query(CmTicketDetail).filter(CmTicketDetail.ticket_id == own.id).one().sub_status == "pending_verification"
        assert db.get(WorkOrder, w["visit"]).status == "scheduled"
    finally:
        db.close()


def test_off_waits_for_a_person(client):
    w = _setup(client, auto_close="off")
    _status(client, w, "down")
    _status(client, w, "up")
    db = client.TestSessionLocal()
    try:
        o = db.query(SoOutage).one()
        o.last_event_at = utcnow() - dt.timedelta(hours=2)
        db.commit()
        ops.tick(db, w["tenant_id"])
        db.commit()
        assert db.query(SoOutage).one().status == "monitoring"
    finally:
        db.close()
