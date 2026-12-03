"""Quote and order revisions (crm_core/deal_revision.py).

A quote is revised as its next version under the same quote number, with any change; a change to how the service is
built goes to Presales on a change opportunity, then approval and the revised proposal follow by themselves. A change
found on site during installation is applied in flight: the engineer's own network parameters at once; a price change
requoted, approved, accepted by the customer and reconciled into the order down to its work orders - while only the
installation waits. Declined, the order goes on exactly as ordered; past the point of no return it is placed once live."""

from test_sales_to_order import _launch, classic_fulfillment, run

from app.models.assurance import WorkOrder
from app.models.crm import Quote
from app.models.fulfillment import Proposal
from app.models.order_mgmt import OmOrderRevision
from app.models.orders import Order
from app.models.revision import DealRevision

DESIGN = [
    {"op": "upsert_attribute", "name": "Bandwidth", "kind": "pricing", "values": ["100 Mbps", "200 Mbps"], "affects_provisioning": True,
     "price_impacts": [{"value": "100 Mbps", "amount": 0}, {"value": "200 Mbps", "amount": 500}]},
    {"op": "upsert_attribute", "name": "Contract term", "kind": "pricing", "values": ["12 months", "36 months"]},
    {"op": "upsert_attribute", "name": "CPE type", "kind": "technical", "values": ["Cisco", "Juniper"]},
    {"op": "upsert_attribute", "name": "VLAN ID", "kind": "technical", "data_type": "number", "capture_stage": "installation"},
]


def _product(client):
    _launch(client)
    body = run(client, "INT-42", offering_name="Fiber 900", design=DESIGN)
    assert body["status"] == "executed", body.get("rationale")


def _approved_quote(client, company):
    opp = client.post("/api/intents", json={"text": f"Qualify this lead. company_name: {company}, source: referral, region: North"}).json()
    opp_id = opp["result"]["opportunity_id"]
    assert run(client, "INT-37", opportunity_id=opp_id, offering_name="Fiber 900",
               pricing_attributes={"Bandwidth": "100 Mbps", "Contract term": "36 months"}, technical_attributes={"CPE type": "Cisco"})["status"] == "executed"
    assert run(client, "INT-38", opportunity_id=opp_id, address="12 King Fahd Road")["status"] == "executed"
    assert run(client, "INT-18", opportunity_id=opp_id, decision="feasible")["result"]["stage"] == "feasible"
    quote = run(client, "INT-05", opportunity_id=opp_id, offering_name="Fiber 900")
    assert quote["status"] == "executed", quote.get("rationale")
    quote_id = quote["result"]["quote_id"]
    assert run(client, "INT-06", quote_id=quote_id, decision="approve")["result"]["status"] == "approved"
    return quote_id


def _installing(client, company):
    """An order at its installation: quote approved, PO matched, order approved, WFM1 raised."""
    classic_fulfillment(client)
    quote_id = _approved_quote(client, company)
    total = client.get(f"/api/quotes/{quote_id}").json()["total_price"]
    run(client, "INT-39", quote_id=quote_id, po_number="PO-1", po_amount=total)
    order_id = run(client, "INT-40", quote_id=quote_id)["result"]["order_id"]
    approved = run(client, "INT-25", order_id=order_id, decision="approve")
    assert approved["status"] == "executed", approved.get("rationale")
    return quote_id, order_id, approved["result"]["work_order_id"]


def _db(client):
    return client.TestSessionLocal()


def _rev(client, number):
    return client.get(f"/api/revisions/{number}").json()


# ---------------------------------------------------------------- revising a quote


def test_a_quote_revision_keeps_the_quote_number_and_goes_for_approval_and_proposal(client):
    _product(client)
    quote_id = _approved_quote(client, "Number Co")
    start = client.get(f"/api/revisions/quote/{quote_id}/start").json()
    number = start["quote_label"]
    assert start["pricing_attributes"]["Bandwidth"] == "100 Mbps"

    body = run(client, "INT-30", quote_id=quote_id, requested_discount_pct=5, service_term_months=24, reason="asked for 5% off")
    assert body["status"] == "executed", body.get("rationale")
    result = body["result"]
    assert result["revision_number"] == 2 and result["quote_number"] == number
    assert result["kind"] == "commercial" and result["needs_presales"] is False  # a price-only change skips Presales
    new_id = result["new_quote_id"]
    versions = client.get(f"/api/revisions/quote/{new_id}/start").json()["versions"]
    assert [v["label"] for v in versions] == [number, f"{number} rev 2"]
    assert versions[0]["status"] == "superseded"
    rev = _rev(client, result["revision"])
    assert {c["parameter"] for c in rev["changes"]} == {"Discount", "Service term"}
    assert rev["status"] in ("approval", "customer")
    if client.get(f"/api/quotes/{new_id}").json()["status"] == "pending_approval":
        run(client, "INT-06", quote_id=new_id, decision="approve")
    rev = _rev(client, result["revision"])
    assert rev["status"] == "customer"  # approved: its revised proposal went out by itself
    with _db(client) as db:
        assert db.query(Proposal).filter(Proposal.quote_id == new_id).count() == 1


def test_a_technical_change_goes_to_presales_on_a_change_opportunity(client):
    _product(client)
    quote_id = _approved_quote(client, "Presales Co")
    body = run(client, "INT-30", quote_id=quote_id, pricing_attributes={"Bandwidth": "200 Mbps"}, technical_attributes={"CPE type": "Juniper"})
    assert body["status"] == "executed", body.get("rationale")
    result = body["result"]
    assert result["revision_status"] == "presales" and result["kind"] == "both" and result["monthly_delta"] > 0
    change_opp = result["change_opportunity_id"]
    opp = client.get(f"/api/records/opportunity/{change_opp}").json()
    assert opp["owner_position"]["name"] == "Presales"

    feasible = run(client, "INT-18", opportunity_id=change_opp, decision="feasible", notes="port free on the OLT")
    assert feasible["status"] == "executed", feasible.get("rationale")
    rev = _rev(client, result["revision"])
    assert rev["status"] in ("approval", "customer")  # Presales done: submitted for approval by itself
    assert any("Feasible - port free on the OLT" in t["what"] for t in rev["timeline"])


def test_not_feasible_keeps_the_previous_version(client):
    _product(client)
    quote_id = _approved_quote(client, "Duct Co")
    result = run(client, "INT-30", quote_id=quote_id, technical_attributes={"CPE type": "Juniper"})["result"]
    assert result["revision_status"] == "presales"
    run(client, "INT-18", opportunity_id=result["change_opportunity_id"], decision="not_feasible", notes="no rack space")
    assert _rev(client, result["revision"])["status"] == "not_feasible"
    assert client.get(f"/api/quotes/{quote_id}").json()["status"] == "approved"  # the deal still has its quote
    assert client.get(f"/api/quotes/{result['new_quote_id']}").json()["status"] == "cancelled"


def test_a_draft_needs_changes_and_an_ordered_quote_is_changed_on_the_order(client):
    _product(client)
    quote_id, order_id, _ = _installing(client, "Ordered Co")
    refused = run(client, "INT-30", quote_id=quote_id, requested_discount_pct=3)
    assert refused["status"] == "failed" and "Change an order in flight" in refused["rationale"]
    buttons = client.get(f"/api/records/order/{order_id}").json()["actions"]
    change = next(a for a in buttons if a["intent"] == "INT-180")
    form = client.post("/api/intents/prepare", json={"intent_type": "INT-180", "entities": change["entities"]})
    assert form.status_code == 200, form.text
    assert form.json()["values"]["pricing_attributes"]["Bandwidth"] == "100 Mbps"  # the form starts from what the order has


# ---------------------------------------------------------------- a change found on site


def test_the_engineers_own_parameter_is_applied_at_once(client):
    _product(client)
    _, order_id, wo = _installing(client, "Vlan Co")
    body = run(client, "INT-180", order_id=order_id, work_order_id=wo, technical_attributes={"VLAN ID": "340"}, reason="VLAN 120 taken")
    assert body["status"] == "executed", body.get("rationale")
    assert body["result"]["revision_status"] == "applied" and body["result"]["kind"] == "technical"
    with _db(client) as db:
        assert "VLAN ID: 340" in db.get(WorkOrder, wo).technical_parameters
        assert db.query(OmOrderRevision).filter(OmOrderRevision.order_id == order_id, OmOrderRevision.kind == "revision").count() == 1
    assert run(client, "INT-26", work_order_id=wo)["status"] == "executed"  # nothing holds the installation


def test_a_price_change_on_site_is_requoted_accepted_and_reconciled_into_the_order(client):
    _product(client)
    client.put("/api/revisions/settings", json={"presales_from_site": False})
    quote_id, order_id, wo = _installing(client, "Upgrade Co")
    before = client.get(f"/api/orders/{order_id}").json()["monthly_price"]
    body = run(client, "INT-180", order_id=order_id, work_order_id=wo, pricing_attributes={"Bandwidth": "200 Mbps"},
               reason="the site needs 200 Mbps")
    assert body["status"] == "executed", body.get("rationale")
    result = body["result"]
    assert result["monthly_delta"] > 0 and result["needs_customer"] is True
    number = result["revision"]
    rev = _rev(client, number)
    new_quote = rev["quote_id"]
    assert rev["quote_label"].endswith("rev 2")
    held = run(client, "INT-26", work_order_id=wo)
    assert held["status"] == "failed" and number in held["rationale"]  # only the installation waits
    if client.get(f"/api/quotes/{new_quote}").json()["status"] == "pending_approval":
        run(client, "INT-06", quote_id=new_quote, decision="approve")
    assert _rev(client, number)["status"] == "customer"
    with _db(client) as db:
        proposal = db.query(Proposal).filter(Proposal.quote_id == new_quote).one().id
    accepted = run(client, "INT-23", proposal_id=proposal, decision="approve")
    assert accepted["status"] == "executed", accepted.get("rationale")

    rev = _rev(client, number)
    assert rev["status"] == "applied", rev["timeline"]
    order = client.get(f"/api/orders/{order_id}").json()
    assert order["monthly_price"] > before
    with _db(client) as db:
        o = db.get(Order, order_id)
        assert o.quote_id == new_quote
        assert db.get(Quote, quote_id).status.value == "superseded"
        assert db.query(OmOrderRevision).filter(OmOrderRevision.order_id == order_id, OmOrderRevision.kind == "revision").count() == 1
        assert "Bandwidth: 200 Mbps" in db.get(WorkOrder, wo).technical_parameters
    assert any(m["code"] == "order_revised" for m in order["milestones"])
    assert run(client, "INT-26", work_order_id=wo)["status"] == "executed"  # released


def test_declined_the_order_goes_on_as_ordered(client):
    _product(client)
    client.put("/api/revisions/settings", json={"presales_from_site": False})
    quote_id, order_id, wo = _installing(client, "Decline Co")
    before = client.get(f"/api/orders/{order_id}").json()["monthly_price"]
    result = run(client, "INT-180", order_id=order_id, work_order_id=wo, pricing_attributes={"Bandwidth": "200 Mbps"})["result"]
    rev = _rev(client, result["revision"])
    if client.get(f"/api/quotes/{rev['quote_id']}").json()["status"] == "pending_approval":
        run(client, "INT-06", quote_id=rev["quote_id"], decision="approve")
    with _db(client) as db:
        proposal = db.query(Proposal).filter(Proposal.quote_id == rev["quote_id"]).one().id
    run(client, "INT-23", proposal_id=proposal, decision="reject")
    assert _rev(client, result["revision"])["status"] == "declined"
    assert client.get(f"/api/orders/{order_id}").json()["monthly_price"] == before
    assert client.get(f"/api/quotes/{quote_id}").json()["status"] == "approved"
    with _db(client) as db:
        assert db.get(Order, order_id).quote_id == quote_id
    assert run(client, "INT-26", work_order_id=wo)["status"] == "executed"


def test_withdrawn_releases_the_installation(client):
    _product(client)
    client.put("/api/revisions/settings", json={"presales_from_site": False})
    _, order_id, wo = _installing(client, "Withdraw Co")
    number = run(client, "INT-180", order_id=order_id, work_order_id=wo, pricing_attributes={"Bandwidth": "200 Mbps"})["result"]["revision"]
    out = client.post(f"/api/revisions/{number}/withdraw", json={"reason": "customer changed their mind"})
    assert out.status_code == 200, out.text
    assert _rev(client, number)["status"] == "withdrawn"
    assert run(client, "INT-26", work_order_id=wo)["status"] == "executed"


def test_past_the_point_of_no_return_it_is_placed_once_live(client):
    _product(client)
    client.put("/api/revisions/settings", json={"presales_from_site": False, "ponr_commercial": "at_installation"})
    _, order_id, wo = _installing(client, "Later Co")
    result = run(client, "INT-180", order_id=order_id, work_order_id=wo, pricing_attributes={"Bandwidth": "200 Mbps"})["result"]
    assert result["strategy"] == "after_activation"
    rev = _rev(client, result["revision"])
    if client.get(f"/api/quotes/{rev['quote_id']}").json()["status"] == "pending_approval":
        run(client, "INT-06", quote_id=rev["quote_id"], decision="approve")
    with _db(client) as db:
        proposal = db.query(Proposal).filter(Proposal.quote_id == rev["quote_id"]).one().id
    run(client, "INT-23", proposal_id=proposal, decision="approve")
    assert _rev(client, result["revision"])["status"] == "scheduled"  # accepted - waits for the service to go live
    before = client.get(f"/api/orders/{order_id}").json()["monthly_price"]
    wo2 = run(client, "INT-26", work_order_id=wo)["result"]["work_order_id"]  # nothing waits - the order finishes as ordered
    wo3 = run(client, "INT-27", work_order_id=wo2, signature="ok")["result"]["work_order_id"]
    assert run(client, "INT-28", work_order_id=wo3, document_ref="ESAN-1")["status"] == "executed"
    assert client.get(f"/api/orders/{order_id}").json()["monthly_price"] == before  # the original order untouched
    rev = _rev(client, result["revision"])
    assert rev["status"] == "applied", rev["timeline"]
    with _db(client) as db:
        change = db.get(Order, rev["applied"]["change_order_id"])
        assert change.order_type.value == "change" and change.quote_id == rev["quote_id"] and change.monthly_price > before


def test_a_change_in_flight_reaches_the_fulfilment_plan(client):
    """With the out-of-the-box fulfilment plans: every fulfilment order carries the change, provisioning already done is redone,
    the technical order's installation job gets the new job card."""
    import json

    from app.models.fulfillment_orders import FulfillmentOrder, FulfillmentTask

    _product(client)
    client.put("/api/revisions/settings", json={"presales_from_site": False})
    quote_id = _approved_quote(client, "Plan Co")
    total = client.get(f"/api/quotes/{quote_id}").json()["total_price"]
    run(client, "INT-39", quote_id=quote_id, po_number="PO-9", po_amount=total)
    order_id = run(client, "INT-40", quote_id=quote_id)["result"]["order_id"]
    approved = run(client, "INT-25", order_id=order_id, decision="approve")
    assert approved["status"] == "executed" and approved["result"].get("fulfillment_order"), approved
    with _db(client) as db:
        done_before = {t.id for t in db.query(FulfillmentTask).join(FulfillmentOrder, FulfillmentOrder.id == FulfillmentTask.fulfillment_order_id)
                       .filter(FulfillmentOrder.crm_order_id == order_id, FulfillmentTask.status == "completed",
                               FulfillmentTask.function.in_(("design_service", "assign_logical", "reserve_physical"))).all()}
    assert done_before, "the plan should have done some provisioning already"
    body = run(client, "INT-180", order_id=order_id, technical_attributes={"CPE type": "Juniper"}, reason="Cisco out of stock")
    assert body["status"] == "executed", body.get("rationale")
    assert body["result"]["revision_status"] == "applied"
    with _db(client) as db:
        for fo in db.query(FulfillmentOrder).filter(FulfillmentOrder.crm_order_id == order_id).all():
            assert json.loads(fo.data_json)["order"]["technical"]["CPE type"] == "Juniper"
        redone = db.query(FulfillmentTask).join(FulfillmentOrder, FulfillmentOrder.id == FulfillmentTask.fulfillment_order_id).filter(
            FulfillmentOrder.crm_order_id == order_id, FulfillmentTask.label.like("%again (REV-%")).count()
        assert redone == len(done_before)
        for wo in db.query(WorkOrder).filter(WorkOrder.order_id == order_id, WorkOrder.status.notin_(("complete", "cancelled"))).all():
            assert "CPE type: Juniper" in wo.technical_parameters


def test_revisions_are_understood_from_plain_english(client):
    from app.intent_engine import classifier

    assert classifier._process_step("Withdraw revision REV-000004", None).intent_type == "INT-181"
    step = classifier._process_step("Order 12: VLAN ID 340 instead of 120", None)
    assert step.intent_type == "INT-180" and step.entities["order_id"] == 12
