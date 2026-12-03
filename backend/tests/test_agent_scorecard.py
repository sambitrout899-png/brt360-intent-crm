"""The agent scorecard - real telecom requests and the chain a sales user would expect, against customers at
different points of the sales chain. Each run prints the score; the test holds the line so no change makes the agent
worse. Add a case for every request the agent gets wrong in real use.

The customers:
  Acme Fibre       a lead waiting for qualification
  Beta Networks    a qualified lead and an opportunity that is configured (Fiber 500) - not yet checked by Presales
  Gamma Telecom    an opportunity Presales found feasible
  Delta Logistics  a customer with nothing in the sales chain yet
  Omega Retail     an opportunity with a draft quote
"""

import pytest

from app.models.auth import User
from app.models.crm import Lead, LeadStatus, Opportunity, OpportunityStage, Party, Quote, QuoteStatus
from app.orchestration import action_map, agent

# (request, the intents in order, records the plan should have taken from the customer's)
CASES = [
    ("Create a quote for Gamma Telecom for Fiber 500", ["INT-05"], {"opportunity_id": "Gamma"}),
    ("Create a quote for Beta Networks", ["INT-38", "INT-18", "INT-05"], {"opportunity_id": "Beta"}),
    ("Create a quote for Acme Fibre for Fiber 800", ["INT-17", "INT-05"], {}),
    ("Create a quote for Delta Logistics for Fiber 100", ["INT-46", "INT-17", "INT-05"], {}),
    ("Approve the lead for Acme Fibre", ["INT-17"], {"lead_id": "Acme"}),
    ("Generate a lead for Delta Logistics interested in Fiber 800", ["INT-46"], {"party_id": "Delta"}),
    ("Send Beta Networks to Presales", ["INT-38"], {"opportunity_id": "Beta"}),
    ("Check feasibility for Beta Networks", ["INT-38", "INT-18"], {"opportunity_id": "Beta"}),
    ("Approve the quote for Omega Retail", ["INT-06"], {"quote_id": "Omega"}),
    ("Create the order for Omega Retail", ["INT-06", "INT-24"], {"quote_id": "Omega"}),
    ("Configure Fiber 500 for Gamma Telecom", ["INT-37"], {"opportunity_id": "Gamma"}),
    # no customer named: nothing is added - the plan is what was asked
    ("Create a quote", ["INT-05"], {}),
    # an explicit chain stays as written
    ("Add prospect Zeta Corp, ops@zeta.example, then generate a lead for them interested in Fiber 800, then approve the lead",
     ["INT-15", "INT-46", "INT-17"], {}),
]

# after the sale - orders, services, mobile lines, tickets, bills (the service-side customers of the `service` fixture)
SERVICE_CASES = [
    ("Approve the order for Sigma Telecom", ["INT-25"], {"order_id": "Sigma"}),
    ("Track the order for Sigma Telecom", ["INT-71"], {"order_id": "Sigma"}),
    ("Change the live service for Kappa Ltd", ["INT-08"], {"order_id": "Kappa"}),
    ("Resume the service for Lambda Co", ["INT-70"], {"order_id": "Lambda"}),
    ("Recharge the prepaid line for Mu Mobile with 200", ["INT-129"], {"msisdn": "Mu"}),
    ("Swap the SIM for Mu Mobile", ["INT-137"], {"msisdn": "Mu"}),
    ("Check the balance for Mu Mobile", ["INT-131"], {"msisdn": "Mu"}),
    ("Diagnose the ticket for Nu Corp", ["INT-11"], {"ticket_id": "Nu"}),
    ("Explain the bill for Xi Ltd", ["INT-90"], {"invoice": "Xi"}),
    # Rho Mobile's line is suspended: turning roaming on needs it active - resumed first; turning it off doesn't
    ("Turn roaming on for Rho Mobile", ["INT-143", "INT-140"], {"msisdn": "Rho"}),
    ("Turn roaming off for Rho Mobile", ["INT-140"], {"msisdn": "Rho"}),
]


@pytest.fixture()
def world(client):
    with client.TestSessionLocal() as db:
        def party(name):
            p = Party(tenant_id=1, name=name, party_type="organization")
            db.add(p)
            db.flush()
            return p

        def lead(p, status):
            x = Lead(tenant_id=1, party_id=p.id, source="web", owner_name="Test", propensity_score=0.5, status=status)
            db.add(x)
            db.flush()
            return x

        def opp(x, stage, offering="Fiber 500"):
            o = Opportunity(tenant_id=1, lead_id=x.id, name=f"Deal {x.id}", stage=stage, offering_name=offering)
            db.add(o)
            db.flush()
            return o

        acme = party("Acme Fibre")
        acme_lead = lead(acme, LeadStatus.pending_qualification)
        beta = party("Beta Networks")
        beta_opp = opp(lead(beta, LeadStatus.qualified), OpportunityStage.configured)
        gamma = party("Gamma Telecom")
        gamma_opp = opp(lead(gamma, LeadStatus.qualified), "feasible")
        delta = party("Delta Logistics")
        omega = party("Omega Retail")
        omega_opp = opp(lead(omega, LeadStatus.qualified), OpportunityStage.quoted)
        quote = Quote(tenant_id=1, opportunity_id=omega_opp.id, status=QuoteStatus.draft, total_price=500)
        db.add(quote)
        db.commit()
        return {"Acme": {"lead_id": acme_lead.id, "party_id": acme.id}, "Beta": {"opportunity_id": beta_opp.id},
                "Gamma": {"opportunity_id": gamma_opp.id}, "Delta": {"party_id": delta.id}, "Omega": {"quote_id": quote.id}}


@pytest.fixture()
def service(client):
    """Sigma Telecom: an order just created. Kappa Ltd: a live order. Lambda Co: a suspended order. Mu Mobile: one
    prepaid line. Pi Group: two lines. Nu Corp: an open ticket. Xi Ltd: an unpaid bill."""
    import datetime as dt

    from app.models.assurance import TroubleTicket
    from app.models.comms import CmInvoice
    from app.models.mobile import MbLine
    from app.models.orders import OrderStatus
    from test_standard_fulfillment_plans import _order

    with client.TestSessionLocal() as db:
        out = {}
        for name, status in (("Sigma Telecom", None), ("Kappa Ltd", OrderStatus.active), ("Lambda Co", OrderStatus.suspended)):
            order = _order(db, "Fiber500", "B2B", name=name)
            if status is not None:
                order.status = status
            out[name.split()[0]] = {"order_id": order.id}

        def party(name):
            p = Party(tenant_id=1, name=name, party_type="organization")
            db.add(p)
            db.flush()
            return p

        mu = party("Mu Mobile")
        db.add(MbLine(tenant_id=1, party_id=mu.id, msisdn="9811100001", payment_type="prepaid", status="active"))
        pi = party("Pi Group")
        db.add_all([MbLine(tenant_id=1, party_id=pi.id, msisdn=f"98111000{n}", status="active") for n in (11, 12)])
        nu = party("Nu Corp")
        ticket = TroubleTicket(tenant_id=1, party_id=nu.id, category="connectivity", severity="high", status="open", description="Link down")
        db.add(ticket)
        xi = party("Xi Ltd")
        today = dt.date.today()
        db.add(CmInvoice(tenant_id=1, party_id=xi.id, invoice_number="INV-XI-1", period_start=today, period_end=today, issue_date=today,
                         due_date=today, total=120, status="open"))
        db.commit()
        rho = party("Rho Mobile")
        db.add(MbLine(tenant_id=1, party_id=rho.id, msisdn="9811100021", payment_type="prepaid", status="suspended"))
        db.commit()
        out.update({"Mu": {"msisdn": "9811100001"}, "Nu": {"ticket_id": ticket.id}, "Xi": {"invoice": "INV-XI-1"}, "Rho": {"msisdn": "9811100021"}})
        return out


def _plan(client, text):
    with client.TestSessionLocal() as db:
        user = db.query(User).filter(User.email == "test-admin@default.local").one()
        return agent.plan(db, 1, user, text)


def test_the_action_map_covers_every_intent(client):
    with client.TestSessionLocal() as db:
        user = db.query(User).filter(User.email == "test-admin@default.local").one()
        cov = action_map.coverage(db, 1, user)
        catalog = agent._catalog(db, 1, user)
    assert cov["intents"] == len(catalog) and cov["intents"] > 150
    print(f"\naction map: {cov['intents']} intents, {cov['with_needs']} need records, {cov['making_records']} make records, "
          f"{cov['moving_stages']} move a record's stage")
    quote = next(a for a in cov["actions"] if a["code"] == "INT-05")
    assert quote["needs"] == ["opportunity_id"] and quote["makes"] == ["quote_id"] and quote["entity"] == "opportunity"
    assert "feasible" in quote["from_states"]


def test_the_scorecard(client, world, service):
    world = {**world, **service}
    results = []
    for text, expected, uses in CASES + SERVICE_CASES:
        plan = _plan(client, text)
        got = [s["intent_type"] for s in plan["steps"]]
        found_ok = all(any(s["entities"].get(key) == world[who][key] for s in plan["steps"]) for key, who in uses.items())
        ok = got == expected and found_ok
        results.append((ok, text, expected, got, found_ok))
    score = sum(r[0] for r in results)
    print(f"\nAGENT SCORECARD: {score}/{len(results)}")
    for ok, text, expected, got, found_ok in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {text}\n        expected {expected}  got {got}{'' if found_ok else '  (records not taken from the customer)'}")
    assert score == len(results), "the agent got worse - see the scorecard above"


def test_a_similar_request_reuses_the_chain_that_worked_and_plans_the_rest_for_its_customer(client, world):
    from app.orchestration import chain_memory

    said = "Create a quote for Gamma Telecom for Fiber 500"
    assert chain_memory.shape(said, "Gamma Telecom") == "create a quote for <customer> for fiber <n>"
    with client.TestSessionLocal() as db:
        user = db.query(User).filter(User.email == "test-admin@default.local").one()
        # it ran to the end for Gamma (the added steps of that run are not remembered)
        chain_memory.remember(db, 1, user.id, said, [{"intent_type": "INT-38", "entities": {}, "text": "x", "added": True},
                                                     {"intent_type": "INT-05", "entities": {"offering_name": "Fiber 500"}, "text": said}],
                              goal_shape=chain_memory.shape(said, "Gamma Telecom"))
        plan = agent.plan(db, 1, user, "Create a quote for Beta Networks for Fiber 500", prefer_ai=True)
    assert plan["planner"] == "memory", plan["planner"]
    # Beta's opportunity is only configured - Presales comes first for Beta, worked out afresh
    assert [s["intent_type"] for s in plan["steps"]] == ["INT-38", "INT-18", "INT-05"]
    assert plan["steps"][2]["entities"]["opportunity_id"] == world["Beta"]["opportunity_id"]


def test_the_real_use_scorecard_reads_the_journal_and_replays_what_finished(client, world):
    from app.orchestration import assistant

    with client.TestSessionLocal() as db:
        user = db.query(User).filter(User.email == "test-admin@default.local").one()
        done = assistant._record(db, 1, user, "Create a quote for Gamma Telecom for Fiber 500",
                                 {"route": "chain", "plan": {"steps": [{"intent_type": "INT-05"}]}})
        assistant.record_outcome(db, 1, user, done, "done", "Quote made")
        changed = assistant._record(db, 1, user, "Create a quote for Beta Networks", {"route": "action", "action": {"intent_type": "INT-05"}})
        assistant.record_outcome(db, 1, user, changed, "paused", "Needs Presales")
        assistant._record(db, 1, user, "blorp the frobnicator", {"route": "unknown"})
    out = client.get("/api/assistant/scorecard", params={"replay": "true"})
    assert out.status_code == 200, out.text
    card = out.json()
    assert card["total"] == 3 and card["finished"] == 1 and card["stopped"] == 1 and card["understood_pct"] == 66.7
    assert [r["request"] for r in card["not_understood"]] == ["blorp the frobnicator"]
    assert card["stopped_requests"][0]["request"] == "Create a quote for Beta Networks"
    assert card["replay"] == {"checked": 1, "same": 1, "changed": [], "same_pct": 100.0}
    assert card["cases"] == [{"request": "Create a quote for Gamma Telecom for Fiber 500", "expected": ["INT-05"]}]


def test_training_data_teaches_the_model_to_read_the_action_and_leave_records_to_the_planner(client, world):
    import json as _json

    from app.crm_core import training_reasoning
    from app.orchestration import assistant

    named = list(training_reasoning.customer_named(2))
    codes = {_json.loads(a)["intent_type"] for _, a in named}
    assert {"INT-137", "INT-11", "INT-06", "INT-25"} <= codes and len(codes) > 40
    assert "INT-05" not in codes  # a quote also needs the product - not something the planner can always fill
    text, answer = next((t, a) for t, a in named if _json.loads(a)["intent_type"] == "INT-137")
    assert _json.loads(answer)["entities"] == {} and "not invented" in _json.loads(answer)["rationale"]

    with client.TestSessionLocal() as db:
        user = db.query(User).filter(User.email == "test-admin@default.local").one()
        jid = assistant._record(db, 1, user, "Create a quote for Beta Networks",
                                {"route": "chain", "plan": {"steps": [{"intent_type": c} for c in ("INT-38", "INT-18", "INT-05")]}})
        assistant.record_outcome(db, 1, user, jid, "done", "ok")
        plans = list(training_reasoning.journal_plans(db, 1))
    assert len(plans) == 1
    steps = _json.loads(plans[0]["messages"][2]["content"])["steps"]
    assert [s["intent_type"] for s in steps] == ["INT-38", "INT-18", "INT-05"]
    assert "Create a quote for Beta Networks" in plans[0]["messages"][1]["content"]


def test_a_customer_with_several_lines_is_asked_which_number(client, world, service):
    plan = _plan(client, "Swap the SIM for Pi Group")
    assert [s["intent_type"] for s in plan["steps"]] == ["INT-137"]
    assert not plan["steps"][0]["entities"].get("msisdn")  # never guessed
    assert any("2 mobile lines" in n for n in plan["agent"]["notes"])


def test_a_step_that_fails_while_running_is_re_planned(client, world):
    """Making the order from a draft quote: the run stops at that step, and the agent offers the step that gets the
    quote approved - as a fix to accept, never inserted silently."""
    from app.orchestration import goal_planner

    with client.TestSessionLocal() as db:
        user = db.query(User).filter(User.email == "test-admin@default.local").one()
        fixes = goal_planner.repairs(db, 1, user, {"intent_type": "INT-24", "entities": {}, "text": "Create the order"},
                                     {"quote_id": world["Omega"]["quote_id"]}, 1)
    assert len(fixes) == 1 and fixes[0]["id"] == "agent" and fixes[0]["at"] == 1
    assert [s["intent_type"] for s in fixes[0]["insert"]] == ["INT-06"] and fixes[0]["insert"][0]["added"]
    assert "draft" in fixes[0]["insert"][0]["why"]


def test_the_command_bar_turns_one_request_into_the_chain_it_needs(client, world):
    from app.orchestration import assistant

    with client.TestSessionLocal() as db:
        user = db.query(User).filter(User.email == "test-admin@default.local").one()
        out = assistant.understand(db, 1, user, "Create a quote for Beta Networks")
    assert out["route"] == "chain", out.get("why")
    assert [s["intent_type"] for s in out["plan"]["steps"]] == ["INT-38", "INT-18", "INT-05"]
    assert "Beta Networks" in out["why"] and "accept" in out["why"]


def test_added_steps_are_marked_and_the_plan_waits_for_acceptance(client, world):
    plan = _plan(client, "Create a quote for Beta Networks")
    assert [bool(s.get("added")) for s in plan["steps"]] == [True, True, False]
    assert plan["planner"] == "goal" and plan["agent"]["needs_accept"] and plan["agent"]["customer"] == "Beta Networks"
    assert "configured" in plan["steps"][0]["why"] and plan["steps"][2]["entities"]["offering_name"] == "Fiber 500"
    assert plan["steps"][1]["entities"].get("decision") == "feasible"
    # a plan the request fully named is not waiting on anything extra
    assert not _plan(client, "Approve the lead for Acme Fibre")["agent"]["needs_accept"]
