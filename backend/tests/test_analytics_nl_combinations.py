"""Ask in plain English (analytics/nl.py) - the combinations: several measures, rates, number conditions, exclusions,
named months and ranges, "this vs last", "X-wise", values from the data and from the lead's location, lowest/highest
- read by the rules (no AI model) and run by the engine with the right numbers."""

from app.models.crm import Lead
from app.models.lead_tracking import LeadGeo
from app.timeutils import utcnow
from tests.test_analytics import _seed


def _ask(client, text):
    r = client.post("/api/analytics/ask", json={"text": text, "use_ai": False})
    assert r.status_code == 200, (text, r.text)
    return r.json()


def _flt(out, field):
    return [f for f in out["spec"]["filters"] if f["field"] == field]


def test_combinations_are_read_and_answered(client):
    _seed(client)
    with client.TestSessionLocal() as db:  # where the leads are: referrals in Karnataka, cold calls in Maharashtra
        for lead in db.query(Lead).all():
            ka = lead.source == "Referral"
            db.add(LeadGeo(tenant_id=lead.tenant_id, lead_id=lead.id, country="India", state="Karnataka" if ka else "Maharashtra",
                           city="Bengaluru" if ka else "Mumbai", source="manual"))
        db.commit()
    from app.analytics import nl
    nl._VALUE_CACHE.clear()

    # a rate, by two dimensions, the lowest first
    out = _ask(client, "which owner and source has the lowest win rate?")
    assert out["spec"]["entity"] == "opportunity"
    assert out["spec"]["measures"] == [{"field": "win_pct", "agg": "avg", "label": "Win rate %"}]
    assert [d["field"] for d in out["spec"]["dimensions"]][:1] == ["lead.source"] or "lead.source" in [d["field"] for d in out["spec"]["dimensions"]]
    rows = out["result"]["rows"]
    assert rows and out["spec"]["sort"][0]["dir"] == "asc"
    by_source = _ask(client, "win rate by source")["result"]["rows"]
    rates = {r["lead.source"]: r["avg(win_pct)"] for r in by_source}
    assert rates["Referral"] == 100 and rates["Cold call"] == 0

    # several measures, a number condition, an exclusion
    out = _ask(client, "count and total value of quotes over 20k by month excluding Cold call")
    ms = out["spec"]["measures"]
    assert {"agg": "count"} in ms and any(x.get("agg") == "sum" and x.get("field") in ("total_price", "net_value") for x in ms), ms
    assert {"field": "total_price", "op": "gt", "value": 20000.0} in out["spec"]["filters"]
    assert _flt(out, "lead.source") == [{"field": "lead.source", "op": "not_in", "value": ["Cold call"]}]
    assert out["result"]["totals"]["count"] == sum(1 for j in range(30) if j % 2 and 10000 + 1000 * j > 20000)

    # between two amounts, and a percentage
    out = _ask(client, "quotes with discount at least 10% and value between 15k and 30k")
    assert {"field": "requested_discount_pct", "op": "gte", "value": 10.0} in out["spec"]["filters"], out["spec"]["filters"]
    assert {"field": "total_price", "op": "between", "value": [15000.0, 30000.0]} in out["spec"]["filters"], out["spec"]["filters"]
    assert out["result"]["totals"]["count"] == sum(1 for j in range(30) if not j % 2 and 15000 <= 10000 + 1000 * j <= 30000)

    # the lead's location: a value from the data, "X-wise"
    out = _ask(client, "state wise conversion rate of leads")
    assert out["spec"]["dimensions"][0]["field"] == "geo.state" and out["spec"]["measures"][0]["field"] == "conversion_pct"
    out = _ask(client, "won deals in Karnataka by source")
    assert {"field": "geo.state", "op": "eq", "value": "Karnataka"} in out["spec"]["filters"]
    assert {r["lead.source"] for r in out["result"]["rows"]} == {"Referral"}
    out = _ask(client, "won deals by city excluding Bengaluru")
    assert {"field": "geo.city", "op": "not_in", "value": ["Bengaluru"]} in out["spec"]["filters"]
    assert out["result"]["rows"] == [] or all(r.get("geo.city") != "Bengaluru" for r in out["result"]["rows"])

    # a named month, a range of months, this vs last
    today = utcnow().date()  # the server's day
    out = _ask(client, f"how many orders were created in {today.strftime('%B')}")
    assert _flt(out, "created_at")[0]["op"] == "between" and _flt(out, "created_at")[0]["value"][0] == today.replace(day=1).isoformat()
    out = _ask(client, "tickets between January and March 2026 by severity")
    assert _flt(out, "created_at")[0]["value"] == ["2026-01-01", "2026-03-31"]
    out = _ask(client, "orders this month vs last month by status")
    assert out["spec"]["dimensions"][0] == {"field": "created_at", "grain": "month"}
    assert _flt(out, "created_at")[0]["op"] == "between"

    # the old questions still read the same
    assert _ask(client, "MRR by segment and month for B2B customers")["spec"]["entity"] == "order"
    out = _ask(client, "top 10 customers by outstanding amount")
    assert out["spec"]["top"]["n"] == 10
