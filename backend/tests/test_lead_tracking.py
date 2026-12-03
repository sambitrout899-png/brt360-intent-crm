"""Lead effort, cost and geography (crm_core/lead_tracking_service.py): who owned and worked a lead and for how long, what
it cost (time x hourly cost + km measured on the map x rate + expenses), where it is (country / state / district / city),
the report "as of" any date - and the lead KPIs and cost-of-sale deduction in the Performance Index."""

import datetime as dt

from app.crm_core import lifecycle_service
from app.documents import read_xlsx
from app.licensing import LEGACY_MODULES
from app.models.auth import User, UserRole
from app.models.comms import CmAddress
from app.models.crm import Lead, LeadStatus, Opportunity, OpportunityStage, Party
from app.models.lead_tracking import LeadWorkLog
from app.models.lifecycle import EntityAssignmentHistory, EntityStateHistory
from app.models.tenant import Tenant
from app.seed import get_or_create_user
from app.timeutils import utcnow

L = "/api/lead-tracking"
OFFICE = (12.9352, 77.6245)  # Koramangala


def _user(client, email, role=UserRole.agent):
    with client.TestSessionLocal() as db:
        u = get_or_create_user(db, tenant_id=1, email=email, password="x-not-used", name=email.split("@")[0].replace(".", " ").title(), role=role)
        db.commit()
        return u.id


def _admin_id(client):
    with client.TestSessionLocal() as db:
        return db.query(User).filter(User.email == "test-admin@default.local").one().id


def _lead(client, name, street, city, region, pin, days_ago=10, status=LeadStatus.qualified, stage=None, owner_id=None, closed_days_ago=None):
    with client.TestSessionLocal() as db:
        now = utcnow()
        party = Party(tenant_id=1, name=name)
        db.add(party)
        db.flush()
        db.add(CmAddress(tenant_id=1, party_id=party.id, raw=f"{name}, {street}, {city} {pin}", street=street, city=city, region=region,
                         postal_code=pin, country="", kind="service", is_primary=True))
        lead = Lead(tenant_id=1, party_id=party.id, source="web", region="South", owner_name="Unassigned", propensity_score=0.6, status=status,
                    created_at=now - dt.timedelta(days=days_ago))
        db.add(lead)
        db.flush()
        if stage is not None:
            opp = Opportunity(tenant_id=1, lead_id=lead.id, name=f"{name} deal", stage=stage, created_at=now - dt.timedelta(days=days_ago - 1))
            db.add(opp)
            db.flush()
            if stage in (OpportunityStage.won, OpportunityStage.lost):
                db.add(EntityStateHistory(tenant_id=1, entity_type="opportunity", entity_id=opp.id, from_state="quoted", to_state=stage.value,
                                          created_at=now - dt.timedelta(days=closed_days_ago or 0)))
        if status == LeadStatus.rejected:
            db.add(EntityStateHistory(tenant_id=1, entity_type="lead", entity_id=lead.id, from_state="pending_qualification", to_state="rejected",
                                      created_at=now - dt.timedelta(days=closed_days_ago or 0)))
        if owner_id:
            lifecycle_service.assign(db, 1, "lead", lead.id, owner_id, None, "territory", "manual")
            h = db.query(EntityAssignmentHistory).filter(EntityAssignmentHistory.entity_id == lead.id, EntityAssignmentHistory.entity_type == "lead").one()
            h.created_at = lead.created_at
        db.commit()
        return lead.id


def test_cost_rates_are_set_in_bulk_or_imported_all_or_nothing(client):
    a = _user(client, "bulk.one@default.local")
    b = _user(client, "bulk.two@default.local")
    c = _user(client, "bulk.three@default.local")
    as_rep = {"X-Test-User-Id": str(a)}
    assert client.put(f"{L}/rates/bulk", json={"user_ids": [a], "hourly_cost": 5}, headers=as_rep).status_code == 403  # administrators only
    r = client.put(f"{L}/rates/bulk", json={"user_ids": [a, b], "hourly_cost": 750, "per_km": 9})
    assert r.status_code == 200 and r.json()["changed"] == 2
    people = {p["user_id"]: p for p in r.json()["people"]}
    assert people[a]["hourly_cost"] == 750 and people[b]["per_km"] == 9 and not people[c]["set"]
    assert "positions" in people[a] and people[a]["email"] == "bulk.one@default.local"
    # only what is given changes
    r = client.put(f"{L}/rates/bulk", json={"user_ids": [a], "per_km": 15})
    people = {p["user_id"]: p for p in r.json()["people"]}
    assert people[a]["hourly_cost"] == 750 and people[a]["per_km"] == 15
    assert client.put(f"{L}/rates/bulk", json={"user_ids": [a]}).status_code == 400  # nothing to set
    # back to the default
    r = client.put(f"{L}/rates/bulk", json={"user_ids": [a, b], "reset": True})
    assert r.status_code == 200 and not any(p["set"] for p in r.json()["people"] if p["user_id"] in (a, b))
    # an imported sheet: by e-mail or name, the default row too; one unknown person -> nothing saved
    bad = client.put(f"{L}/rates/bulk", json={"items": [{"email": "bulk.one@default.local", "hourly_cost": 500},
                                                       {"email": "nobody@nowhere.test", "hourly_cost": 1}]})
    assert bad.status_code == 400 and "nobody@nowhere.test" in bad.json()["detail"]
    assert not next(p for p in client.get(f"{L}/rates").json()["people"] if p["user_id"] == a)["set"]
    ok = client.put(f"{L}/rates/bulk", json={"items": [{"email": "bulk.one@default.local", "hourly_cost": 500, "per_km": 8},
                                                      {"name": "Bulk Three", "per_km": 11}, {"name": "Default", "hourly_cost": 640}]})
    assert ok.status_code == 200 and ok.json()["changed"] == 3
    out = ok.json()
    people = {p["user_id"]: p for p in out["people"]}
    assert people[a]["hourly_cost"] == 500 and people[c]["per_km"] == 11 and out["default"]["hourly_cost"] == 640


def test_owners_effort_cost_travel_on_the_map_and_where_the_lead_is(client):
    admin_id = _admin_id(client)
    rep_id = _user(client, "asha.rep@default.local")
    other_id = _user(client, "ravi.rep@default.local")
    as_rep = {"X-Test-User-Id": str(rep_id)}
    assert client.put(f"{L}/rates", json={"hourly_cost": 600, "per_km": 12}).status_code == 200  # the organisation's default
    r = client.put(f"{L}/rates", json={"user_id": rep_id, "hourly_cost": 900, "base_label": "Koramangala office",
                                       "base_lat": OFFICE[0], "base_lon": OFFICE[1]})
    assert r.status_code == 200 and r.json()["hourly_cost"] == 900
    assert client.put(f"{L}/rates", json={"hourly_cost": 1}, headers=as_rep).status_code == 403  # rates are the administrators'
    seen = client.get(f"{L}/rates", headers=as_rep).json()
    assert [p["user_id"] for p in seen["people"]] == [rep_id]  # not what colleagues cost

    client.post("/api/gis/connect-simulated")  # the operator's GIS (simulated) gives the district and the position
    lead_id = _lead(client, "Acme Software", "100 Feet Road, Indiranagar", "Bengaluru", "Karnataka", "560038", days_ago=10, stage=OpportunityStage.qualified)
    with client.TestSessionLocal() as db:  # first the admin owned it, then handed it to the rep 4 days ago
        lead = db.get(Lead, lead_id)
        lifecycle_service.get_meta(db, 1, "lead", lead_id).owner_user_id = admin_id
        lifecycle_service.assign(db, 1, "lead", lead_id, rep_id, None, "hand-over", "manual")
        db.query(EntityAssignmentHistory).filter(EntityAssignmentHistory.entity_id == lead_id).one().created_at = utcnow() - dt.timedelta(days=4)
        db.commit()

    assert client.post(f"{L}/leads/{lead_id}/work", json={"kind": "call", "minutes": 30, "notes": "intro call"}).status_code == 201
    visit = client.post(f"{L}/leads/{lead_id}/work", json={"kind": "visit", "minutes": 90, "other_cost": 150}, headers=as_rep)
    assert visit.status_code == 201, visit.text
    v = visit.json()
    assert v["distance_source"] == "map" and v["travel_km"] > 2  # Koramangala -> Indiranagar and back, by road
    assert v["labour_cost"] == 1350 and v["travel_cost"] == round(v["travel_km"] * 12, 2)  # the rep's own hourly cost, the default per km
    assert client.post(f"{L}/leads/{lead_id}/work", json={"kind": "call", "minutes": 10, "user_id": other_id}, headers=as_rep).status_code == 400

    s = client.get(f"{L}/leads/{lead_id}").json()
    geo = s["geo"]
    assert (geo["country"], geo["state"], geo["district"], geo["city"], geo["locality"]) == ("India", "Karnataka", "Bengaluru Urban", "Bengaluru", "Indiranagar")
    assert geo["lat"] is not None and geo["source"] == "gis"
    owner = s["people"][0]
    assert owner["user_id"] == rep_id and owner["is_owner"] and 3.9 <= owner["owned_days"] <= 4.1 and owner["hours"] == 1.5
    admin = next(p for p in s["people"] if p["user_id"] == admin_id)
    assert 5.9 <= admin["owned_days"] <= 6.1 and admin["labour_cost"] == 300
    assert [t["user_id"] for t in s["tenures"]] == [admin_id, rep_id]
    assert s["totals"]["cost"] == round(300 + 1350 + v["travel_cost"] + 150, 2) and s["lead"]["status"] == "converted"

    admin_entry = next(w for w in s["work"] if w["user_id"] == admin_id)
    assert client.delete(f"{L}/work/{admin_entry['id']}", headers=as_rep).status_code == 400  # not theirs
    fixed = client.put(f"{L}/leads/{lead_id}/geo", json={"district": "Bengaluru East"}).json()
    assert fixed["district"] == "Bengaluru East" and fixed["source"] == "manual"


def test_report_by_geography_as_of_a_date_and_the_salesperson_kpis(client):
    rep_id = _user(client, "meera.rep@default.local")
    client.put(f"{L}/rates", json={"hourly_cost": 1000, "per_km": 10})
    blr = _lead(client, "Blr Won", "MG Road", "Bengaluru", "Karnataka", "560001", days_ago=40, stage=OpportunityStage.won, owner_id=rep_id, closed_days_ago=2)
    mum = _lead(client, "Mum Open", "Nariman Point", "Mumbai", "", "400021", days_ago=20, stage=OpportunityStage.quoted, owner_id=rep_id)
    _lead(client, "Mys Rejected", "Saraswathipuram", "Mysuru", "Karnataka", "570009", days_ago=15, status=LeadStatus.rejected, owner_id=rep_id,
          closed_days_ago=5)
    with client.TestSessionLocal() as db:
        db.add(LeadWorkLog(tenant_id=1, lead_id=blr, user_id=rep_id, kind="visit", minutes=120, travel_mode="car", travel_km=30, distance_source="entered",
                           labour_cost=2000, travel_cost=300, worked_at=utcnow() - dt.timedelta(days=3)))
        db.add(LeadWorkLog(tenant_id=1, lead_id=mum, user_id=rep_id, kind="call", minutes=60, labour_cost=1000, worked_at=utcnow() - dt.timedelta(days=1)))
        db.commit()

    rep = client.get(f"{L}/report", params={"group_by": "state"}).json()
    by = {g["key"]: g for g in rep["groups"]}
    assert by["Karnataka"]["leads"] >= 2 and by["Karnataka"]["won"] >= 1 and by["Karnataka"]["rejected"] >= 1
    assert by["Maharashtra"]["leads"] >= 1  # the state from the PIN code when the address doesn't say
    assert rep["drill_to"] == "district"
    me = next(p for p in rep["salespeople"] if p["user_id"] == rep_id)
    assert me["leads_owned"] == 3 and me["won"] == 1 and me["rejected"] == 1 and me["cost"] == 3300 and me["hours"] == 3.0 and me["km"] == 30
    assert me["cost_per_win"] == 3300

    mh = client.get(f"{L}/report", params={"group_by": "district", "state": "Maharashtra"}).json()
    assert [g["key"] for g in mh["groups"]] == ["Mumbai"] and mh["lead_count"] == 1
    back = client.get(f"{L}/report", params={"group_by": "city", "as_of": (utcnow() - dt.timedelta(days=10)).date().isoformat()}).json()
    blr_then = next(r for r in back["leads"] if r["lead_id"] == blr)
    assert blr_then["status"] == "converted" and blr_then["cost"] == 0  # not won yet, nothing spent yet
    assert mum not in {r["lead_id"] for r in back["leads"] if r["status"] == "won"}

    x = client.get(f"{L}/report.xlsx", params={"group_by": "state"})
    assert x.status_code == 200
    sheets = dict(read_xlsx(x.content))
    assert {"About", "By State", "Salespeople", "Leads"} <= set(sheets)

    # the Performance Index: lead KPIs, and a cost-of-sale deduction on the incentive
    with client.TestSessionLocal() as db:
        db.get(Tenant, 1).licensed_modules = [*LEGACY_MODULES, "performance_incentives"]
        db.commit()
    payee = client.post("/api/performance/payees", json={"kind": "staff", "user_id": rep_id, "role_label": "Key-account manager"}).json()
    s = client.post("/api/performance/schemes", json={
        "name": "Leads", "family": "sales", "plan_amount": 10000, "index_floor": 0, "cost_of_sale_pct": 10,
        "slabs": [{"from": 0, "to": None, "mode": "pro_rata"}],
        "kpis": [{"key": "lead_conversion", "weight": 50, "target": 25}, {"key": "lead_cost_per_win", "weight": 25, "target": 5000},
                 {"key": "cost_of_sale", "weight": 25, "target": 5}]}).json()
    assert s["cost_of_sale_pct"] == 10
    client.put(f"/api/performance/schemes/{s['id']}/members", json={"members": [{"payee_id": payee["id"]}]})
    period = client.get(f"/api/performance/schemes/{s['id']}/periods", params={"current": True}).json()[0]
    out = client.post(f"/api/performance/periods/{period['id']}/compute")
    assert out.status_code == 200, out.text
    card = client.get(f"/api/performance/periods/{period['id']}/scorecards").json()["scorecards"][0]
    kpis = {k["key"]: k for k in card["kpis"]}
    if dt.date.fromisoformat(period["start"]) <= (utcnow() - dt.timedelta(days=5)).date():  # the closes and the work fall in this month
        assert kpis["lead_conversion"]["value"] == 50.0  # 1 won of 2 closed (the rejected one counts)
        assert kpis["cost_of_sale"]["value"] == 100.0  # spent, booked nothing
        assert kpis["lead_cost_per_win"]["value"] == 3300.0
    import json

    from app.models.performance import PiStatement

    with client.TestSessionLocal() as db:
        st = db.query(PiStatement).filter(PiStatement.period_id == period["id"]).one()
        adjustments = json.loads(st.adjustments_json or "[]")
        if st.earned > 0 and kpis["cost_of_sale"]["value"] is not None:
            cut = next(a for a in adjustments if a["kind"] == "cost_of_sale")
            assert cut["amount"] == -330.0  # 10% of the 3,300 spent on leads
