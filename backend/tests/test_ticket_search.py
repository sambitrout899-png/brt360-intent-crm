"""Searching tickets in plain language and by every filter; reopening a ticket with why; sending a chosen engineer -
to an open ticket and to a reopened one (the job card says it is a repeat visit, and who went before)."""

import datetime as dt

from tests.test_service_ops import alarm, network

from app.crm_core import ticket_search
from app.models.assurance import TroubleTicket
from app.models.comms import CmTicketDetail
from app.models.field_service import FsActivity
from app.models.crm import Party
from app.timeutils import utcnow

OLT = "BLR-EX-01-OLT-01"


def find(client, q="", **filters):
    r = client.get("/api/service-ops/tickets/search", params={"q": q, **filters})
    assert r.status_code == 200, r.text
    return r.json()


def test_plain_language_is_read_into_filters():
    now = dt.datetime(2026, 11, 26, 15, 0)  # a Thursday
    f, rest = ticket_search.interpret("critical broadband tickets for Acme Corp reopened this week", now)
    assert f["severity"] == "critical" and f["product_line"] == "connectivity" and f["customer"] == "Acme Corp" and f["reopened"] is True
    assert f["created_from"] == dt.datetime(2026, 11, 23) and rest == ""
    f, _ = ticket_search.interpret("unassigned P1 open tickets on BLR-EX-01 with no technician older than 3 days", now)
    assert f["unassigned"] and f["priority"] == "P1" and f["status"] == "open" and f["node"] == "BLR-EX-01" and f["dispatched"] is False
    assert f["created_to"] == dt.datetime(2026, 11, 23)
    f, _ = ticket_search.interpret("TT-000123", now)
    assert f["ticket"] == 123
    f, _ = ticket_search.interpret("tickets of INC-4 assigned to CSR Team overdue", now)
    assert f["outage"] == "INC-000004" and f["assignee"] == "CSR Team" and f["overdue"]
    f, rest = ticket_search.interpret("9876500002 speed drops every evening", now)
    assert f["customer"] == "9876500002" and rest == "speed drops every evening"
    f, _ = ticket_search.interpret("business customers order fallout last 7 days", now)
    assert f["segment"] == "B2B" and f["origin"] == "fallout" and f["created_from"] == dt.datetime(2026, 11, 19)


def test_search_by_words_and_filters(client):
    w = network(client)
    number = alarm(client, node=OLT, severity="critical", event_type="node_down")["outage_number"]
    # the outage's tickets: the network ticket and one per affected customer
    out = find(client, number)
    assert out["total"] == 4 and {c["key"] for c in out["chips"]} == {"outage"}
    acme = find(client, "for Acme Corp")
    assert acme["total"] == 1 and acme["results"][0]["customer"]["name"] == "Acme Corp" and acme["results"][0]["outage"] == number
    assert find(client, "business tickets")["total"] == 1
    assert find(client, "", segment="B2C", origin="proactive")["total"] == 2
    assert find(client, "assigned to CSR")["total"] == 3  # the customer tickets went to the CSR team
    assert find(client, "9876500002")["results"][0]["customer"]["id"] == w["ravi"]  # by phone
    assert find(client, "network tickets")["total"] == 1
    assert find(client, "open", status="resolved")["total"] == 0  # the panel wins over the words
    assert find(client, f"tickets on {OLT}")["total"] >= 1
    assert set(find(client, "")["facets"]["severity"]) >= {"high"}
    by_priority = find(client, "", sort="priority")["results"]
    assert [r["priority"] for r in by_priority] == sorted(r["priority"] for r in by_priority)


def _fixed_ticket(client, tid, party_id):
    db = client.TestSessionLocal()
    try:
        t = TroubleTicket(tenant_id=tid, party_id=party_id, category="connectivity_high", severity="high", product_line="connectivity",
                          sla_class="standard", priority="P2", status="open", description="Fibre broadband not working at home")
        db.add(t)
        db.commit()
        return t.id
    finally:
        db.close()


def test_reopen_with_a_reason_and_send_a_chosen_engineer(client):
    w = network(client)
    assert client.post("/api/field-service/setup/sample").status_code == 200
    tid = _fixed_ticket(client, w["tenant_id"], w["ravi"])
    # an open ticket: the engineers ranked, one chosen, booked at their first free slot
    ranked = client.post(f"/api/service-ops/tickets/{tid}/technicians").json()
    assert ranked["candidates"], ranked
    first = next(c for c in ranked["candidates"] if c["qualified"] and c["available"])
    r = client.post(f"/api/service-ops/tickets/{tid}/assign", json={"technician_id": first["technician_id"]})
    assert r.status_code == 200, r.text
    assert r.json()["technician_name"] == first["name"] and r.json()["status"] == "scheduled"
    # nothing was left behind by ranking alone
    db = client.TestSessionLocal()
    try:
        assert db.query(FsActivity).filter(FsActivity.ticket_id == tid).count() == 1
    finally:
        db.close()
    # the visit is done and the ticket resolved ... then the problem is back
    db = client.TestSessionLocal()
    try:
        from app.models.assurance import WorkOrder

        wo = db.query(WorkOrder).filter(WorkOrder.ticket_id == tid).one()
        wo.status = "complete"
        db.commit()
    finally:
        db.close()
    assert client.post("/api/intents", json={"structured": {"intent_type": "INT-96", "entities": {"ticket_id": tid, "ticket_action": "resolve",
                                                                                                    "resolution": "ONT replaced"}}, "text": "resolve"}).json()["status"] == "executed"
    assert client.post(f"/api/service-ops/tickets/{tid}/reopen", json={"reason": ""}).status_code == 400  # why is needed
    again = client.post(f"/api/service-ops/tickets/{tid}/technicians").json()
    assert any(c["went_before"] for c in again["candidates"]) and again["previous"][0]["name"] == first["name"]
    other = next((c for c in again["candidates"] if c["qualified"] and c["available"] and not c["went_before"]), first)
    r = client.post(f"/api/service-ops/tickets/{tid}/reopen", json={"reason": "Line drops every evening again", "technician_id": other["technician_id"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["reopened"]["status"] == "open" and body["visit"]["repeat_visit"] is True and body["visit"]["previous_technicians"] == [first["name"]]
    db = client.TestSessionLocal()
    try:
        t = db.get(TroubleTicket, tid)
        assert t.status == "open" and "Line drops every evening again" in t.description
        assert db.query(CmTicketDetail).filter(CmTicketDetail.ticket_id == tid).one().reopened_count == 1
        card = db.query(FsActivity).filter(FsActivity.ticket_id == tid).order_by(FsActivity.id.desc()).first()
        assert card.subject.startswith("Repeat visit") and "Reopened ticket" in card.instructions and first["name"] in card.instructions
    finally:
        db.close()
    found = find(client, "reopened")
    assert [x["id"] for x in found["results"]] == [tid] and found["results"][0]["visit"]["technician"] == other["name"]
    assert find(client, f"technician {other['name'].split()[0]}")["total"] >= 1
    # a closed ticket can't get a technician
    assert client.post("/api/intents", json={"structured": {"intent_type": "INT-96", "entities": {"ticket_id": tid, "ticket_action": "resolve",
                                                                                                    "resolution": "fixed"}}, "text": "resolve"}).json()["status"] == "executed"
    refused = client.post(f"/api/service-ops/tickets/{tid}/assign", json={"technician_id": other["technician_id"]})
    assert refused.status_code == 400 and "reopen it first" in refused.text


def test_reopen_reason_from_the_command_bar(client):
    from app.intent_engine import comm_intents

    e = comm_intents.extract("INT-96", "reopen ticket 12 because the customer says the line dropped again", {}, {})
    assert e["ticket_action"] == "reopen" and e["reopen_reason"].startswith("the customer says")
