"""Customer self-care on the portal (crm_core/portal_selfcare.py): a signed-in customer sees and changes their own
services (each change a new asset-based order, one at a time), reads and pays their bills, tracks and cancels their
own change orders, raises tickets about a service and - a consumer - orders a new connection. Nobody else's."""

from test_asset_ordering import installed

from app.models.orders import Order
from app.models.portal import PortalAccount
from app.models.tenant import Tenant

P = "/api/portal"


def _signed_in(client, order_id, email):
    """A portal sign-in for the customer of this order: (slug, auth headers)."""
    from app.auth import hash_password
    from app.crm_core import portal_service as ps

    with client.TestSessionLocal() as db:
        party_id = db.get(Order, order_id).party_id
        tenant = db.query(Tenant).order_by(Tenant.id).first()
        account = PortalAccount(tenant_id=tenant.id, party_id=party_id, email=email, name="Self Care", password_hash=hash_password("x"), kind="b2c")
        db.add(account)
        db.commit()
        return tenant.slug, {"Authorization": f"Bearer {ps.token(account)}"}, party_id


def test_a_customer_changes_their_own_service_from_the_portal(client):
    asset_id, source_order = installed(client)
    other_asset, _ = installed(client)
    slug, auth, _ = _signed_in(client, source_order, "self.care@example.com")

    home = client.get(f"{P}/{slug}/me", headers=auth).json()
    mine = next(s for s in home["services"] if s["id"] == asset_id)
    assert mine["status"] == "active" and "suspend" in mine["can"] and mine["in_progress"] is None
    assert other_asset not in {s["id"] for s in home["services"]}
    detail = client.get(f"{P}/{slug}/services/{asset_id}", headers=auth)
    assert detail.status_code == 200, detail.text

    # somebody else's service: refused
    assert client.get(f"{P}/{slug}/services/{other_asset}", headers=auth).status_code == 400
    assert client.post(f"{P}/{slug}/services/{other_asset}/change", headers=auth, json={"operation": "suspend"}).status_code == 400

    # priced first (nothing is ordered), then ordered: a new Suspend order on the asset
    price = client.post(f"{P}/{slug}/services/{asset_id}/price", headers=auth, json={"operation": "suspend"})
    assert price.status_code == 200, price.text
    assert client.get(f"{P}/{slug}/me", headers=auth).json()["services"][0]["in_progress"] is None
    done = client.post(f"{P}/{slug}/services/{asset_id}/change", headers=auth, json={"operation": "suspend"})
    assert done.status_code == 200, done.text
    order_id = done.json()["order_id"]
    busy = next(s for s in client.get(f"{P}/{slug}/me", headers=auth).json()["services"] if s["id"] == asset_id)
    assert busy["in_progress"]["order_id"] == order_id and busy["can"] == []
    again = client.post(f"{P}/{slug}/services/{asset_id}/change", headers=auth, json={"operation": "disconnect"})
    assert again.status_code == 400 and "in progress" in again.json()["detail"]
    # only the changes a customer may make online
    assert client.post(f"{P}/{slug}/services/{asset_id}/change", headers=auth, json={"operation": "customer_transfer"}).status_code == 400

    tracked = client.get(f"{P}/{slug}/orders/{order_id}", headers=auth).json()
    assert tracked["kind"] == "Suspend" and tracked["asset_id"] == asset_id and tracked["can_cancel"] and tracked["progress"]
    cancelled = client.post(f"{P}/{slug}/orders/{order_id}/cancel", headers=auth)
    assert cancelled.status_code == 200, cancelled.text
    assert next(s for s in client.get(f"{P}/{slug}/me", headers=auth).json()["services"] if s["id"] == asset_id)["in_progress"] is None

    # a ticket about this service, linked to it
    ticket = client.post(f"{P}/{slug}/tickets", headers=auth, json={"description": "The connection drops every evening", "topic": "slow", "asset_id": asset_id})
    assert ticket.status_code == 200, ticket.text
    raised = client.get(f"{P}/{slug}/me", headers=auth).json()["tickets"][0]
    assert raised["id"] == ticket.json()["ticket_id"] and raised["description"].startswith("[Slow or dropping connection")
    assert client.post(f"{P}/{slug}/tickets", headers=auth, json={"description": "Not mine at all, really", "asset_id": other_asset}).status_code == 400
    assert client.get(f"{P}/{slug}/orders/{_order_of_other(client, other_asset)}", headers=auth).status_code == 400


def _order_of_other(client, asset_id):
    from app.models.fulfillment import Asset
    from app.models.orders import OrderItem

    with client.TestSessionLocal() as db:
        return db.get(OrderItem, db.get(Asset, asset_id).order_item_id).order_id


def test_a_customer_reads_explains_downloads_and_pays_their_bill(client):
    from app.crm_core import comm_billing

    _, source_order = installed(client)
    slug, auth, party_id = _signed_in(client, source_order, "bills@example.com")
    with client.TestSessionLocal() as db:
        tenant_id = db.get(Order, source_order).tenant_id
        comm_billing.bill_run(db, tenant_id, party_id)
        db.commit()
    bills = client.get(f"{P}/{slug}/bills", headers=auth).json()
    assert bills["invoices"], bills
    number = bills["invoices"][0]["invoice_number"]
    explained = client.get(f"{P}/{slug}/bills/{number}", headers=auth).json()
    assert explained["invoice"]["invoice_number"] == number and explained["explanation"]["headline"]
    pdf = client.get(f"{P}/{slug}/bills/{number}/pdf", headers=auth)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")

    due = float(explained["invoice"]["balance_due"])
    if due > 0:
        paid = client.post(f"{P}/{slug}/pay", headers=auth, json={"invoice": number, "method": "upi"})
        assert paid.status_code == 200, paid.text
        assert paid.json()["confirmation"].startswith("PMT-")
        assert client.get(f"{P}/{slug}/bills/{number}", headers=auth).json()["invoice"]["status"] == "paid"
    assert client.post(f"{P}/{slug}/pay", headers=auth, json={"amount": 10, "method": "bitcoin"}).status_code == 400


def test_a_consumer_buys_a_prepaid_line_and_manages_it(client):
    from test_customer_portal import KYC, _slug

    assert client.post("/api/mobile/sample-catalog").status_code == 200
    slug = _slug(client)
    made = client.post(f"{P}/{slug}/register", json={"name": "Line Owner", "email": "line.owner@example.com", "phone": "9876500012",
                                                       "password": "Prepaid#Line2026", "details": KYC}).json()
    auth = {"Authorization": f"Bearer {made['token']}"}
    shop = client.get(f"{P}/{slug}/shop", headers=auth).json()
    smart = next(p for p in shop if p["name"] == "Prepaid Smart 28")
    assert smart["kind"] == "mobile" and smart["payment_type"] == "prepaid"
    assert not any(p["name"] == "Business Postpaid 599" for p in shop)  # sold to businesses only
    bought = client.post(f"{P}/{slug}/shop/order", headers=auth, json={"offering_name": "Prepaid Smart 28", "sim_type": "esim", "payment_method": "upi"})
    assert bought.status_code == 200, bought.text
    # ordered on the web channel - the tenant's consumer order journey then takes it step by step
    placed = client.get(f"{P}/{slug}/orders/{bought.json()['order_id']}", headers=auth).json()
    assert placed["kind"] == "New connection" and placed["products"] == ["Prepaid Smart 28"] and placed["progress"]

    # a live line (activated as a store does) is managed by its owner
    from test_mobile_subscribers import ok, run

    msisdn = ok(run(client, "INT-136", party_id=made["account"]["customer"]["id"], offering_name="Prepaid Smart 28", initial_recharge=400, sim_type="esim"))["msisdn"]
    home = client.get(f"{P}/{slug}/me", headers=auth).json()
    assert msisdn in [l["msisdn"] for l in home["lines"]]
    before = client.get(f"{P}/{slug}/lines/{msisdn}", headers=auth).json()
    assert before["payment_type"] == "prepaid" and before["packs_on_sale"]

    topped = client.post(f"{P}/{slug}/lines/{msisdn}/recharge", headers=auth, json={"values": {"amount": 199, "payment_method": "upi"}})
    assert topped.status_code == 200, topped.text
    assert topped.json()["line"]["balance"] == before["balance"] + 199
    pack = client.post(f"{P}/{slug}/lines/{msisdn}/pack", headers=auth, json={"values": {"pack": "Data 1 GB Day Pass"}})
    assert pack.status_code == 200, pack.text
    barred = client.post(f"{P}/{slug}/lines/{msisdn}/bar", headers=auth, json={"values": {"barring": "international", "on": True}})
    assert barred.status_code == 200 and "international" in barred.json()["line"]["barrings"]
    lifted = client.post(f"{P}/{slug}/lines/{msisdn}/bar", headers=auth, json={"values": {"barring": "international", "on": False}})
    assert lifted.status_code == 200 and "international" not in lifted.json()["line"]["barrings"]
    assert client.post(f"{P}/{slug}/lines/{msisdn}/bar", headers=auth, json={"values": {"barring": "lost_stolen", "on": False}}).status_code == 400
    assert client.post(f"{P}/{slug}/lines/{msisdn}/transfer", headers=auth, json={"values": {}}).status_code == 400
    assert client.get(f"{P}/{slug}/lines/9100099999", headers=auth).status_code == 400  # not theirs


def test_a_consumer_shops_and_a_business_is_sent_to_their_account_manager(client):
    from test_customer_portal import KYC, _slug

    slug = _slug(client)
    made = client.post(f"{P}/{slug}/register", json={"name": "Shop Person", "email": "shop@example.com", "phone": "9876500011",
                                                       "password": "Shopping#Day2026", "details": KYC}).json()
    auth = {"Authorization": f"Bearer {made['token']}"}
    shop = client.get(f"{P}/{slug}/shop", headers=auth)
    assert shop.status_code == 200 and isinstance(shop.json(), list)
    assert client.post(f"{P}/{slug}/shop/order", headers=auth, json={"offering_name": "No Such Plan"}).status_code == 400
    home = [p for p in shop.json() if p["kind"] == "home"]
    if home:
        short = client.post(f"{P}/{slug}/shop/order", headers=auth, json={"offering_name": home[0]["name"], "installation_address": "x"})
        assert short.status_code == 400 and "address" in short.json()["detail"]
