"""A B2B customer's post-order changes: when the change alters what the customer pays it goes through the quote
process (approve, proposal, the customer's answer, revisions) and only then becomes the change order; otherwise the
B2B change order is created at once. B2C changes are ordered directly, as before."""

from app.models.abo import QuoteChange
from app.models.crm import Opportunity, OpportunityStage
from app.models.fulfillment import Asset
from app.models.orders import Order, OrderType
from test_sales_to_order import _launch, run


def _installed(client, name="Globex Steel", segment="B2B"):
    """A customer with a live Fiber 900 (1000 / month), installed as an asset."""
    _launch(client)
    if segment == "B2B":
        party = run(client, "INT-15", name=name, segment="B2B", email=f"ops@{name.split()[0].lower()}.example")["result"]["party_id"]
    else:
        party = run(client, "INT-41", name=name, email=f"{name.split()[0].lower()}@example.com")["result"]["party_id"]
    out = run(client, "INT-07", party_id=party, offering_name="Fiber 900")
    assert out["status"] == "executed", out
    db = client.TestSessionLocal()
    try:
        order = db.get(Order, out["result"]["order_id"])
        asset = db.query(Asset).filter(Asset.service_account_id == order.service_account_id).one()
        return party, out["result"]["order_id"], asset.id
    finally:
        db.close()


def _orders(client, party):
    db = client.TestSessionLocal()
    try:
        return db.query(Order).filter(Order.party_id == party).count()
    finally:
        db.close()


def test_a_price_changing_b2b_modify_goes_through_the_quote_process(client):
    party, _, asset = _installed(client)
    before = _orders(client, party)

    out = run(client, "INT-107", asset_id=asset, asset_operation="modify", quantity=2)
    assert out["status"] == "executed", out
    res = out["result"]
    assert res["route"] == "quote" and res["commercial"] and "monthly price goes from 1,000.00 to 2,000.00" in res["reasons"][0], res
    assert res["new_monthly"] == 2000 and res["current_monthly"] == 1000
    assert _orders(client, party) == before  # no order until the customer accepts the quote
    quote = client.get(f"/api/quotes/{res['quote_id']}").json()
    assert quote["status"] == "draft" and quote["total_price"] == 2000 and quote["change"]["asset_id"] == asset
    assert quote["change"]["operation"] == "modify" and quote["change"]["status"] == "quoted"
    db = client.TestSessionLocal()
    try:
        opp = db.get(Opportunity, res["opportunity_id"])
        assert opp.lead.party_id == party and opp.stage == OpportunityStage.quoted and "Modify" in opp.name
    finally:
        db.close()
    # the next steps are the quote's
    assert {a["code"] for a in out["next_actions"]} >= {"INT-06", "INT-19"}, out["next_actions"]

    # one change at a time is quoted for a service
    again = run(client, "INT-107", asset_id=asset, asset_operation="modify", quantity=3)
    assert again["status"] == "failed" and "already has a change being quoted" in str(again), again
    # revised: the price negotiated on the draft quote is what the changed service costs
    over = run(client, "INT-116", quote_id=res["quote_id"], override_price=1800, reason="Two-year commitment")
    assert over["status"] == "executed", over
    assert run(client, "INT-06", quote_id=res["quote_id"], decision="approve")["result"]["status"] == "approved"
    # INT-07 can't activate an (approved) change quote as a new connection
    wrong = run(client, "INT-07", quote_id=res["quote_id"])
    assert wrong["status"] == "failed" and "change to an installed service" in str(wrong), wrong
    proposal = run(client, "INT-22", quote_id=res["quote_id"])["result"]["proposal_id"]
    assert run(client, "INT-23", proposal_id=proposal, decision="approve")["status"] == "executed"
    made = run(client, "INT-24", quote_id=res["quote_id"])
    assert made["status"] == "executed", made
    db = client.TestSessionLocal()
    try:
        order = db.get(Order, made["result"]["order_id"])
        assert order.order_type == OrderType.change and order.quote_id == res["quote_id"] and order.monthly_price == 1800
        assert order.items[0].quantity == 2 and order.items[0].net_unit_price == 900
        link = db.query(QuoteChange).filter(QuoteChange.quote_id == res["quote_id"]).one()
        assert link.status == "ordered" and link.order_id == order.id
        assert db.get(Opportunity, res["opportunity_id"]).stage == OpportunityStage.won
        order_id = order.id
    finally:
        db.close()
    # fulfilled: the asset now has 2 at the accepted price
    assert run(client, "INT-108", order_id=order_id)["status"] == "executed"
    db = client.TestSessionLocal()
    try:
        import json

        live = db.query(Asset).filter(Asset.id == asset).one()
        data = json.loads(live.instance_json)
        assert data["quantity"] == 2 and data["net_unit_price"] == 900, data
    finally:
        db.close()
    # ordering the same quote twice is refused
    assert run(client, "INT-24", quote_id=res["quote_id"])["status"] == "failed"


def test_a_change_without_a_price_change_is_ordered_at_once(client):
    party, _, asset = _installed(client, "Initech Ltd")
    before = _orders(client, party)
    out = run(client, "INT-107", asset_id=asset, asset_operation="suspend")
    assert out["status"] == "executed", out
    assert out["result"]["route"] == "order" and out["result"]["commercial"] is False and out["result"]["order_id"]
    assert _orders(client, party) == before + 1
    db = client.TestSessionLocal()
    try:
        assert db.query(QuoteChange).count() == 0
    finally:
        db.close()


def test_a_new_price_for_a_b2b_service_is_quoted_from_the_asset(client):
    party, order_id, asset = _installed(client, "Umbrella Corp")
    on_order = run(client, "INT-08", order_id=order_id, new_monthly_price=1500)
    assert on_order["status"] == "failed" and f"asset #{asset}" in on_order["rationale"], on_order  # never from the order
    out = run(client, "INT-107", asset_id=asset, asset_operation="modify", new_monthly_price=1500)
    assert out["status"] == "executed", out
    assert out["result"]["route"] == "quote" and out["result"]["new_monthly"] == 1500, out["result"]
    quote = client.get(f"/api/quotes/{out['result']['quote_id']}").json()
    assert quote["total_price"] == 1500 and quote["change"]["asset_id"] == asset
    # withdrawn: the service can be changed again
    assert run(client, "INT-20", quote_id=out["result"]["quote_id"])["status"] == "executed"
    again = run(client, "INT-107", asset_id=asset, asset_operation="modify", quantity=2)
    assert again["status"] == "executed" and again["result"]["route"] == "quote", again


def test_b2c_changes_are_ordered_directly(client):
    party, _, asset = _installed(client, "Priya Home", segment="B2C")
    out = run(client, "INT-107", asset_id=asset, asset_operation="modify", quantity=2)
    assert out["status"] == "executed", out
    assert "route" not in out["result"] and out["result"]["order_id"] and out["result"]["new_monthly"] == 2000
