"""2026-11-13 batch: the feasibility site comes from the opportunity; the configured product reaches the quote form;
intents are given to roles and positions (never departments); the requested service duration reaches the proposal,
the agreement and the order; orders fulfilled by the out-of-the-box plans are in COM / SOM / TOM; a credit decision
is kept whatever happens to the action that made it."""

from tests.test_sales_to_order import _feasible_opportunity, _launch, _opportunity, _user, run


def _prepare(client, code, **entities):
    return client.post("/api/intents/prepare", json={"intent_type": code, "entities": entities}).json()


def _field(prepared, key):
    return next(f for f in prepared["fields"] if f["key"] == key)


def _value(prepared, key):
    return (prepared.get("values") or prepared.get("entities") or {}).get(key, _field(prepared, key).get("value"))


# ---------------------------------------------------------------- 1. the site of the feasibility check


def test_the_feasibility_site_is_carried_from_the_opportunity(client):
    _launch(client)
    opp_id = _opportunity(client, "Site Co")
    assert run(client, "INT-37", opportunity_id=opp_id, offering_name="Fiber 900")["status"] == "executed"
    assert run(client, "INT-38", opportunity_id=opp_id, address="7 Ring Road, Pune")["status"] == "executed"
    prepared = _prepare(client, "INT-18", opportunity_id=opp_id)
    assert _value(prepared, "address") == "7 Ring Road, Pune", prepared
    assert "the opportunity" in _field(prepared, "address")["help"]
    # the check runs at that site without anyone typing it again
    body = run(client, "INT-18", opportunity_id=opp_id, decision="feasible")
    assert body["status"] == "executed" and body["result"]["site_address"] == "7 Ring Road, Pune", body


# ---------------------------------------------------------------- 2. the configured product on the quote


def test_the_quote_form_starts_from_the_configured_product(client):
    _launch(client)
    opp_id = _feasible_opportunity(client, "Config Co")  # configured with Bandwidth 100 Mbps, Contract term 36 months
    prepared = _prepare(client, "INT-05", opportunity_id=opp_id)
    assert _value(prepared, "offering_name") == "Fiber 900"
    assert _value(prepared, "pricing_attributes") == {"Bandwidth": "100 Mbps", "Contract term": "36 months"}, prepared
    quote = run(client, "INT-05", opportunity_id=opp_id, offering_name="Fiber 900")
    assert quote["status"] == "executed", quote
    detail = client.get(f"/api/quotes/{quote['result']['quote_id']}").json()
    assert detail["configuration"]["pricing_attributes"]["Bandwidth"] == "100 Mbps"


# ---------------------------------------------------------------- 3. intents for roles and positions only


def test_an_intent_given_to_a_position_is_open_to_its_holders_only(client):
    positions = client.get("/api/admin/positions").json()
    position = positions[0]
    holder, other = _user(client, "holder@default.local"), _user(client, "other@default.local")
    assert client.put(f"/api/admin/positions/{position['id']}/members", json={"user_ids": [holder]}).status_code == 200
    catalog = client.get("/api/admin/intents").json()
    assert {"id", "name", "department"} <= set(catalog["positions"][0])
    saved = client.put("/api/admin/intents/INT-58", json={"position_ids": [position["id"]]})
    assert saved.status_code == 200 and saved.json()["position_ids"] == [position["id"]]
    assert client.put("/api/admin/intents/INT-58", json={"position_ids": [999999]}).status_code == 400

    def codes(user_id):
        return {i["code"] for i in client.get("/api/intents/catalog", headers={"X-Test-User-Id": str(user_id)}).json()["intents"]}

    assert "INT-58" in codes(holder)
    assert "INT-58" not in codes(other)
    refused = run(client, "INT-58", other, party_id=1, amount=10)
    assert refused["status"] == "failed" and "roles or positions" in refused["rationale"]


# ---------------------------------------------------------------- 4. the requested service duration


def test_the_requested_service_duration_reaches_the_documents_and_the_order(client):
    from app.crm_core import quote_documents
    from app.models.crm import Quote

    _launch(client)
    opp_id = _feasible_opportunity(client, "Term Co")
    quote = run(client, "INT-05", opportunity_id=opp_id, offering_name="Fiber 900", service_term_months=24)
    assert quote["status"] == "executed", quote
    quote_id = quote["result"]["quote_id"]
    assert client.get(f"/api/quotes/{quote_id}").json()["configuration"]["service_term_months"] == 24
    db = client.TestSessionLocal()
    try:
        q = db.get(Quote, quote_id)
        deal = quote_documents._deal(db, q.tenant_id, q)
        assert deal["term"] == 24 and deal["values"]["service_term"] == "24 months (2 years)"
        assert "24 months" in quote_documents._fill(quote_documents.template(db, q.tenant_id, "proposal")["terms"], deal["values"])
        assert "24 months" in quote_documents._fill(quote_documents.template(db, q.tenant_id, "agreement")["terms"], deal["values"])
        pdf, _ = quote_documents.render(db, q.tenant_id, q, "proposal")
        assert pdf.startswith(b"%PDF")
    finally:
        db.close()
    # without a duration on the quote, the one configured on the opportunity ("Contract term 36 months") stands
    other = run(client, "INT-05", opportunity_id=_feasible_opportunity(client, "Term Two"), offering_name="Fiber 900")
    assert client.get(f"/api/quotes/{other['result']['quote_id']}").json()["configuration"]["service_term_months"] == 36
    assert run(client, "INT-05", opportunity_id=opp_id, offering_name="Fiber 900", service_term_months="forever")["status"] == "failed"


# ---------------------------------------------------------------- 5. the out-of-the-box plans and the queues


def test_an_order_whose_product_names_no_product_line_is_a_fixed_line(client):
    from types import SimpleNamespace

    from app.models.catalog import ProductOffering
    from app.models.tenant import Tenant
    from app.orchestration import fulfillment_engine

    db = client.TestSessionLocal()
    try:
        tid = db.query(Tenant).first().id
        offering = ProductOffering(tenant_id=tid, name="Plain Line", segment="B2C", price=500, composition="Nothing Known")
        db.add(offering)
        db.flush()
        order = SimpleNamespace(tenant_id=tid, items=[SimpleNamespace(product_offering_id=offering.id)])
        assert fulfillment_engine.service_type_of(db, order) == "fixed"  # an out-of-the-box plan takes it, not the classic chain
        assert fulfillment_engine.service_type_of(db, SimpleNamespace(tenant_id=tid, items=[])) == ""
        db.rollback()
    finally:
        db.close()


def test_a_mobile_order_shows_in_the_order_monitor(client):
    from tests.test_mobile_subscribers import catalog, consumer, ok, run as mrun

    catalog(client)
    who = consumer(client, "Mobile Monitor")
    done = ok(mrun(client, "INT-136", party_id=who, offering_name="Prepaid Pay-as-you-go", sim_type="esim", initial_recharge=199))
    order_id = done["orders"][0]["order_id"]
    rows = [r for r in client.get("/api/fulfillment/orders").json() if r["crm_order_id"] == order_id]
    assert rows and rows[0]["pattern"].startswith("Mobile"), client.get("/api/fulfillment/orders").json()
    assert done["count"] == 1 and done["lines"][0]["msisdn"]


# ---------------------------------------------------------------- 6. the credit decision is kept


def test_a_credit_decision_outlives_the_action_that_failed_after_it(client):
    from app.crm_core import om_service
    from app.models.order_mgmt import OmCreditCheck
    from app.orchestration.orchestrator import SagaStep, run_saga

    db = client.TestSessionLocal()
    try:
        before = db.query(OmCreditCheck).count()

        def check():
            om_service.credit_check(db, 1, 1, 500.0, "party", None)
            return {}

        def boom():
            raise ValueError("something later failed")

        assert not run_saga(db, [SagaStep("check", check), SagaStep("boom", boom)]).ok
        db.commit()
        assert db.query(OmCreditCheck).count() == before + 1  # the decision is still on file
        assert db.query(OmCreditCheck).order_by(OmCreditCheck.id.desc()).first().result in ("approved", "review", "declined")
    finally:
        db.close()
