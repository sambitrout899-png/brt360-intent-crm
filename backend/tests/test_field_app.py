"""The mobile app (/m, crm_core/field_app.py): a sales executive's new lead in one screen (prospect + lead through their
intents, placed where the phone is, the visit logged) and visits on their leads; a field engineer's jobs - on the way,
arrived (stamped against the site fence), steps, parts, finished; every entry from the phone made once, however often
it is sent again."""

import datetime as dt

from app.models.accounts import ServiceAccount
from app.models.assurance import Technician
from app.models.orders import BillingAccount
from app.models.catalog import ProductOffering
from app.models.crm import Lead, Party
from app.models.field_app import FieldAppSubmission
from app.timeutils import utcnow

M = "/api/field-app"
FS = "/api/field-service"


def _sync(client, ref, kind, data, user_id=None):
    headers = {"X-Test-User-Id": str(user_id)} if user_id else {}
    return client.post(f"{M}/sync", json={"client_ref": ref, "kind": kind, "data": data}, headers=headers)


def test_a_new_lead_from_the_phone_is_made_once_and_its_visits_are_logged(client):
    with client.TestSessionLocal() as db:
        db.add(ProductOffering(tenant_id=1, name="Business Fibre 200", segment="B2B", price=2500, composition="Business Fibre 200"))
        db.commit()
    me = client.get(f"{M}/me").json()
    assert me["sales"] and me["can_change"]
    form = client.get(f"{M}/lead-form", params={"segment": "B2B"}).json()
    assert form["segment"] == "B2B" and form["products"] and form["default_source"] == "field_visit"
    assert not {f["key"] for f in form["party_fields"]} & {"name", "phone", "segment"}  # never asked twice
    product = form["products"][0]

    lead = {"name": "Kaveri Textiles Pvt Ltd", "phone": "9876501234", "segment": "B2B", "product": product,
            "notes": "Needs 200 Mbps at the new unit", "lat": 12.9716, "lon": 77.5946, "area": "Peenya", "minutes": 20}
    first = _sync(client, "phone-ref-0001", "lead.new", lead)
    assert first.status_code == 200, first.text
    out = first.json()
    assert out["lead_id"] and out["placed"] and "saved" in out["message"]
    again = _sync(client, "phone-ref-0001", "lead.new", lead).json()  # the phone sends its queue again
    assert again["already"] and again["lead_id"] == out["lead_id"]
    with client.TestSessionLocal() as db:
        party = db.query(Party).filter(Party.name == "Kaveri Textiles Pvt Ltd").one()
        assert party.phone and db.query(Lead).filter(Lead.party_id == party.id).count() == 1
        row = db.get(Lead, out["lead_id"])
        assert row.interested_offering_name == product and row.source == "field_visit"
        assert db.query(FieldAppSubmission).filter(FieldAppSubmission.client_ref == "phone-ref-0001").count() == 1

    # no base location set: the visit's time is kept, the km isn't guessed
    assert out["visit"]["minutes"] == 20 and out["visit"]["travel_km"] == 0 and "Km not counted" in out["warning"]

    mine = client.get(f"{M}/leads").json()
    card = next(r for r in mine["leads"] if r["id"] == out["lead_id"])
    assert card["customer"] == "Kaveri Textiles Pvt Ltd" and card["place"] == "Peenya" and card["lat"] == 12.9716
    assert mine["today"]["touches"] >= 1 and mine["today"]["new"] >= 1
    assert client.get(f"{M}/leads", params={"q": "kaveri"}).json()["leads"][0]["id"] == out["lead_id"]

    call = _sync(client, "phone-ref-0002", "lead.visit", {"lead_id": out["lead_id"], "kind": "call", "minutes": 10, "notes": "Sent the brochure"})
    assert call.status_code == 200, call.text
    detail = client.get(f"{M}/leads/{out['lead_id']}").json()
    assert [w["kind"] for w in detail["work"]] == ["call", "visit"] and detail["work"][0]["notes"] == "Sent the brochure"

    # what the intent refuses comes back as the reason, and nothing is kept for that reference
    bad = _sync(client, "phone-ref-0003", "lead.new", {"name": "Bad Phone Co", "phone": "12", "segment": "B2B"})
    assert bad.status_code == 400 and bad.json()["detail"]
    assert _sync(client, "phone-ref-0004", "lead.new", {"name": ""}).status_code == 400
    assert _sync(client, "phone-ref-0005", "nope", {}).status_code == 400


def test_an_installation_engineer_is_on_the_roster_and_anyone_else_is_told_why_not(client):
    from app.crm_core import fs_roster
    from app.models.auth import UserRole
    from app.models.lifecycle import Position, PositionMember
    from app.seed import get_or_create_user

    assert fs_roster._matches("Installation Engineer", ["Installer Engineer"])
    assert fs_roster._matches("Installation Engineers - South", ["Installer Engineer"])
    assert not fs_roster._matches("Sales Engineer", ["Installer Engineer"])
    with client.TestSessionLocal() as db:
        pos = Position(tenant_id=1, name="Installation Engineer", data_scope="own")
        clerk_pos = Position(tenant_id=1, name="Billing Clerk", data_scope="own")
        db.add_all([pos, clerk_pos])
        db.flush()
        installer = get_or_create_user(db, tenant_id=1, email="ravi.install@field.test", password="not-used-here", name="Ravi Installer", role=UserRole.agent)
        clerk = get_or_create_user(db, tenant_id=1, email="clerk@field.test", password="not-used-here", name="Asha Clerk", role=UserRole.agent)
        db.add_all([PositionMember(position_id=pos.id, user_id=installer.id, is_primary=True),
                    PositionMember(position_id=clerk_pos.id, user_id=clerk.id, is_primary=True)])
        db.commit()
        installer_id, clerk_id = installer.id, clerk.id
    on = client.get(f"{M}/me", headers={"X-Test-User-Id": str(installer_id)})
    assert on.status_code == 200 and on.json()["field"] and on.json()["technician_id"], on.text
    off = client.get(f"{M}/me", headers={"X-Test-User-Id": str(clerk_id)})
    if off.status_code == 200:  # the clerk's role may not open either page at all - then the app isn't theirs
        note = off.json()["field_note"]
        assert not off.json()["field"] and "Billing Clerk" in note and "Installer Engineer" in note and "Who the field engineers are" in note


def _job_for(client, engineer_name):
    assert client.post(f"{FS}/setup/sample", json={"timezone": "UTC"}).status_code == 200
    with client.TestSessionLocal() as db:
        party = Party(tenant_id=1, name="Hebbal Clinic", phone="9845012345")
        db.add(party)
        db.flush()
        ba = BillingAccount(tenant_id=1, party_id=party.id, status="active")
        db.add(ba)
        db.flush()
        db.add(ServiceAccount(tenant_id=1, billing_account_id=ba.id, name="Hebbal Clinic HQ"))
        db.commit()
        pid = party.id
        tech = db.query(Technician).filter(Technician.name == engineer_name).one()
        tech_id, user_id = tech.id, tech.user_id
    template = next(t for t in client.get(f"{FS}/templates").json() if t["name"] == "CPE swap")
    asset = client.post(f"{FS}/assets", json={"party_id": pid, "product_name": "Router CPE", "serial_number": "RC-9001"}).json()
    sr = client.post(f"{FS}/requests", json={"description": "No internet", "party_id": pid, "asset_id": asset["id"]}).json()
    act = client.post(f"{FS}/requests/{sr['id']}/activities", json={"template_id": template["id"]}).json()
    start = (utcnow() + dt.timedelta(minutes=30)).replace(microsecond=0).isoformat()
    booked = client.post(f"{FS}/activities/{act['id']}/book", json={"technician_id": tech_id, "start": start, "force": True})
    assert booked.status_code == 200, booked.text
    return act["id"], user_id


def test_a_field_engineers_day_on_the_phone(client):
    activity_id, engineer = _job_for(client, "Dev Prakash")
    h = {"X-Test-User-Id": str(engineer)}
    me = client.get(f"{M}/me", headers=h).json()
    assert me["field"] and me["technician_id"]
    day = client.get(f"{M}/jobs", headers=h).json()
    job = next(j for j in day["today"] if j["id"] == activity_id)
    assert job["phone"] == "9845012345" and job["stage"] == "planned" and job["steps_total"] == 4

    detail = client.get(f"{M}/jobs/{activity_id}", headers=h).json()
    assert detail["closes"] is None and len(detail["steps"]) == 4 and detail["trunk"]

    assert _sync(client, "eng-1", "job.status", {"activity_id": activity_id, "status": "en_route", "lat": 13.03, "lon": 77.59}, engineer).status_code == 200
    on_site = _sync(client, "eng-2", "job.status", {"activity_id": activity_id, "status": "on_site", "lat": 13.0355, "lon": 77.597}, engineer)
    assert on_site.status_code == 200 and on_site.json()["stage"] == "on_site"
    step = detail["steps"][0]["text"]
    assert _sync(client, "eng-3", "job.step", {"activity_id": activity_id, "text": step, "done": True}, engineer).status_code == 200
    part = detail["trunk"][0]["product_name"]
    assert _sync(client, "eng-4", "job.part", {"activity_id": activity_id, "product_name": part, "quantity": 1}, engineer).status_code == 200
    assert _sync(client, "eng-5", "job.expense", {"activity_id": activity_id, "kind": "parking", "amount": 40}, engineer).status_code == 200
    done = _sync(client, "eng-6", "job.finish", {"activity_id": activity_id, "resolution_code": "Replaced CPE", "notes": "Customer happy",
                                                   "signature": "Dr Rao", "lat": 13.0355, "lon": 77.597}, engineer)
    assert done.status_code == 200, done.text
    after = client.get(f"{M}/jobs/{activity_id}", headers=h).json()
    assert after["status"] == "complete" and after["stage"] == "done" and after["signature"] == "Dr Rao"
    assert after["steps"][0]["done"] and any(p["product_name"] == part for p in after["parts"])
    assert any(j["id"] == activity_id for j in client.get(f"{M}/jobs", headers=h).json()["done"])
    # sent again after the phone came back online: answered, not done twice
    assert _sync(client, "eng-6", "job.finish", {"activity_id": activity_id}, engineer).json()["already"]

    # another engineer can't open or change it
    with client.TestSessionLocal() as db:
        other = db.query(Technician).filter(Technician.name == "Simran Kaur").one().user_id
    assert client.get(f"{M}/jobs/{activity_id}", headers={"X-Test-User-Id": str(other)}).status_code == 404
    assert _sync(client, "sim-1", "job.status", {"activity_id": activity_id, "status": "on_site"}, other).status_code == 404
