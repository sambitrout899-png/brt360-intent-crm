def _approved_quote(client, offering_name="Fiber 500 Bundle", price=1000, company="Acme Telecom"):
    client.post(
        "/api/intents",
        json={
            "text": f"Launch a new bundle. name: {offering_name}, composition: Fiber500, "
            f"segment: B2B-SMB, channel: B2B, price: {price}, discount: 0"
        },
    )
    opp_id = client.post(
        "/api/intents",
        json={"text": f"Qualify this lead. company_name: {company}, source: referral, region: North"},
    ).json()["result"]["opportunity_id"]
    quote_id = client.post(
        "/api/intents",
        json={"text": f"Configure and quote this bundle. opportunity_id: {opp_id}, offering_name: {offering_name}"},
    ).json()["result"]["quote_id"]
    client.post("/api/intents", json={"text": f"Approve this quote. quote_id: {quote_id}"})
    return quote_id


def _intent(client, code, **entities):
    return client.post("/api/intents", json={"text": "", "structured": {"intent_type": code, "entities": entities}}).json()


def accept_change_quote(client, quote_id):
    """A B2B change that alters the price is quoted first (crm_core/change_quote.py): approve, propose, the customer
    accepts, the change order is created and fulfilled."""
    assert _intent(client, "INT-06", quote_id=quote_id, decision="approve")["result"]["status"] == "approved"
    proposal = _intent(client, "INT-22", quote_id=quote_id)["result"]["proposal_id"]
    assert _intent(client, "INT-23", proposal_id=proposal, decision="approve")["status"] == "executed"
    made = _intent(client, "INT-24", quote_id=quote_id)
    assert made["status"] == "executed", made
    done = _intent(client, "INT-108", order_id=made["result"]["order_id"])
    assert done["status"] == "executed", done
    return made["result"]["order_id"]


def test_full_o2a_chain_activate_change_cancel(client):
    quote_id = _approved_quote(client)

    activate = client.post("/api/intents", json={"text": f"Activate this order end-to-end. quote_id: {quote_id}"})
    activate_body = activate.json()
    assert activate_body["intent_type"] == "INT-07"
    assert activate_body["status"] == "executed"
    assert activate_body["result"]["status"] == "completed"  # fulfilled: the service lives on as an asset
    assert "order.activated" in activate_body["events"]
    order_id = activate_body["result"]["order_id"]

    # the installed service is changed from its asset - the order only says which asset that is
    change = client.post(
        "/api/intents", json={"text": f"Upgrade this service. order_id: {order_id}, new_price: 1200"}
    )
    change_body = change.json()
    assert change_body["intent_type"] == "INT-08" and change_body["status"] == "failed" and "INT-107" in change_body["rationale"]
    asset_id = _intent(client, "INT-71", order_id=order_id)["result"]["asset_ids"][0]

    upgraded = _intent(client, "INT-107", asset_id=asset_id, asset_operation="modify", quantity=2)
    assert upgraded["status"] == "executed", upgraded
    # a business customer's new price is quoted first, then ordered
    assert upgraded["result"]["route"] == "quote", upgraded["result"]
    accept_change_quote(client, upgraded["result"]["quote_id"])

    cancel = client.post("/api/intents", json={"text": f"Cancel this service. order_id: {order_id}"}).json()
    assert cancel["intent_type"] == "INT-09" and cancel["status"] == "failed"  # not from the order
    ended = _intent(client, "INT-107", asset_id=asset_id, asset_operation="disconnect")
    assert ended["status"] == "executed", ended
    if ended["result"].get("route") == "quote":
        accept_change_quote(client, ended["result"]["quote_id"])
    else:
        assert _intent(client, "INT-108", order_id=ended["result"]["order_id"])["status"] == "executed"


def test_activate_requires_approved_quote(client):
    client.post(
        "/api/intents",
        json={
            "text": "Launch a new bundle. name: Fiber Starter, composition: Fiber100, "
            "segment: B2C, channel: B2C, price: 400, discount: 0"
        },
    )
    opp_id = client.post(
        "/api/intents",
        json={"text": "Qualify this lead. company_name: SmallCo, source: web, region: South"},
    ).json()["result"]["opportunity_id"]
    quote_id = client.post(
        "/api/intents",
        json={"text": "Configure and quote this bundle. opportunity_id: " + str(opp_id) + ", offering_name: Fiber Starter"},
    ).json()["result"]["quote_id"]

    # No approval step - quote is still in draft.
    resp = client.post("/api/intents", json={"text": f"Activate this order end-to-end. quote_id: {quote_id}"})
    assert resp.json()["status"] == "needs_review"


def test_suspend_does_not_release_resources(client):
    quote_id = _approved_quote(client, offering_name="Fiber 500 Bundle Suspend Test", company="SuspendCo")
    order_id = client.post(
        "/api/intents", json={"text": f"Activate this order end-to-end. quote_id: {quote_id}"}
    ).json()["result"]["order_id"]

    from app.models.orders import ServiceOrder

    asset_id = _intent(client, "INT-71", order_id=order_id)["result"]["asset_ids"][0]
    suspended = _intent(client, "INT-107", asset_id=asset_id, asset_operation="suspend")
    assert suspended["status"] == "executed" and suspended["result"]["operation"] == "suspend", suspended
    assert _intent(client, "INT-108", order_id=suspended["result"]["order_id"])["status"] == "executed"
    with client.TestSessionLocal() as db:  # the installed order's network resources stay held while suspended
        held = [r for so in db.query(ServiceOrder).filter(ServiceOrder.order_id == order_id) for r in so.resources]
        assert held and all(r.status.value != "released" for r in held)
