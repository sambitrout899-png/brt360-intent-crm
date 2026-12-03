"""The sales analyst on the Sales Pipeline and Lead insights pages (crm_core/sales_analyst.py): every lead as facts, what
stands out across the combinations of fields (tested for significance), and questions turned into pivots - filters,
exclusions, periods, two dimensions, top N - answered with the numbers."""

import datetime as dt

from app.models.crm import Lead, LeadStatus, Opportunity, OpportunityStage, Party, PartyProfile
from app.models.lead_tracking import LeadGeo
from app.models.lifecycle import EntityStateHistory
from app.timeutils import utcnow

A = "/api/lead-tracking/analyst"


def _world(client):
    """60 leads: Karnataka referral leads win almost always, Maharashtra cold calls almost never; a few open, a few rejected."""
    now = utcnow()
    plan = []
    for i in range(20):
        plan.append(("Karnataka", "Bengaluru", "Referral", "won" if i < 17 else "lost", "Fibre 100", "B2B"))
    for i in range(20):
        plan.append(("Maharashtra", "Mumbai", "Cold call", "lost" if i < 17 else "won", "Fibre 100", "B2C"))
    for i in range(12):
        plan.append(("Karnataka", "Mysuru", "Campaign", "won" if i % 2 else "lost", "Mobile 30GB", "B2C"))
    for i in range(5):
        plan.append(("Tamil Nadu", "Chennai", "Campaign", "open", "Fibre 100", "B2B"))
    for i in range(3):
        plan.append(("Tamil Nadu", "Chennai", "Web", "rejected", "Fibre 100", "B2B"))
    with client.TestSessionLocal() as db:
        for n, (state, city, source, outcome, product, seg) in enumerate(plan):
            party = Party(tenant_id=1, name=f"Analyst Co {n}")
            db.add(party)
            db.flush()
            db.add(PartyProfile(party_id=party.id, segment=seg, account_status="prospect"))
            created = now - dt.timedelta(days=40 - n % 25)
            lead = Lead(tenant_id=1, party_id=party.id, source=source, region="South" if state != "Maharashtra" else "West",
                        owner_name="Unassigned", propensity_score=0.5, created_at=created, interested_offering_name=product,
                        status=LeadStatus.rejected if outcome == "rejected" else LeadStatus.qualified if outcome != "open" else LeadStatus.pending_qualification)
            db.add(lead)
            db.flush()
            db.add(LeadGeo(tenant_id=1, lead_id=lead.id, country="India", state=state, district=city, city=city, source="manual"))
            if outcome in ("won", "lost"):
                opp = Opportunity(tenant_id=1, lead_id=lead.id, name=f"Deal {n}", stage=OpportunityStage(outcome), offering_name=product,
                                  created_at=created + dt.timedelta(days=1))
                db.add(opp)
                db.flush()
                db.add(EntityStateHistory(tenant_id=1, entity_type="opportunity", entity_id=opp.id, from_state="quoted", to_state=outcome,
                                          created_at=min(created + dt.timedelta(days=4 if source == "Referral" else 9), now - dt.timedelta(hours=1))))
            if outcome == "rejected":
                db.add(EntityStateHistory(tenant_id=1, entity_type="lead", entity_id=lead.id, from_state="pending_qualification", to_state="rejected",
                                          created_at=created + dt.timedelta(days=2)))
        db.commit()


def test_lead_search_reads_places_outcomes_exclusions_and_misspellings(client):
    _world(client)

    def find(text):
        r = client.post("/api/lead-tracking/search", json={"text": text})
        assert r.status_code == 200, r.text
        out = r.json()
        return out, [l for l in out["leads"] if l["customer"].startswith("Analyst Co")]

    out, mine = find("won leads in Karnataka")
    assert len(mine) == 23 and all(l["status"] == "won" and l["state"] == "Karnataka" for l in mine)
    kinds = {u["kind"] for u in out["understood"]}
    assert {"status", "value"} <= kinds
    out, mine = find("won leads in Karnataka excluding referral")
    assert len(mine) == 6 and all(l["source"] == "Campaign" for l in mine)
    assert any(u["kind"] == "exclude" for u in out["understood"])
    _, mine = find("rejected leads in chennai")
    assert len(mine) == 3
    _, mine = find("open leads in Tamil Nadu")
    assert len(mine) == 5 and {l["status"] for l in mine} == {"open"}
    # a near spelling of a place
    out, mine = find("lost leads mysoru")
    assert out["did_you_mean"] == "mysuru" and len(mine) == 6
    # a lead number; a customer by name
    one = mine[0]["lead_id"]
    out, _ = find(f"#{one}")
    assert out["count"] == 1 and out["leads"][0]["lead_id"] == one
    out, _ = find("analyst co 7")
    assert any(l["customer"] == "Analyst Co 7" for l in out["leads"])
    # a word nothing has: nothing, and the word is named
    out, _ = find("leads zzqxv")
    assert out["count"] == 0 and out["unmatched"] == ["zzqxv"]
    # numbers: older than / a value range, read back
    out, mine = find("open leads older than 20 days in Tamil Nadu")
    assert any(u["kind"] == "number" for u in out["understood"]) and all(l["age_days"] >= 20 for l in mine)
    out, _ = find("leads over 50k")
    assert any("at least" in u["text"] for u in out["understood"])


def test_lead_report_has_a_monthly_trend(client):
    _world(client)
    rep = client.get("/api/lead-tracking/report?group_by=state").json()
    assert rep["trend"] and sum(t["leads"] for t in rep["trend"]) == rep["totals"]["leads"]
    assert all({"key", "won", "lost", "won_mrc", "cost"} <= set(t) for t in rep["trend"])


def test_facts_insights_and_questions(client):
    _world(client)
    facts = client.get(f"{A}/facts").json()
    mine = [r for r in facts["rows"] if r["customer"].startswith("Analyst Co")]
    assert len(mine) == 60
    first = next(r for r in mine if r["state"] == "Karnataka" and r["source"] == "Referral")
    assert first["product"] == "Fibre 100" and first["segment"] == "B2B" and first["status"] in ("won", "lost") and first["quarter"].count("-Q") == 1

    # what stands out: Karnataka/Referral wins, Maharashtra/Cold call loses - found, with the pivot to see it
    ins = client.get(f"{A}/insights").json()
    texts = " | ".join(i["title"] + ": " + i["text"] for i in ins["insights"])
    assert any(i["kind"] == "win" and i["tone"] == "good" and ("Referral" in i["title"] or "Karnataka" in i["title"]) for i in ins["insights"]), texts
    assert any(i["kind"] == "win" and i["tone"] == "bad" and ("Cold call" in i["title"] or "Maharashtra" in i["title"]) for i in ins["insights"]), texts
    assert all(i["pivot"]["rows"] for i in ins["insights"]) and ins["suggested"]

    def ask(text):
        r = client.post(f"{A}/ask", json={"text": text, "use_ai": False})
        assert r.status_code == 200, r.text
        return r.json()

    # two dimensions, a measure, an exclusion
    out = ask("win rate by state and source excluding Maharashtra")
    assert out["spec"]["rows"] == "state" and out["spec"]["cols"] == "source" and out["spec"]["measure"] == "win_pct"
    assert {"field": "state", "op": "not_in", "values": ["Maharashtra"]} in out["spec"]["filters"]
    assert "Maharashtra" not in out["result"]["row_keys"]
    cell = out["result"]["cells"]["Karnataka␟Referral"]
    assert cell["won"] == 17 and cell["lost"] == 3 and cell["win_pct"] == 85.0
    assert any("Best combination: Karnataka × Referral" in s for s in out["answer"]), out["answer"]

    # a value said outright filters; "city-wise" is a breakdown
    out = ask("city wise conversion for B2C leads in Karnataka")
    assert out["spec"]["rows"] == "city" and out["spec"]["measure"] == "conversion_pct"
    assert {"field": "segment", "op": "in", "values": ["B2C"]} in out["spec"]["filters"]
    assert {"field": "state", "op": "in", "values": ["Karnataka"]} in out["spec"]["filters"]
    assert out["result"]["row_keys"] == ["Mysuru"]

    # who / lowest / cycle time; a period
    out = ask("which source has the fastest cycle time this year?")
    assert out["spec"]["rows"] == "source" and out["spec"]["measure"] == "avg_cycle_days" and out["spec"]["order"] == "asc"
    assert out["result"]["row_keys"][0] == "Referral"
    assert any(f["field"] == "created" for f in out["spec"]["filters"])

    # top N, won leads counted
    out = ask("top 2 cities by won leads")
    assert out["spec"]["rows"] == "city" and out["spec"]["top"] == 2 and len(out["result"]["row_keys"]) == 2
    assert out["result"]["row_keys"][0] == "Bengaluru"

    # the trend, by outcome
    out = ask("leads by month and outcome")
    assert out["spec"]["rows"] == "month" and out["spec"]["cols"] == "status"

    # what it means and what to do (no AI model here: the rules)
    ex = client.post(f"{A}/explain", json={"title": "What stands out", "facts": [f"{i['title']}: {i['text']}" for i in ins["insights"]], "use_ai": False}).json()
    assert ex["by"] == "rules" and ex["headline"] and ex["actions"]
