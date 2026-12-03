"""Service Management: an alarm from monitoring raises an incident by itself - triaged, its impact found from inventory
and from service addresses, a network ticket and one CSR ticket per affected customer, every customer told on the
channel that suits them; duplicates count up, alarms on the same or upstream equipment correlate (the root moves up),
clears move it to monitoring; resolving closes the tickets and sends the all-clear. Planned maintenance: advance
notice, alarms during the work suppressed, start / completion messages. Channel choice, quiet hours, opt-outs,
throttling, SMS length, phrase recognition, the CSR desk banner and the recurring-problem check."""

import datetime as dt
import re
from types import SimpleNamespace

from app.crm_core import inventory_service as inv
from app.crm_core import svcops_notify, svcops_service as ops
from app.models.comms import CmAddress, CmContact, CmContactAccount
from app.models.crm import Party, PartyProfile
from app.models.lifecycle import EntityRecordMeta, Position
from app.models.svcops import SoNotification, SoOutage
from app.models.tenant import Tenant
from app.timeutils import utcnow

OLT = "BLR-EX-01-OLT-01"


def _db(client):
    return client.TestSessionLocal()


def network(client):
    """The sample network, two customers on OLT ports (a business and a consumer), one at a Koramangala address with no
    inventory link, a CSR position, and a calm policy for tests (no AI, no quiet hours)."""
    assert client.post("/api/inventory/sample").status_code == 200
    db = _db(client)
    try:
        tid = db.query(Tenant).first().id
        acme = Party(tenant_id=tid, name="Acme Corp", party_type="organization", email="it@acme.example", phone="9876500001")
        ravi = Party(tenant_id=tid, name="Ravi Kumar", party_type="individual", phone="9876500002")
        meera = Party(tenant_id=tid, name="Meera Shah", party_type="individual", email="meera@example.com", phone="9876500003")
        db.add_all([acme, ravi, meera])
        db.flush()
        db.add_all([PartyProfile(party_id=acme.id, segment="B2B", account_status="account"),
                     PartyProfile(party_id=ravi.id, segment="B2C", account_status="account"),
                     PartyProfile(party_id=meera.id, segment="B2C", account_status="account")])
        contact = CmContact(tenant_id=tid, first_name="Anita", last_name="Rao", email="anita@acme.example", phone="9876500009", preferred_channel="email")
        db.add(contact)
        db.flush()
        db.add(CmContactAccount(tenant_id=tid, contact_id=contact.id, party_id=acme.id, role="technical", is_primary=True))
        db.add(CmAddress(tenant_id=tid, party_id=meera.id, raw="4th Cross, Koramangala, Bangalore 560034", city="Bangalore"))
        for party, port in ((acme, f"{OLT}/1/1"), (ravi, f"{OLT}/1/2")):
            svc = inv.create_item(db, tid, "service", f"SVC-{party.id}", name=f"Fibre for {party.name}")
            svc.party_id, svc.lifecycle = party.id, "in_use"
            inv.relate(db, tid, svc.identifier, port, "uses")
        db.add(Position(tenant_id=tid, name="CSR Team - Business care", data_scope="org"))
        db.commit()
        ops.save_settings(db, tid, {"use_ai": False, "quiet_start": "00:00", "quiet_end": "00:00", "auto_close": "off"})
        db.commit()
        return {"tenant_id": tid, "acme": acme.id, "ravi": ravi.id, "meera": meera.id}
    finally:
        db.close()


def alarm(client, **body):
    r = client.post("/api/service-ops/events", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def outage(client, number):
    r = client.get(f"/api/service-ops/outages/{number}")
    assert r.status_code == 200, r.text
    return r.json()


def dispatch(client):
    r = client.post("/api/service-ops/notifications/dispatch")
    assert r.status_code == 200, r.text
    return r.json()


def test_an_alarm_raises_the_incident_tickets_and_customer_messages(client):
    w = network(client)
    out = alarm(client, node=OLT, severity="critical", event_type="node_down", message="OLT unreachable", source="NMS", external_id="A-1")
    assert out["action"] == "raised", out
    number = out["outage_number"]
    assert number.startswith("INC-")
    o = outage(client, number)
    names = {c["name"]: c for c in o["customers_list"]}
    # two through inventory (their services use the OLT's ports), one by her address in the area the exchange covers
    assert set(names) == {"Acme Corp", "Ravi Kumar", "Meera Shah"}
    assert names["Acme Corp"]["how"] == "network" and names["Meera Shah"]["how"] == "area"
    assert names["Acme Corp"]["priority"] > names["Ravi Kumar"]["priority"]  # a business customer first
    assert o["severity"] == "sev2" and o["cause_code"] == "equipment" and o["eta"] and "outage" in o["title"].lower()
    # the network ticket and a ticket per customer, assigned to the CSR team
    assert o["parent_ticket_id"] and all(c["ticket_id"] for c in o["customers_list"])
    db = _db(client)
    try:
        csr = db.query(Position).filter(Position.name.like("CSR%")).one()
        owners = {m.entity_id: m.owner_position_id for m in db.query(EntityRecordMeta).filter(EntityRecordMeta.entity_type == "ticket")}
        assert all(owners.get(c["ticket_id"]) == csr.id for c in o["customers_list"])
        assert db.get(inv.InvItem, inv.resolve_item(db, w["tenant_id"], OLT).id).oper_status == "down"
    finally:
        db.close()
    # every customer told: the business on two channels (WhatsApp now, email for the record), consumers on one
    sent = dispatch(client)
    assert sent["simulated"] >= 4, sent
    msgs = client.get("/api/service-ops/notifications").json()
    started = [m for m in msgs if m["stage"] == "started"]
    by_party = {}
    for m in started:
        by_party.setdefault(m["party_id"], set()).add(m["channel"])
    assert by_party[w["acme"]] == {"email", "whatsapp"} or by_party[w["acme"]] == {"email", "sms"}
    assert len(by_party[w["ravi"]]) == 1 and by_party[w["ravi"]] <= {"whatsapp", "sms"}  # phone only
    for m in started:
        assert "{" not in m["body"] and m["status"] == "simulated"
        if m["channel"] == "sms":
            assert len(m["body"]) <= 160
    acme_email = next(m for m in started if m["party_id"] == w["acme"] and m["channel"] == "email")
    assert acme_email["address"] == "anita@acme.example" and "Anita" in acme_email["body"] and "TT-" in acme_email["body"]

    # the same alarm again only counts up; one on a port the OLT took down joins the incident
    assert alarm(client, node=OLT, severity="critical", event_type="node_down", source="NMS", external_id="A-1")["action"] == "duplicate"
    assert alarm(client, node=f"{OLT}/1/3", severity="major", event_type="link_down")["outage_number"] == number
    # an alarm on the exchange that feeds the OLT: the same incident, its root moves up
    up = alarm(client, node="BLR-EX-01", severity="critical", event_type="power", message="mains power lost")
    assert up["action"] == "correlated" and up["outage_number"] == number
    o = outage(client, number)
    assert o["root"].endswith("(BLR-EX-01)") and any("Root cause moved" in t["text"] for t in o["timeline"])

    # every alarm clears: monitoring; resolving closes the tickets and sends the all-clear
    for node, et in ((OLT, "node_down"), (f"{OLT}/1/3", "link_down"), ("BLR-EX-01", "power")):
        alarm(client, node=node, severity="clear", event_type=et, source="NMS", external_id="A-1" if node == OLT else "")
    assert outage(client, number)["status"] == "monitoring"
    r = client.post(f"/api/service-ops/outages/{number}/update", json={"status": "resolved", "note": "Power restored"})
    assert r.status_code == 200, r.text
    o = outage(client, number)
    assert o["status"] == "resolved" and o["resolved_at"]
    dispatch(client)
    resolved = [m for m in client.get("/api/service-ops/notifications").json() if m["stage"] == "resolved"]
    assert {m["party_id"] for m in resolved} == {w["acme"], w["ravi"], w["meera"]}
    db = _db(client)
    try:
        from app.models.assurance import TroubleTicket

        assert all(db.get(TroubleTicket, c["ticket_id"]).status == "resolved" for c in o["customers_list"])
        assert inv.resolve_item(db, w["tenant_id"], OLT).oper_status == "up"
    finally:
        db.close()
    overview = client.get("/api/service-ops/overview").json()
    assert overview["open_incidents"] == 0 and overview["resolved_30d"] == 1 and overview["mttr_minutes"] is not None


def test_minor_alarms_wait_and_a_storm_raises_a_degraded_incident(client):
    network(client)
    assert alarm(client, node=f"{OLT}/2/1", severity="minor", event_type="high_latency")["action"] == "watch"
    assert alarm(client, node=f"{OLT}/2/2", severity="minor", event_type="high_latency")["action"] == "watch"
    storm = alarm(client, node=f"{OLT}/2/3", severity="minor", event_type="high_latency")
    assert storm["action"] == "raised"
    o = outage(client, storm["outage_number"])
    assert o["severity"] == "sev3" and o["alarms"] == 3


def test_planned_maintenance_tells_customers_ahead_and_suppresses_its_alarms(client):
    w = network(client)
    soon = (utcnow() + dt.timedelta(hours=5, minutes=30) + dt.timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M")  # local (+05:30)
    end = (utcnow() + dt.timedelta(hours=5, minutes=30) + dt.timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")
    r = client.post("/api/service-ops/outages", json={"kind": "planned", "node": OLT, "starts_at": soon, "ends_at": end,
                                                       "description": "upgrade the OLT software"})
    assert r.status_code == 200, r.text
    number = r.json()["outage_number"]
    assert number.startswith("CHG-") and r.json()["status"] == "scheduled"
    dispatch(client)
    advance = [m for m in client.get("/api/service-ops/notifications").json() if m["stage"] == "advance"]
    assert {m["party_id"] for m in advance} >= {w["acme"], w["ravi"]}
    assert any(m["channel"] == "email" for m in advance if m["party_id"] == w["acme"])  # details to keep go by email
    # the work's own alarms raise nothing
    assert alarm(client, node=OLT, severity="critical", event_type="node_down")["action"] == "suppressed"
    db = _db(client)
    try:
        o = db.query(SoOutage).filter(SoOutage.number == number).one()
        o.starts_at = utcnow() - dt.timedelta(minutes=1)
        db.commit()
        ops.tick(db, w["tenant_id"])
        db.commit()
        assert db.query(SoOutage).filter(SoOutage.number == number).one().status == "in_progress"
        assert db.query(SoNotification).filter(SoNotification.stage == "started").count() >= 2
    finally:
        db.close()
    r = client.post(f"/api/service-ops/outages/{number}/update", json={"status": "completed"})
    assert r.status_code == 200, r.text
    assert outage(client, number)["status"] == "completed"
    bad = client.post(f"/api/service-ops/outages/{number}/update", json={"status": "in_progress"})
    assert bad.status_code == 400


def test_channel_choice_quiet_hours_opt_outs_and_throttling(client):
    s = {**ops.DEFAULTS, "channels": {"email": True, "sms": True, "whatsapp": True}, "quiet_start": "21:00", "quiet_end": "08:00", "utc_offset": "+05:30"}
    person = {"email": "a@b.example", "phone": "9876500001", "preferred": ""}
    unplanned = SimpleNamespace(kind="unplanned", status="investigating", service_types="mobile")
    consumer = SimpleNamespace(service_types="mobile", segment="B2C", stages="")
    # the mobile network is what is down: email first - SMS / WhatsApp may not arrive
    picks = svcops_notify.choose_channels("started", unplanned, consumer, person, None, s, [])
    assert picks[0][0] == "email" and "mobile network" in picks[0][1]
    broadband = SimpleNamespace(kind="unplanned", status="investigating", service_types="broadband")
    assert svcops_notify.choose_channels("started", broadband, SimpleNamespace(service_types="broadband", segment="B2C", stages=""), person, None, s, [])[0][0] == "whatsapp"
    # opted out of WhatsApp: SMS; opted out of everything: nothing
    pref = SimpleNamespace(opted_out="whatsapp", channels="")
    assert svcops_notify.choose_channels("started", broadband, SimpleNamespace(service_types="broadband", segment="B2C", stages=""), person, pref, s, [])[0][0] == "sms"
    assert svcops_notify.choose_channels("started", broadband, consumer, person, SimpleNamespace(opted_out="all", channels=""), s, []) == []
    # the all-clear goes where the first message went
    assert svcops_notify.choose_channels("resolved", broadband, consumer, person, None, s, ["sms"])[0][0] == "sms"
    # quiet hours: 23:00 local holds a consumer's message until 08:00; a business's unplanned outage goes at once
    night = dt.datetime(2026, 11, 23, 17, 30)  # 23:00 at +05:30
    when, why = svcops_notify.send_time("started", unplanned, consumer, None, s, night)
    assert when == dt.datetime(2026, 11, 24, 2, 30) and "quiet hours" in why
    assert svcops_notify.send_time("started", unplanned, SimpleNamespace(segment="B2B"), None, s, night)[0] == night
    # SMS stays in one segment
    _, body = svcops_notify.render({"subject": "", "sms": "{company}: " + "x" * 200}, "sms", {"company": "Acme", "area": "Here", "services": ""})
    assert len(body) <= 160

    w = network(client)
    out = alarm(client, node=OLT, severity="critical", event_type="node_down")
    number = out["outage_number"]
    db = _db(client)
    try:
        svcops_notify.save_preference(db, w["tenant_id"], w["ravi"], {"opted_out": "all"})
        db.commit()
    finally:
        db.close()
    # an ETA update within the gap after the first message is held back; the opted-out customer gets nothing
    r = client.post(f"/api/service-ops/outages/{number}/update", json={"eta": "in 6 hours"})
    assert r.status_code == 200, r.text
    assert r.json()["notifications"]["throttled"] >= 1
    preview = client.get(f"/api/service-ops/outages/{number}/preview?stage=resolved").json()
    assert preview["opted_out"] == 1 and preview["samples"] and all("{" not in x["body"] for x in preview["samples"])


def test_csr_desk_shows_the_outage_and_recurring_outages_raise_a_problem(client):
    w = network(client)
    first = alarm(client, node=OLT, severity="critical", event_type="node_down")["outage_number"]
    db = _db(client)
    try:
        from app.crm_core import csr_service

        ctx = csr_service.context(db, w["tenant_id"], w["ravi"])
        assert ctx["outages"] and ctx["outages"][0]["number"] == first and ctx["outages"][0]["ticket_id"]
    finally:
        db.close()
    assert client.post(f"/api/service-ops/outages/{first}/update", json={"status": "resolved", "note": "card reseated"}).status_code == 200
    second = alarm(client, node=OLT, severity="critical", event_type="node_down")["outage_number"]
    assert second != first
    r = client.post(f"/api/service-ops/outages/{second}/update", json={"status": "resolved"})
    assert r.status_code == 200, r.text
    problems = client.get("/api/service-ops/problems").json()
    assert len(problems) == 1 and set(problems[0]["outages"]) == {first, second} and problems[0]["source"] == "recurring"


def test_outage_sentences_are_recognised(client):
    from app.intent_engine import classifier, svcops_intents

    for text, code in [("The Koramangala exchange BLR-EX-01 is down", "INT-176"), ("Fibre cut at BLR-CAB-17", "INT-176"),
                       ("Schedule maintenance on BLR-EX-01 tomorrow 02:00 to 04:00", "INT-177"),
                       ("Resolve INC-000012 - fibre spliced", "INT-178"), ("ETA for INC-3 is 17:30", "INT-178"),
                       ("Notify the customers affected by INC-000003", "INT-179"), ("Send the all-clear for INC-3 by SMS", "INT-179")]:
        found = classifier._process_step(text, None)
        assert found is not None and found.intent_type == code, (text, found)
    # a bill adjustment for an outage is not a new outage
    found = classifier._process_step("Adjust the bill of Acme for the service outage in Koramangala", None)
    assert found is None or found.intent_type != "INT-176"
    e = svcops_intents.extract("INT-177", "Schedule maintenance on BLR-EX-01 tomorrow 02:00 to 04:00", {}, {})
    assert e["node"] == "BLR-EX-01" and e["starts_at"] == "tomorrow 02:00" and e["ends_at"] == "tomorrow 04:00"
    e = svcops_intents.extract("INT-178", "ETA for INC-3 is 17:30", {}, {})
    assert e["outage_number"] == "INC-000003" and e["eta"] == "17:30"
    e = svcops_intents.extract("INT-176", "Fibre cut at BLR-CAB-17", {}, {})
    assert e["event_type"] == "fibre_cut" and e["severity"] == "critical" and e["node"] == "BLR-CAB-17"
    s = {**ops.DEFAULTS}
    assert ops.local_to_utc(s, "tomorrow 02:00").hour == 20  # 02:00 at +05:30 is 20:30 UTC the day before
    assert re.match(r"\d{4}-", str(ops.local_to_utc(s, "in 2 hours")))


def test_through_the_intent_bar(client):
    network(client)
    r = client.post("/api/intents", json={"text": "The OLT BLR-EX-01-OLT-01 is down"})
    body = r.json()
    assert body["status"] == "executed", {k: body.get(k) for k in ("intent_type", "status", "error", "missing_fields")}
    assert body["intent_type"] == "INT-176" and body["result"]["action"] == "raised"
    number = body["result"]["outage_number"]
    r = client.post("/api/intents", json={"text": f"Cause of {number} is a power failure"}).json()
    assert r["status"] == "executed" and r["intent_type"] == "INT-178", r.get("error")
    assert outage(client, number)["cause"].lower().startswith("power failure")
