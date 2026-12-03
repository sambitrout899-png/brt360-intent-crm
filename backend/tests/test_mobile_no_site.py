"""A mobile product (plan, pack, add-on, roaming) installs nothing: from the prospect to service activation no
installation / site address is asked or carried, and the installation details of the prospect and lead pages are
left off. A product that is installed keeps them."""

from app.crm_core import comm_mobile, feasibility_service
from tests.test_b2c_direct_order import _setup


def _prepare(client, code, **entities):
    return client.post("/api/intents/prepare", json={"intent_type": code, "entities": entities}).json()


def _keys(form):
    return {f["key"] for f in form["fields"]}


def test_a_mobile_prospect_is_asked_no_installation_address(client):
    _setup(client)
    assert client.post("/api/mobile/sample-catalog").status_code == 200
    mobile = _prepare(client, "INT-15", segment="B2C", name="Asha", products=["Postpaid 399"], installation_address="2 Hill Road")
    assert "installation_address" not in _keys(mobile) and "installation_address" not in mobile["values"]
    assert "installation_address" in mobile["left_off"]
    details = next(f for f in mobile["fields"] if f["key"] == "details")
    assert {"dwelling_type", "occupancy", "preferred_install_date"} <= set(details["hide_keys"])

    fixed = _prepare(client, "INT-15", segment="B2C", name="Asha", products=["Home Fiber 100"])
    assert "installation_address" in _keys(fixed) and not fixed["left_off"]
    assert not next(f for f in fixed["fields"] if f["key"] == "details").get("hide_keys")
    # one installed product among mobile ones: the address is asked
    both = _prepare(client, "INT-15", segment="B2C", name="Asha", products=["Postpaid 399", "Home Fiber 100"])
    assert "installation_address" in _keys(both)

    order = _prepare(client, "INT-104", products=["Postpaid 399"])
    assert "installation_address" not in _keys(order)


def test_mobile_needs_no_site_check(client):
    _setup(client)
    assert client.post("/api/mobile/sample-catalog").status_code == 200
    db = client.TestSessionLocal()
    try:
        assert comm_mobile.site_free(db, 1, ["Postpaid 399"])
        assert not comm_mobile.site_free(db, 1, ["Home Fiber 100"]) and not comm_mobile.site_free(db, 1, [])
        assert not comm_mobile.site_free(db, 1, ["Postpaid 399", "Home Fiber 100"])
        done = feasibility_service.run_assessment(db, 1, None, "", site_free=True)
        assert done.outcome.value == "passed" and done.resolved_at is not None
        db.rollback()
    finally:
        db.close()
