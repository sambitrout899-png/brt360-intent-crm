"""Home dashboards by role: customer service lands on tickets, SLAs and outages, finance on billing and collections,
the field on jobs and fallout, IT on intents and integrations - not on the sales dashboard. The role can name it
(Admin -> Roles -> Home dashboard), else the role / position / department name decides, else the pages."""

import datetime as dt

from test_sales_to_order import _account, _tenant_id, _user, run

from app.models.comms import CmInvoice, CmPayment
from app.models.csr import CsrInteraction
from app.timeutils import utcnow


def _as(user_id):
    return {"X-Test-User-Id": str(user_id)}


def _role(client, name, pages, dashboard=""):
    resp = client.post("/api/admin/roles", json={"name": name, "pages": pages, "dashboard": dashboard})
    assert resp.status_code == 201, resp.text
    assert resp.json()["dashboard"] == dashboard
    return resp.json()["id"]


def _give(client, user, role_ids=(), position_ids=()):
    resp = client.put(f"/api/admin/users/{user}/access", json={"role_ids": list(role_ids), "position_ids": list(position_ids)})
    assert resp.status_code == 200, resp.text


def _home(client, user=None):
    resp = client.get("/api/analytics/home", headers=_as(user) if user else {})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _kpis(board):
    return {k["key"]: k for k in board["kpis"]}


def test_each_desk_lands_on_its_own_dashboard(client):
    csr = _user(client, "agent@care.test")
    _give(client, csr, [_role(client, "Customer Service Agent", ["dashboard", "csr", "tickets", "customer"])])
    home = _home(client, csr)
    assert home["default"] == "service" and "Customer Service Agent" in home["why"]
    assert [d["key"] for d in home["available"]] == ["service"]  # no pipeline, orders or admin pages: not the sales one
    assert client.get("/api/analytics/home/sales", headers=_as(csr)).status_code == 403
    assert client.get("/api/dashboard/insights", headers=_as(csr)).status_code == 403  # nor the sales dashboard's own API

    # a service role that also has sales pages still gets only the service dashboard
    care = _user(client, "lead@care.test")
    _give(client, care, [_role(client, "Customer Care Lead", ["dashboard", "tickets", "pipeline", "orders", "audit"])])
    assert [d["key"] for d in _home(client, care)["available"]] == ["service"]

    # no role at all (the open default pages): the position decides, and only that one
    desk = client.post("/api/admin/positions", json={"name": "Customer Service Executive", "data_scope": "org"}).json()["id"]
    bare = _user(client, "bare@care.test")
    _give(client, bare, [], [desk])
    home = _home(client, bare)
    assert home["default"] == "service" and [d["key"] for d in home["available"]] == ["service"] and home["user_id"] == bare
    assert client.get("/api/dashboard/insights", headers=_as(bare)).status_code == 403

    # the role names it, whatever it is called
    fin = _user(client, "team@ar.test")
    _give(client, fin, [_role(client, "Team A", ["dashboard", "orders", "customer"], dashboard="finance")])
    home = _home(client, fin)
    assert home["default"] == "finance" and "set on your role" in home["why"]
    assert [d["key"] for d in home["available"]] == ["finance"]  # its Orders & Billing page doesn't add another desk

    # no role says it: the position does
    pos = client.post("/api/admin/positions", json={"name": "Installer Engineer - North", "data_scope": "org"}).json()["id"]
    eng = _user(client, "eng@field.test")
    _give(client, eng, [_role(client, "Crew", ["dashboard", "field"])], [pos])
    assert _home(client, eng)["default"] == "field"

    # or the department
    dept = client.post("/api/admin/departments", json={"name": "Information Technology"}).json()["id"]
    pos = client.post("/api/admin/positions", json={"name": "Analyst", "department_id": dept, "data_scope": "org"}).json()["id"]
    tech = _user(client, "ops@it.test")
    _give(client, tech, [_role(client, "Analysts", ["dashboard", "audit"])], [pos])
    home = _home(client, tech)
    assert home["default"] == "it" and "department" in home["why"]

    # sales keeps the sales dashboard; an administrator may open every one
    rep = _user(client, "rep@sales.test")
    _give(client, rep, [_role(client, "Sales Executive", ["dashboard", "pipeline", "customer"])])
    assert _home(client, rep)["default"] == "sales"
    admin = _home(client)
    assert admin["default"] == "sales" and [d["key"] for d in admin["available"]] == ["sales", "service", "field", "finance", "it"]

    # a bad dashboard name is refused
    assert client.post("/api/admin/roles", json={"name": "X", "pages": [], "dashboard": "nope"}).status_code == 400


def test_the_service_dashboard_reads_tickets_contacts_and_outages(client):
    party = _account(client, "CareCo")
    done = run(client, "INT-10", description="CareCo's internet has been down since morning", company_name="CareCo")
    assert done["status"] == "executed", done["rationale"]
    outage = run(client, "INT-176", title="Fibre cut on MG Road", region="Bengaluru", service_types="broadband")
    db = client.TestSessionLocal()
    try:
        tenant = _tenant_id(client)
        now = utcnow()
        db.add_all([CsrInteraction(tenant_id=tenant, party_id=party, channel="phone", reason="technical", status="closed", wrap_code="resolved", started_at=now),
                    CsrInteraction(tenant_id=tenant, party_id=party, channel="chat", reason="billing", status="closed", wrap_code="callback", started_at=now)])
        db.commit()
    finally:
        db.close()

    board = client.get("/api/analytics/home/service?days=30").json()
    assert board["kind"] == "service" and board["title"] == "Customer service"
    k = _kpis(board)
    assert k["open_tickets"]["value"] >= 1 and k["contacts"]["value"] == 2 and k["fcr"]["value"] == 50.0
    if outage.get("status") == "executed":
        assert k["outages"]["value"] >= 1
    assert {c["title"] for c in board["charts"]} >= {"Tickets opened and resolved", "Why customers get in touch"}
    trend = board["charts"][0]
    assert sum(p["opened"] for p in trend["points"]) >= 1
    titles = {a["title"] for a in board["attention"]}
    assert "Customers waiting for a call back" in titles
    assert any(a["code"] == "INT-10" for a in board["actions"]) and board["insights"]


def test_the_finance_dashboard_reads_bills_payments_and_ageing(client):
    party = _account(client, "OwesCo")
    db = client.TestSessionLocal()
    try:
        tenant = _tenant_id(client)
        today = dt.date.today()
        db.add_all([
            CmInvoice(tenant_id=tenant, party_id=party, invoice_number="INV-1", period_start=today - dt.timedelta(days=70), period_end=today - dt.timedelta(days=40),
                      issue_date=today - dt.timedelta(days=40), due_date=today - dt.timedelta(days=35), total=1000.0, status="overdue"),
            CmInvoice(tenant_id=tenant, party_id=party, invoice_number="INV-2", period_start=today - dt.timedelta(days=30), period_end=today,
                      issue_date=today - dt.timedelta(days=2), due_date=today + dt.timedelta(days=13), total=1000.0, recurring=900.0, taxes=100.0, paid=400.0,
                      status="partially_paid"),
            CmPayment(tenant_id=tenant, party_id=party, amount=400.0, method="eft", status="posted", received_at=utcnow()),
        ])
        db.commit()
    finally:
        db.close()
    board = client.get("/api/analytics/home/finance?days=30").json()
    k = _kpis(board)
    assert k["billed"]["value"] == 1000.0 and k["collected"]["value"] == 400.0 and k["collection_rate"]["value"] == 40.0
    assert k["outstanding"]["value"] == 1600.0 and k["overdue"]["value"] == 1000.0
    ageing = next(c for c in board["charts"] if c["title"] == "Receivables by age")
    assert {i["name"]: i["value"] for i in ageing["items"]} == {"Not yet due": 600.0, "31–60 days": 1000.0}
    late = next(a for a in board["attention"] if a["title"] == "Bills overdue more than 30 days")
    assert late["records"][0]["id"] == party and late["entity_type"] == "party"
    assert board["table"]["rows"][0]["cells"][:3] == ["OwesCo", 1600.0, 1000.0]


def test_the_field_and_it_dashboards_build(client):
    run(client, "INT-04", company_name="Busy Co", source="referral", region="North")
    for kind in ("field", "it", "sales"):
        resp = client.get(f"/api/analytics/home/{kind}?days=7")
        assert resp.status_code == 200, resp.text
        assert resp.json()["kind"] == kind and resp.json()["kpis"]
    it = _kpis(client.get("/api/analytics/home/it").json())
    assert it["intents"]["value"] >= 1 and it["users"]["hint"].startswith("of ")
    assert client.get("/api/analytics/home/nope").status_code == 404
