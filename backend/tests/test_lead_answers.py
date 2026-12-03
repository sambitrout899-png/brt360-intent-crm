"""Lead insights in the command bar (analytics/lead_answers.py): any question the Lead insights page answers - measures by
up to two fields, values, exclusions, periods, quarters, two things side by side, a date in the past, lists of leads, what
stands out - answered from the same facts, while plain KPI and record questions still go where they went."""

import datetime as dt

from app.timeutils import utcnow
from tests.test_sales_analyst import _world


def _ask(client, text):
    r = client.post("/api/assistant/understand", json={"text": text})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["route"] == "answer" and out.get("insight"), (text, out)
    ins = out["insight"]
    assert "None" not in ins["answer"] and "nan" not in ins["answer"], (text, ins["answer"])
    return ins


def _keys(ins):
    return [r["k"] for r in ins["table"]["rows"]]


def test_lead_insight_questions_in_the_command_bar(client):
    _world(client)

    # two fields, a measure, an exclusion
    ins = _ask(client, "win rate by state and source excluding Maharashtra")
    assert ins["kind"] == "leads" and ins["title"] == "Win rate % by state and source"
    assert "Maharashtra" not in _keys(ins) and "Karnataka" in _keys(ins)
    assert "Best combination: Karnataka × Referral" in ins["answer"]
    assert ins["chart"] and ins["follow_ups"]

    # who / fastest / a period
    ins = _ask(client, "Which source has the fastest cycle time this year?")
    assert ins["kind"] == "leads" and _keys(ins)[0] == "Referral"

    # only the analyst knows effort and cost
    for q in ("cost per win by salesperson", "km travelled by source this quarter", "hours worked on leads by city", "cost of sale by product"):
        assert _ask(client, q)["kind"] == "leads", q

    # a value said outright; two values side by side
    ins = _ask(client, "win rate in Karnataka")
    assert ins["kind"] == "leads" and any("karnataka" in f.lower() for f in ins["facts"])
    ins = _ask(client, "conversion in Bengaluru vs Mysuru")
    assert ins["kind"] == "leads" and set(_keys(ins)) == {"Bengaluru", "Mysuru"}

    # counted with filters
    ins = _ask(client, "how many won leads in Karnataka?")
    assert ins["kind"] == "leads" and int(ins["value"]["display"].replace(",", "")) >= 23

    # a list of the leads themselves - each one opens
    ins = _ask(client, "rejected leads in Chennai")
    assert ins["kind"] == "leads" and ins["table"]["record_type"] == "lead" and len(ins["records"]) >= 3
    ins = _ask(client, "show stale leads in Tamil Nadu")
    assert ins["kind"] == "leads"

    # this month against last; a quarter; a date in the past
    ins = _ask(client, "leads by source this month vs last month")
    assert ins["kind"] == "leads" and ins["title"].startswith("Leads by month created")
    q = (utcnow().month - 1) // 3 + 1
    assert _ask(client, f"win rate by city in Q{q}")["kind"] == "leads"
    past = (utcnow().date() - dt.timedelta(days=20)).isoformat()
    ins = _ask(client, f"win rate by state as of {past}")
    assert ins["kind"] == "leads" and any(f"as they stood on {past}" in f for f in ins["facts"])

    # what stands out, with what to do
    ins = _ask(client, "What stands out in our leads?")
    assert ins["kind"] == "leads" and ins["table"]["rows"] and ins["advice"]

    # advice on a breakdown
    ins = _ask(client, "why is our win rate by source so different, what should we do?")
    assert ins["kind"] == "leads"


MEASURES = ["win rate", "conversion", "cost per win", "cost per lead", "cost of sale", "average cycle time", "open pipeline",
            "won monthly value", "total cost", "hours worked", "km travelled", "lost leads", "won leads"]
BREAKDOWNS = ["", " by state", " by city and source", " per salesperson", " by product and segment", " by district", " month on month",
              " by quarter"]
FILTERS = ["", " in Karnataka", " excluding Maharashtra", " for B2B", " in Bengaluru vs Mysuru", " from Referral"]
PERIODS = ["", " this year", " last 90 days", " this month vs last month"]
FRAMES = ["{q}", "show me {q}", "what is the {q}?", "{q} please"]


def test_every_combination_of_measure_breakdown_filter_and_period_is_answered(client):
    """13 measures x 8 breakdowns x 6 filters x 4 periods, said four ways - every one answered from the leads, with a figure."""
    import itertools
    import random

    from app.analytics import answers
    from app.models.auth import User

    _world(client)
    combos = [m + b + f + p for m, b, f, p in itertools.product(MEASURES, BREAKDOWNS, FILTERS, PERIODS)]
    rnd = random.Random(7)
    questions = [rnd.choice(FRAMES).format(q=q) for q in combos]
    failed = []
    with client.TestSessionLocal() as db:
        user = db.query(User).filter(User.tenant_id == 1).order_by(User.id).first()
        for text, combo in zip(questions, combos):
            out = answers.answer(db, 1, user, text)
            ins = (out or {}).get("insight") or {}
            # a KPI or a record count asked plainly ("win rate", "open pipeline", "won leads") keeps its own answer
            kinds = {"leads"} if combo not in MEASURES else {"leads", "kpi", "data"}
            if ins.get("kind") not in kinds or not ins.get("answer") or "None" in ins["answer"] or not ins.get("value"):
                failed.append(f"{text!r}: {ins.get('kind')} {str(ins.get('answer'))[:120]}")
    assert not failed, f"{len(failed)} of {len(questions)} failed:\n" + "\n".join(failed[:40])


def test_plain_kpis_and_lists_still_go_where_they_went(client):
    _world(client)
    assert _ask(client, "What is our win rate?")["kind"] == "kpi"
    assert _ask(client, "Lead conversion rate")["kind"] == "kpi"
    assert _ask(client, "how many leads were created today?")["kind"] == "data"
    assert _ask(client, "which owners have the most leads")["kind"] == "data"
