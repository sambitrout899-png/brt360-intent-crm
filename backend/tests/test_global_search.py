"""One search box across the application: words, phrases, -exclusions, type:, status:, field:value, #id, created:,
amount:, and only the kinds whose page the user may open (within their data visibility)."""

from test_sales_to_order import _account, _tenant_id, _user, run

from app.analytics.search import parse
from app.models.mobile import MbLine


def _search(client, q, user=None, **params):
    resp = client.get("/api/analytics/search", params={"q": q, **params}, headers={"X-Test-User-Id": str(user)} if user else {})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _group(body, kind):
    return next((g for g in body["groups"] if g["kind"] == kind), None)


def test_the_query_language_is_understood():
    p = parse('acme "fibre cut" -cancelled type:orders,ticket status:open|diagnosing region:north #42 created:7d amount:>1000')
    assert p.words == ["acme"] and p.phrases == ["fibre cut"] and p.exclude == ["cancelled"]
    assert p.kinds == ["order", "ticket"] and ("status", ["open", "diagnosing"], False) in p.filters and ("region", ["north"], False) in p.filters
    assert p.ids == [42] and p.created and p.created[0] is not None and p.amount == (">", 1000.0, None)
    assert parse("created:2026-11-01..2026-11-20").created[1].day == 21  # the end day is included
    assert parse('broken "unclosed').words  # an unclosed quote doesn't fail
    assert parse("type:nonsense").notes


def test_search_finds_records_across_kinds(client):
    party = _account(client, "Searchco")
    ticket = run(client, "INT-10", description="Searchco fibre link flapping since noon", company_name="Searchco")
    assert ticket["status"] == "executed", ticket["rationale"]
    db = client.TestSessionLocal()
    try:
        db.add(MbLine(tenant_id=_tenant_id(client), party_id=party, msisdn="9876501234", plan="Unlimited 599", status="active", payment_type="prepaid"))
        db.commit()
    finally:
        db.close()

    body = _search(client, "searchco")
    customers = _group(body, "party")
    assert customers and customers["items"][0]["title"] == "Searchco" and customers["items"][0]["entity_type"] == "party"
    assert _group(body, "ticket") and _group(body, "line")  # the ticket and the line belong to Searchco
    assert body["groups"][0]["kind"] == "party"  # the exact name ranks first

    # a phrase, a field and an exclusion
    assert _group(_search(client, '"link flapping"'), "ticket")
    assert not _group(_search(client, "searchco -flapping type:ticket"), "ticket")
    lines = _search(client, "number:98765 type:line")
    assert [g["kind"] for g in lines["groups"]] == ["line"] and lines["groups"][0]["items"][0]["title"] == "9876501234"
    assert _search(client, "plan:unlimited status:active")["groups"][0]["facets"][0]["value"] == "active"
    assert _search(client, f"#{party} type:customer")["groups"][0]["items"][0]["id"] == party
    assert _group(_search(client, "searchco created:1d"), "party")
    assert not _search(client, "searchco created:>2999-01-01")["groups"]
    assert "no record kind has a 'colour' field" in _search(client, "colour:red")["notes"]
    assert _search(client, "")["groups"] == [] and _search(client, "")["kinds"]


def test_search_only_covers_the_pages_a_user_has(client):
    _account(client, "Hiddenco")
    role = client.post("/api/admin/roles", json={"name": "Catalog only", "pages": ["dashboard", "catalog"]}).json()["id"]
    user = _user(client, "cat@search.test")
    assert client.put(f"/api/admin/users/{user}/access", json={"role_ids": [role], "position_ids": []}).status_code == 200
    body = _search(client, "hiddenco", user=user)
    assert body["groups"] == []
    assert {k["key"] for k in body["kinds"]} == {"product"}
