"""The account hierarchy, Siebel style: customer -> billing / service aggregators -> billing accounts (with their
billing profiles) and service accounts (where services are installed, each billed to a billing account and a
billing profile) - built with INT-72 / INT-74, picked (with defaults) on the order, rolled up to the customer and
billed to the payer."""

from app.crm_core import abo_service, account_hierarchy, comm_service
from app.models.accounts import ServiceAccount
from app.models.fulfillment import Asset
from app.models.orders import BillingAccount, Order
from test_sales_to_order import _launch, run

CM = "/api/comms"


def _child(client, name, parent, account_class):
    out = run(client, "INT-72", account_name=name, parent_id=parent, account_class=account_class)
    assert out["status"] == "executed", out
    return out["result"]["party_id"]


def _tata(client):
    """Tata Steel [customer]
         ├─ Tata Billing [billing aggregator]
         │   └─ Tata Steel Bill [billing]  - profile "Monthly e-bill"
         └─ Tata Services [service aggregator]
             ├─ Jamshedpur Plant [service]
             └─ Kolkata Office [service]"""
    _launch(client)
    tata = run(client, "INT-41", name="Tata Steel", email="it@tatasteel.example")["result"]["party_id"]
    agg = _child(client, "Tata Billing", tata, "billing_aggregator")
    bill = _child(client, "Tata Steel Bill", agg, "billing")
    services = _child(client, "Tata Services", tata, "service_aggregator")
    plant = _child(client, "Jamshedpur Plant", services, "service")
    office = _child(client, "Kolkata Office", services, "service")
    prof = run(client, "INT-74", party_id=bill, profile_name="Monthly e-bill", frequency="monthly", payment_method="bill_me")
    assert prof["status"] == "executed", prof
    return {"tata": tata, "agg": agg, "bill": bill, "services": services, "plant": plant, "office": office,
            "profile": prof["result"]["billing_profile_id"]}


def test_the_tree_keeps_its_shape(client):
    t = _tata(client)
    # a billing account never sits under a service account, nor a service aggregator under a billing account
    bad = run(client, "INT-72", account_name="Plant Billing", parent_id=t["plant"], account_class="billing")
    assert bad["status"] == "failed" and "can't sit under" in bad["rationale"], bad
    bad = run(client, "INT-72", account_name="Odd Group", parent_id=t["bill"], account_class="service_aggregator")
    assert bad["status"] == "failed" and "can't sit under" in bad["rationale"], bad
    # reclassifying an aggregator that has billing accounts under it into a service account would orphan them
    bad = run(client, "INT-72", party_id=t["agg"], account_class="service")
    assert bad["status"] == "failed" and "move it first" in bad["rationale"], bad
    # a service account may sit under a billing account (it is billed there)
    under_bill = _child(client, "Bill-side Site", t["bill"], "service")
    assert account_hierarchy.default_billing(client.TestSessionLocal(), 1, under_bill) == t["bill"]  # billed where it sits

    view = client.get(f"{CM}/accounts/{t['plant']}").json()["hierarchy"]
    assert view["party_id"] == t["tata"] and view["account_class"] == "customer"
    by_name = {}

    def walk(node):
        by_name[node["name"]] = node
        for c in node["children"]:
            walk(c)

    walk(view)
    assert by_name["Tata Steel Bill"]["billing_profiles"][0]["name"] == "Monthly e-bill"
    assert by_name["Tata Steel Bill"]["class_label"] == "Billing account"
    assert set(by_name["Tata Services"]["allowed_children"]) == {"service_aggregator", "service"}
    assert by_name["Bill-side Site"]["account_class"] == "service" and under_bill


def test_an_order_is_installed_on_a_service_account_and_billed_to_the_payer(client):
    t = _tata(client)

    # the form offers the hierarchy's accounts, with defaults: the first service account, the only billing account, its primary profile
    form = client.post("/api/intents/prepare", json={"intent_type": "INT-07", "entities": {"party_id": t["tata"], "offering_name": "Fiber 900"}})
    assert form.status_code == 200, form.text
    fields = {f["key"]: f for f in form.json()["fields"]}
    assert {o["value"] for o in fields["service_account_party_id"]["options"]} == {str(t["plant"]), str(t["office"])}
    assert [o["value"] for o in fields["billing_account_party_id"]["options"]] == [str(t["bill"])]
    assert fields["service_account_party_id"]["value"] == str(t["plant"]) and fields["service_account_party_id"]["origin"] == "account"
    assert fields["billing_account_party_id"]["value"] == str(t["bill"]) and fields["billing_account_party_id"]["display"] == "Tata Steel Bill"
    assert fields["billing_profile_id"]["value"] == str(t["profile"])

    out = run(client, "INT-07", party_id=t["tata"], offering_name="Fiber 900", service_account_party_id=str(t["office"]),
              billing_account_party_id=str(t["bill"]), billing_profile_id=str(t["profile"]))  # as the form sends them
    assert out["status"] == "executed", out
    db = client.TestSessionLocal()
    try:
        order = db.get(Order, out["result"]["order_id"])
        sa = db.get(ServiceAccount, order.service_account_id)
        payer = db.get(BillingAccount, sa.billing_account_id)
        assert order.party_id == t["tata"] and sa.party_id == t["office"] and payer.party_id == t["bill"]
        assert order.billing_profile_id == t["profile"] and sa.name == "Kolkata Office"
        assets = abo_service.customer_assets(db, 1, t["tata"])  # rolled up to the customer
        assert [a.service_account_id for a in assets] == [sa.id] and assets[0].billing_profile_id == t["profile"]
        assert abo_service.customer_assets(db, 1, t["plant"]) == []
        # billed to the billing account - not to the customer, nor to the site
        assert [o.id for o in comm_service.live_orders(db, 1, t["bill"])] == [order.id]
        assert comm_service.live_orders(db, 1, t["tata"]) == [] and comm_service.live_orders(db, 1, t["office"]) == []
        # the activation's billing went to the payer's billing account
        assert payer.status == "active"
    finally:
        db.close()

    view = client.get(f"{CM}/accounts/{t['tata']}").json()["hierarchy"]
    assert view["rollup_services"] == 1
    office = next(c for c in next(c for c in view["children"] if c["name"] == "Tata Services")["children"] if c["name"] == "Kolkata Office")
    assert office["service_list"][0]["billed_to"] == "Tata Steel Bill" and office["service_list"][0]["billing_profile"] == "Monthly e-bill"
    bill = next(c for c in next(c for c in view["children"] if c["name"] == "Tata Billing")["children"])
    assert bill["services_billed_here"] == 1

    # a second order to the same site and payer reuses its service account
    again = run(client, "INT-07", party_id=t["tata"], offering_name="Fiber 900", service_account_party_id=t["office"])
    assert again["status"] == "executed", again
    db = client.TestSessionLocal()
    try:
        assert db.get(Order, again["result"]["order_id"]).service_account_id == order.service_account_id
    finally:
        db.close()


def test_wrong_picks_are_refused(client):
    t = _tata(client)
    other = run(client, "INT-41", name="Other Co", email="ops@other.example")["result"]["party_id"]
    for picks, why in (({"billing_account_party_id": t["office"]}, "not a billing account"),
                       ({"service_account_party_id": t["bill"]}, "not a service account"),
                       ({"service_account_party_id": other}, "not a service account"),
                       ({"billing_account_party_id": t["bill"], "billing_profile_id": 99999}, "does not belong")):
        out = run(client, "INT-07", party_id=t["tata"], offering_name="Fiber 900", **picks)
        assert out["status"] == "failed" and why in str(out), (picks, out)
    # a blocked payer stops the sale
    run(client, "INT-72", party_id=t["bill"], good_standing=False, reason="Fraud review")
    out = run(client, "INT-07", party_id=t["tata"], offering_name="Fiber 900", billing_account_party_id=t["bill"])
    assert out["status"] == "failed" and "blocked" in str(out), out


def test_a_flat_customer_orders_as_before(client):
    _launch(client)
    plain = run(client, "INT-41", name="Plain Co", email="ops@plain.example")["result"]["party_id"]
    form = client.post("/api/intents/prepare", json={"intent_type": "INT-07", "entities": {"party_id": plain, "offering_name": "Fiber 900"}}).json()
    fields = {f["key"]: f for f in form["fields"]}
    assert fields["service_account_party_id"]["value"] in (None, "") and fields["billing_account_party_id"]["value"] in (None, "")
    assert [o["value"] for o in fields["billing_account_party_id"]["options"]] == [str(plain)]
    out = run(client, "INT-07", party_id=plain, offering_name="Fiber 900")
    assert out["status"] == "executed", out
    db = client.TestSessionLocal()
    try:
        order = db.get(Order, out["result"]["order_id"])
        sa = db.get(ServiceAccount, order.service_account_id)
        assert sa.name == "Fiber 900 Service" and db.get(BillingAccount, sa.billing_account_id).party_id == plain
        assert order.billing_profile_id is None
        assert [o.id for o in comm_service.live_orders(db, 1, plain)] == [order.id]
        assert db.query(Asset).filter(Asset.service_account_id == sa.id).count() == 1
    finally:
        db.close()
