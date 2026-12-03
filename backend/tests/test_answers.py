"""Ask anything answers questions: the permutations a telecom operator's users ask - every record type x phrasing x
period, every KPI said several ways, predictions, records by number and by name, rankings, telecom terms, my work -
answered from the tenant's data with what the user may see; instructions, how-to questions and automations are
left to the action catalog and the builders. Without an AI model (the rules read everything here)."""

import datetime as dt
import itertools
import re

import pytest

from app.analytics import answers
from app.models.assurance import TroubleTicket
from app.models.auth import User, UserRole
from app.models.crm import Party, PartyProfile
from app.models.orders import Order
from tests.test_analytics import _seed

NOW = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


@pytest.fixture()
def world(client):
    _seed(client)
    with client.TestSessionLocal() as db:
        tid = db.query(Party).first().tenant_id
        # prospects: three today, two last week; and one paying account
        for i in range(3):
            p = Party(tenant_id=tid, name=f"Today Prospect {i}", created_at=NOW - dt.timedelta(minutes=5 + i))
            db.add(p)
            db.flush()
            db.add(PartyProfile(party_id=p.id, segment="B2C", account_status="prospect"))
        for i in range(2):
            p = Party(tenant_id=tid, name=f"Older Prospect {i}", created_at=NOW - dt.timedelta(days=9 + i))
            db.add(p)
            db.flush()
            db.add(PartyProfile(party_id=p.id, segment="B2B", account_status="prospect"))
        acme = Party(tenant_id=tid, name="Acme Fibre Holdings", created_at=NOW - dt.timedelta(days=400))
        db.add(acme)
        db.flush()
        db.add(PartyProfile(party_id=acme.id, segment="B2B", account_status="account"))
        db.add(TroubleTicket(tenant_id=tid, party_id=acme.id, category="Connectivity", severity="critical", status="open", created_at=NOW - dt.timedelta(hours=2)))
        db.commit()
        user = db.query(User).filter(User.tenant_id == tid, User.role == UserRole.admin).first()
        ticket = db.query(TroubleTicket).filter(TroubleTicket.party_id == acme.id).one()
        order = db.query(Order).filter(Order.tenant_id == tid).first()
        return {"tid": tid, "user_id": user.id, "acme": acme.id, "ticket": ticket.id, "order": order.id}


def _ask(client, w, text):
    with client.TestSessionLocal() as db:
        user = db.get(User, w["user_id"])
        return answers.answer(db, w["tid"], user, text)


def _ok(out, text, kinds=None):
    assert out is not None, f"not answered: {text!r}"
    ins = out["insight"]
    assert out["route"] == "answer" and ins["answer"] and len(ins["answer"]) > 8, (text, ins)
    assert not re.search(r"\bNone\b|\bnan\b|\{|\}", ins["answer"]), (text, ins["answer"])
    if kinds:
        assert ins["kind"] in kinds, (text, ins["kind"], ins["answer"])
    return ins


# ---------------------------------------------------------------- the permutations

ENTITIES = ["prospects", "customers", "leads", "opportunities", "deals", "quotes", "orders", "tickets", "complaints", "invoices", "payments",
            "work orders", "open tickets", "critical tickets", "won deals", "overdue invoices", "live orders", "B2B customers", "B2C orders"]
PERIODS = ["today", "yesterday", "this week", "last week", "this month", "last month", "this quarter", "last quarter", "this year",
           "last year", "in the last 30 days", "in the last 7 days", ""]
TEMPLATES = ["How many {e} were created {p}?", "how many {e} {p}", "number of {e} {p}", "count of {e} {p}", "show me {e} {p}",
             "list {e} {p}", "which {e} were created {p}?", "{e} by month {p}", "{e} by status {p}", "total {e} {p}"]


def _all(client, w, questions, kinds):
    """Every question asked; the failures listed together."""
    failed = []
    for text in questions:
        try:
            _ok(_ask(client, w, text), text, kinds)
        except AssertionError as exc:
            failed.append(f"{text!r}: {str(exc).splitlines()[0][:200]}")
    assert not failed, f"{len(failed)} of {len(questions)} failed:\n" + "\n".join(failed[:60])


def test_every_record_type_phrasing_and_period_is_answered_from_the_data(client, world):
    questions = [" ".join(t.format(e=e, p=p).split()) for e, p, t in itertools.product(ENTITIES, PERIODS, TEMPLATES)]
    assert len(questions) == 2470
    _all(client, world, questions, {"data", "kpi"})


def test_the_numbers_are_right(client, world):
    today = _ok(_ask(client, world, "How many prospects are created today?"), "today", {"data"})
    assert today["value"]["display"] == "3" and today["answer"].startswith("3 prospects were created today")
    assert _ask(client, world, "how many prospects were created this month")["insight"]["value"]["display"] in ("3", "5")  # month may hold last week's
    assert _ask(client, world, "how many prospects do we have")["insight"]["value"]["display"] == "5"
    listed = _ask(client, world, "which prospects were created today?")["insight"]
    assert {r["name"] for r in listed["table"]["rows"]} == {"Today Prospect 0", "Today Prospect 1", "Today Prospect 2"}
    with client.TestSessionLocal() as db:
        open_tickets = db.query(TroubleTicket).filter(TroubleTicket.tenant_id == world["tid"], TroubleTicket.status.notin_(["resolved", "closed", "cancelled"])).count()
    assert _ask(client, world, "how many open tickets are there?")["insight"]["value"]["display"] == str(open_tickets)
    # spelling slips are read through
    assert _ask(client, world, "how many prospcts creted todya")["insight"]["value"]["display"] == "3"


def test_records_created_by_me_are_listed_and_each_opens(client, world):
    """"Open all leads created by me today": "open" is the verb (not the status), "by me" a filter (not a
    breakdown) - every matching lead listed, each with its number and customer, the table rows openable."""
    from app.models.crm import Lead, LeadStatus

    with client.TestSessionLocal() as db:
        other = db.query(User).filter(User.tenant_id == world["tid"], User.id != world["user_id"]).first()
        mine = []
        for i, status in enumerate([LeadStatus.pending_qualification, LeadStatus.qualified, LeadStatus.rejected]):
            lead = Lead(tenant_id=world["tid"], party_id=world["acme"], source="direct", region="South", owner_name="Someone", propensity_score=0.5,
                        status=status, created_at=NOW - dt.timedelta(minutes=3 + i), sys_created_by=world["user_id"])
            db.add(lead)
            db.flush()
            mine.append(lead.id)
        db.add(Lead(tenant_id=world["tid"], party_id=world["acme"], source="direct", region="South", owner_name="Someone", propensity_score=0.5,
                    status=LeadStatus.pending_qualification, created_at=NOW - dt.timedelta(minutes=2),
                    sys_created_by=other.id if other else None))
        db.add(Lead(tenant_id=world["tid"], party_id=world["acme"], source="direct", region="South", owner_name="Someone", propensity_score=0.5,
                    status=LeadStatus.qualified, created_at=NOW - dt.timedelta(days=3), sys_created_by=world["user_id"]))
        db.commit()
    for text in ("Open all leads created by me today", "show me the leads I created today", "list leads that I have created today",
                 "open all leads created by me today?"):
        ins = _ok(_ask(client, world, text), text, {"data"})
        assert sorted(r["id"] for r in ins["records"]) == sorted(mine), (text, ins["answer"], ins["records"])
        assert all(r["type"] == "lead" and r["title"].startswith(f"Lead #{r['id']}") and "Acme Fibre Holdings" in r["title"] for r in ins["records"])
        assert ins["table"]["record_type"] == "lead" and sorted(ins["table"]["ids"]) == sorted(mine)
        assert "you created" in ins["answer"]
    counted = _ok(_ask(client, world, "how many leads did I create today?"), "count", {"data"})
    assert counted["value"]["display"] == "3"
    # "open leads" alone still means leads awaiting qualification
    pending = _ok(_ask(client, world, "open leads created by me today"), "open leads", {"data"})
    assert pending["value"]["display"] == "1"


def test_a_value_from_the_data_filters_the_list(client, world):
    """"show all leads created in the north region": North is a region the data holds - only those leads, said so."""
    from app.analytics import nl
    from app.models.crm import Lead, LeadStatus

    nl._VALUE_CACHE.clear()
    with client.TestSessionLocal() as db:
        north = []
        for i, (region, source, owner) in enumerate([("North", "referral", "Asha Mehta"), ("North", "campaign", "Ravi Kumar"),
                                                     ("North East", "referral", "Asha Mehta"), ("South", "referral", "Asha Mehta")]):
            lead = Lead(tenant_id=world["tid"], party_id=world["acme"], source=source, region=region, owner_name=owner, propensity_score=0.5,
                        status=LeadStatus.qualified, created_at=NOW - dt.timedelta(minutes=1 + i))
            db.add(lead)
            db.flush()
            north.append(lead.id)
        db.commit()
    ins = _ok(_ask(client, world, "show all leads created in the north region"), "north", {"data"})
    assert {r["id"] for r in ins["records"]} >= set(north[:2]) and not {north[2], north[3]} & {r["id"] for r in ins["records"]}
    assert all(r["region"] == "North" for r in ins["table"]["rows"]) and "north" in ins["answer"].lower()
    ins = _ok(_ask(client, world, "list leads in North East from referral"), "ne", {"data"})
    assert [r["id"] for r in ins["records"]] == [north[2]]
    ins = _ok(_ask(client, world, "how many leads does Asha Mehta own in the north region today?"), "owner", {"data"})
    assert ins["value"]["display"] == "1", (ins["answer"], ins["facts"])


def test_people_questions_are_about_users_not_customers(client, world):
    """"who there a sales person by the name Sahil": the users (position, leads owned) - not the customer Sahil Sharma."""
    from app.models.crm import Lead, LeadStatus
    from app.analytics import nl
    from app.models.lifecycle import Position, PositionMember

    nl._VALUE_CACHE.clear()
    with client.TestSessionLocal() as db:
        db.add(Party(tenant_id=world["tid"], name="Sahil Sharma"))
        sahil = User(tenant_id=world["tid"], email="sahil.k@example.test", password_hash="x", name="Sahil Kumar", role=UserRole.agent)
        clerk = User(tenant_id=world["tid"], email="priya.n@example.test", password_hash="x", name="Priya Nair", role=UserRole.agent)
        db.add_all([sahil, clerk])
        db.flush()
        sales = Position(tenant_id=world["tid"], name="Sales Executive - North")
        billing = Position(tenant_id=world["tid"], name="Billing Clerk")
        db.add_all([sales, billing])
        db.flush()
        db.add_all([PositionMember(position_id=sales.id, user_id=sahil.id, is_primary=True), PositionMember(position_id=billing.id, user_id=clerk.id, is_primary=True)])
        for status in (LeadStatus.pending_qualification, LeadStatus.qualified):
            db.add(Lead(tenant_id=world["tid"], party_id=world["acme"], source="direct", region="North", owner_name="Sahil Kumar",
                        propensity_score=0.5, status=status, created_at=NOW))
        db.commit()
    for text in ("who there a sales person by the name Sahil", "is there a salesperson named Sahil?", "Is there a sales rep called sahil"):
        ins = _ok(_ask(client, world, text), text, {"people"})
        assert ins["answer"].startswith("Yes") and "Sahil Kumar" in ins["answer"] and "Sahil Sharma" not in ins["answer"], (text, ins["answer"])
        assert "Sales Executive - North" in ins["answer"] and "2 leads (1 to qualify)" in ins["answer"]
    no = _ok(_ask(client, world, "is there a sales person named Priya"), "priya", {"people"})
    assert no["answer"].startswith("No sales person is named") and "Priya Nair" in no["answer"]
    none = _ok(_ask(client, world, "is there a user by the name Zubin"), "zubin", {"people"})
    assert none["answer"].startswith("No, there is no user named")
    listed = _ok(_ask(client, world, "list all sales people"), "list", {"people"})
    assert "Sahil Kumar" in {r["title"] for r in listed["records"]} and "Priya Nair" not in {r["title"] for r in listed["records"]}
    leads = _ok(_ask(client, world, "Show all leads where the owner is Sahil Kumar"), "owned", {"data"})
    assert leads["value"]["display"] == "2"
    # questions about records stay with the data
    assert _ok(_ask(client, world, "how many leads were created today?"), "leads", {"data"})


KPIS = ["MRR", "monthly recurring revenue", "ARR", "ARPU", "average revenue per user", "churn rate", "customer churn", "win rate",
        "pipeline", "average deal size", "sales cycle", "order backlog", "time to activate", "order fallout", "MTTR", "mean time to repair",
        "SLA breaches", "CSAT", "customer satisfaction", "NPS", "DSO", "collection rate", "overdue receivables", "data usage",
        "voice minutes", "net adds", "lead conversion", "open fraud alerts"]
KPI_TEMPLATES = ["What is our {k}?", "what's the {k}", "{k}?", "how is our {k}", "current {k}", "show me our {k}", "tell me our {k} please"]


def test_every_kpi_said_any_way_comes_from_the_scorecard(client, world):
    questions = [t.format(k=k) for k, t in itertools.product(KPIS, KPI_TEMPLATES)]
    _all(client, world, questions, {"kpi", "knowledge"})
    no_value = [t for t in questions if not (_ask(client, world, t)["insight"].get("value") or {}).get("display")]
    assert not no_value, no_value


PREDICTIONS = [
    ("Which customers are at risk of churning?", "Customers at risk"), ("who is likely to churn", "Customers at risk"),
    ("show me the churn risk list", "Customers at risk"), ("which B2B customers might leave us", "Customers at risk"),
    ("top 5 customers at risk", "Customers at risk"), ("Which deals are likely to win?", "Deals most likely"),
    ("what is our weighted pipeline", "Deals most likely"), ("which opportunities should I focus on", "Deals most likely"),
    ("what should we upsell", "Next best"), ("next best offer for my customers", "Next best"), ("cross-sell opportunities", "Next best"),
    ("any unusual usage this week?", "Unusual usage"), ("bill shock alerts", "Unusual usage"), ("customer segmentation", "Customer segments"),
    ("Forecast revenue for next quarter", "Forecast"), ("predict tickets next month", "Forecast"), ("what will churn look like next quarter", "Forecast"),
]


def test_predictions(client, world):
    for text, title in PREDICTIONS:
        ins = _ok(_ask(client, world, text), text, {"prediction"})
        assert ins["title"].startswith(title), (text, ins["title"])
    risk = _ask(client, world, "Which customers are at risk of churning?")["insight"]
    assert risk["table"] and risk["records"] and risk["value"]["display"].startswith("₹")


def test_records_by_number_and_by_name(client, world):
    for text in (f"Tell me about order {world['order']}", f"status of order #{world['order']}", f"order no. {world['order']}",
                 f"what's happening with ticket {world['ticket']}?", f"ticket #{world['ticket']}"):
        ins = _ok(_ask(client, world, text), text, {"record"})
        assert ins["records"] and ins["records"][0]["id"] in (world["order"], world["ticket"])
    assert "can't find" in _ask(client, world, "order 99999999")["insight"]["answer"]
    acme = _ok(_ask(client, world, "Tell me about Acme Fibre Holdings"), "acme", {"record"})
    assert "Acme Fibre Holdings is a B2B account" in acme["answer"] and "1 open ticket" in acme["answer"]
    tickets = _ok(_ask(client, world, "open tickets of Acme Fibre Holdings"), "acme tickets", {"record", "data"})
    assert tickets["table"] and tickets["table"]["rows"]
    _ok(_ask(client, world, f"tell me about customer {world['acme']}"), "customer by id", {"record"})


RANKINGS = ["Top 10 customers by monthly revenue", "top 5 customers by revenue", "which customers have the most tickets",
            "which customers owe the most", "top 5 customers by outstanding amount", "bottom 5 customers by revenue",
            "top 3 products by sales", "which products sell the most", "top sources by leads", "which owners have the most leads",
            "top 10 customers by data usage", "best 5 customers by won deals", "top categories by tickets", "top 5 B2B customers by revenue"]


def test_rankings(client, world):
    for text in RANKINGS:
        ins = _ok(_ask(client, world, text), text, {"data"})
        assert ins["table"] and ins["table"]["rows"], text
        assert ins["table"]["columns"][0]["key"] == "rank", text
    top = _ask(client, world, "Top 10 customers by monthly revenue")["insight"]["table"]["rows"]
    values = [r[next(k for k in r if k.startswith("sum("))] for r in top]
    assert values == sorted(values, reverse=True)


TERMS = ["ARPU", "MRR", "churn", "NPS", "CSAT", "MTTR", "SLA", "DSO", "FTTH", "GPON", "MPLS", "SD-WAN", "SIP trunk", "VoLTE", "5G", "eSIM",
         "MVNO", "number porting", "KYC", "BSS", "eTOM", "CPE", "jitter", "CDR", "dunning", "postpaid", "roaming", "MSISDN", "APN",
         "leased line", "dark fibre", "CLV", "CAC", "TCV", "order fallout", "lead to cash"]


def test_telecom_knowledge(client, world):
    questions = [t.format(t=term) for term, t in itertools.product(TERMS, ["What is {t}?", "explain {t}", "define {t}", "what does {t} mean",
                                                                             "meaning of {t}"])]
    _all(client, world, questions, {"knowledge"})
    arpu = _ask(client, world, "explain ARPU")["insight"]
    assert "Yours is ₹" in arpu["answer"]  # the definition, and the value here


def test_my_work_and_greetings(client, world):
    for text in ("What is waiting for my approval?", "my pending approvals", "what's on my plate today", "what should I work on today?",
                 "show my tasks"):
        _ok(_ask(client, world, text), text, {"mywork"})
    for text in ("hi", "Hello!", "thanks"):
        _ok(_ask(client, world, text), text, {"hello"})


NOT_QUESTIONS = [
    # instructions - one action, or a chain
    "Add a prospect called Acme", "Create a quote for opportunity 12", "Raise a ticket for customer 5", "cancel order 59", "approve quote 3",
    "Add prospect Globex, then generate a lead for Fiber 500", "Generate a lead for Fiber 500", "Assign account 12 to Priya",
    # how-to - the action catalog answers with the actions that do it
    "How do I add a B2C customer?", "how can I raise a ticket", "How to create a quote?", "what are the steps to cancel an order",
    "Can I change an installed asset?",
    # configuration - the process builder
    "When an order is created, email the customer", "Quotes with discount above 15% need approval from the CFO",
    "Orders must be approved by CPMO", "Whenever a ticket is critical, notify the NOC manager",
    "Build a B2C process - customer -> identity verification -> raise order -> installation -> service activation",
    "On the quote page add a mandatory field Discount reason",
    "Orders need CPMO approval before they become activating. When an order becomes active, notify the account manager",
    "I want to add a new B2C process - customer->identify verification->raise order ->installation->service activation",
    "We need to send a welcome SMS to every new customer", "I'd like to see a new field on the lead page",
]


def test_instructions_how_tos_and_automations_are_left_to_the_builders(client, world):
    for text in NOT_QUESTIONS:
        assert _ask(client, world, text) is None, text


def test_ask_anything_answers_with_the_insight_and_the_actions_on_it(client, world):
    out = client.post("/api/assistant/understand", json={"text": "How many prospects are created today?"}).json()
    assert out["route"] == "answer" and out["label"] == "A question"
    assert out["insight"]["kind"] == "data" and out["insight"]["value"]["display"] == "3"
    assert out["why"].startswith("3 prospects were created today")
    assert any("prospect" in a["label"].lower() for a in out["answers"])  # "Add a prospect", beside the count
    assert out["insight"]["follow_ups"]
    # the how-to still gets the action catalog's answer, an instruction still opens the action
    how = client.post("/api/assistant/understand", json={"text": "How can I add a B2C customer?"}).json()
    assert how["route"] == "answer" and not how.get("insight") and how["answers"]
    act = client.post("/api/assistant/understand", json={"text": "Add prospect Globex Ltd"}).json()
    assert act["route"] in ("action", "chain") and not act.get("insight")
    journal = client.get("/api/assistant/journal").json()
    assert journal[0]["request"] in ("Add prospect Globex Ltd", "How can I add a B2C customer?")


def test_what_the_readers_cant_place_goes_to_the_ai_model_and_its_query_is_run_here(client, world, monkeypatch):
    """With an AI model: an open question it turns into a query of the data (checked, run with the user's access, then phrased),
    or answers from expertise; a query that doesn't hold is dropped, never run."""
    from app.crm_core import llm

    question = "Is our consumer base growing faster than business?"
    assert _ask(client, world, question) is None  # no model: honestly not answered here (the assistant falls back)
    calls = []

    def fake(target, system, user, **kw):
        calls.append(system[:30])
        if "1-3 plain" in system:  # the phrasing step sees the computed result
            assert "B2C" in user or "B2B" in user
            return {"answer": "Consumer customers grew faster than business ones this year.", "follow_ups": ["Customers by segment by month"]}
        return {"kind": "query", "query": {"entity": "party", "dimensions": [{"field": "profile.segment"}], "measures": [{"agg": "count"}],
                                           "filters": [{"field": "created_at", "op": "this_year"}]}}

    monkeypatch.setattr(llm, "resolve", lambda *a, **k: llm.local_target("test"))
    monkeypatch.setattr(llm, "chat_json", fake)
    ins = _ok(_ask(client, world, question), question, {"data"})
    assert ins["answer"].startswith("Consumer customers grew") and ins["table"]["rows"] and ins["source"] != "Built-in analyst"
    assert len(calls) == 2
    # expertise, no data needed
    monkeypatch.setattr(llm, "chat_json", lambda *a, **k: {"kind": "answer", "answer": "Bundle fibre with mobile and offer a loyalty discount at renewal."})
    advice = _ok(_ask(client, world, "How do telecoms usually reduce churn in the consumer segment?"), "advice", {"ai"})
    assert "Bundle" in advice["answer"]
    # a query of fields that don't exist is not run
    monkeypatch.setattr(llm, "chat_json", lambda *a, **k: {"kind": "query", "query": {"entity": "party", "dimensions": [{"field": "no_such"}]}})
    assert _ask(client, world, question) is None


ADVICE_QUESTIONS = [
    "Tell me how many Monthly revenue is looking and advise me from a business some guidance",
    "What is our MRR and how can we improve it?",
    "How can we grow our monthly revenue?",
    "our churn rate - any recommendations?",
    "ARPU, and what should we do about it",
    "give me guidance on our collection rate",
]


def test_a_kpi_with_a_request_for_advice_gets_the_figure_and_guidance(client, world):
    """"How is monthly revenue looking, advise me" - the KPI from the scorecard (not a count of orders), its trend, and what to do."""
    for text in ADVICE_QUESTIONS:
        ins = _ok(_ask(client, world, text), text, {"kpi"})
        assert ins["value"]["display"] and ins.get("advice"), (text, ins)
        assert all(isinstance(a, str) and len(a) > 20 for a in ins["advice"]), ins["advice"]
    mrr = _ask(client, world, ADVICE_QUESTIONS[0])["insight"]
    assert mrr["title"] == "MRR" and mrr["answer"].startswith("Your MRR is") and "orders" not in mrr["answer"].split(".")[0]
    # "a business" is the business in general - plain MRR questions still come from the scorecard too
    assert _ask(client, world, "how is monthly revenue looking for the business")["insight"]["kind"] == "kpi"
    # with an AI model, its advice (grounded in the scorecard it was shown) replaces the built-in
    from app.crm_core import llm

    seen = []

    def fake(target, system, user, **kw):
        seen.append(user)
        return {"advice": ["Upsell static IPs to the 40 live B2B services.", "Call the 3 high-risk accounts this week."]}

    import pytest as _pt

    with _pt.MonkeyPatch.context() as mp:
        mp.setattr(llm, "resolve", lambda *a, **k: llm.local_target("test"))
        mp.setattr(llm, "chat_json", fake)
        ai = _ask(client, world, ADVICE_QUESTIONS[0])["insight"]
    assert ai["advice"][0].startswith("Upsell static IPs") and ai["source"] != "Built-in analyst" and "MRR" in seen[0]


def test_answers_respect_what_the_user_may_see(client, world):
    """A user who sees only their own records counts only those."""
    from app.crm_core import access_service

    with client.TestSessionLocal() as db:
        user = db.get(User, world["user_id"])
        real = access_service.resolve(db, user)
        narrow = access_service.Access(user=user, tenant_id=world["tid"], pages=real.pages, roles=real.roles, positions=real.positions,
                                       active_position=None, max_scope="own", scope="own", visibility=access_service.Visibility(user_ids={-1}))
        ctx = answers._Ctx(db, world["tid"], user, "how many orders", "how many orders", narrow)
        ins = answers._data(ctx)
        assert ins["value"]["display"] == "0"
