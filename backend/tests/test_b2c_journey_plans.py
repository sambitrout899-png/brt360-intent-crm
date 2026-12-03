"""Admin -> Order Management -> B2C order journey shows, per kind of service and payment, the fulfillment plan a
B2C order is fulfilled with and what it sends a technician for (fulfillment_engine.plans_for_segment)."""


def _journey(client):
    res = client.get("/api/admin/order-management/b2c-journey")
    assert res.status_code == 200, res.text
    return res.json()


def test_the_b2c_journey_lists_the_plan_for_each_kind_of_order(client):
    rows = {(r["service_type"], r["payment_type"]): r for r in _journey(client)["fulfilment"]}
    assert set(rows) == {(s, p) for s in ("fixed", "fixed_voip", "fixed_wireless", "mobile") for p in ("prepaid", "postpaid")}
    mobile = rows[("mobile", "prepaid")]["plan"]
    assert mobile and mobile["standard"] and mobile["visits"] == []  # mobile never sends a technician
    fixed = rows[("fixed", "postpaid")]["plan"]
    assert fixed and fixed["name"].startswith("B2C") and fixed["visits"][0].startswith("Installation")
    assert "acceptance" not in " ".join(fixed["visits"]).lower()  # a consumer signs no acceptance
    assert any("Voice" in v for v in rows[("fixed_voip", "prepaid")]["plan"]["visits"])


def test_a_switched_off_plan_shows_the_fallback(client):
    patterns = client.get("/api/admin/fulfillment/patterns").json()
    target = next(p for p in patterns if p.get("standard_key") == "b2c_fixed_postpaid")
    res = client.post(f"/api/admin/fulfillment/patterns/{target['id']}/deactivate")
    assert res.status_code == 200, res.text
    rows = {(r["service_type"], r["payment_type"]): r for r in _journey(client)["fulfilment"]}
    assert rows[("fixed", "postpaid")]["plan"] is None
    # saving a setting returns the same picture
    saved = client.put("/api/admin/order-management/b2c-journey", json={"auto_submit": False}).json()
    assert saved["settings"]["auto_submit"] is False and len(saved["fulfilment"]) == 8
