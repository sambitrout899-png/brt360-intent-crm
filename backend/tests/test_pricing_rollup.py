"""The price roll-up (product_config_service.price) and the Product Modeller's price sheet.

Built like the 5G home broadband model that showed the anomalies: base 1,300; a router (999 one-time), a data SIM (250);
a Speed Tier list; an optional Data Top-up Pack (0-5) whose Top-up Size is priced. Before: a hidden "per unit" price on
the Speed Tier list charged 100 x 499 for "Up to 100 Mbps", the Top-up Size was charged with the pack left out, and a
child product with a price but no charge type was never charged."""

from app.crm_core import product_config_service as pc
from app.crm_core import product_model_service as pm
from app.models.product_config import AttributePriceImpact, OfferingAttribute

P = "5G Home Test"
A = f"/api/admin/product-model/{P.replace(' ', '%20')}"


def _build(client):
    assert client.post("/api/admin/product-model", json={"name": P, "segment": "B2C", "price": 1300}).status_code == 200
    for c in ({"name": "5G Home Router", "min_qty": 1, "max_qty": 1, "default_qty": 1, "charge_type": "one_time", "price": 999},
              {"name": "Data SIM", "min_qty": 1, "max_qty": 1, "default_qty": 1, "price": 250},  # no charge type said
              {"name": "Data Top-up Pack", "min_qty": 0, "max_qty": 5, "default_qty": 0, "charge_type": "recurring", "price": 100}):
        assert client.post(f"{A}/components", json=c).status_code == 200, c
    speed = {"name": "Speed Tier", "affects_price": True, "required": True, "values": ["Up to 100 Mbps", "Up to 300 Mbps", "Up to 500 Mbps"],
             "default": "Up to 100 Mbps", "price_impacts": [{"value": "Up to 300 Mbps", "type": "flat", "amount": 300},
                                                            {"value": "Up to 500 Mbps", "type": "flat", "amount": 600}]}
    size = {"name": "Top-up Size", "component": "Data Top-up Pack", "affects_price": True, "values": ["50 GB", "100 GB"], "default": "50 GB",
            "price_impacts": [{"value": "50 GB", "type": "flat", "amount": 49}, {"value": "100 GB", "type": "percent", "amount": 50}]}
    for a in (speed, size):
        r = client.post(f"{A}/attributes", json=a)
        assert r.status_code == 200, r.text
    db = client.TestSessionLocal()
    try:  # the hidden stale "per unit" price the old attribute cards left on a list
        row = next(r for r in db.query(OfferingAttribute).filter(OfferingAttribute.offering_name == P) if r.definition.name == "Speed Tier")
        db.add(AttributePriceImpact(offering_attribute_id=row.id, value="*", impact_type="per_unit", amount=499))
        db.commit()
    finally:
        db.close()


def _price(client, picks):
    db = client.TestSessionLocal()
    try:
        return pc.configure(db, 1, P, picks, {}, 1300.0)
    finally:
        db.close()


def test_the_roll_up_is_base_plus_what_is_on_the_configuration(client):
    _build(client)
    plain = _price(client, {})
    # 1300 base + 250 SIM (no charge type said = monthly, never dropped); the router once; the hidden 499 per unit not applied
    assert plain["configured"] == 1550 and plain["one_time"] == 999, plain["lines"]
    assert not any("Top-up" in l["label"] for l in plain["lines"]), "the pack isn't chosen - nothing of it is charged"

    two = _price(client, {"Data Top-up Pack": "2", "Top-up Size": "100 GB", "Speed Tier": "Up to 300 Mbps"})
    by = {l["label"]: l for l in two["lines"]}
    assert by["Data Top-up Pack x 2"]["amount"] == 200
    assert by["Top-up Size: 100 GB x 2"]["amount"] == 100  # 50% of the pack's 100, once per pack
    assert by["Speed Tier: Up to 300 Mbps"]["amount"] == 300
    assert two["configured"] == 1300 + 250 + 200 + 100 + 300 and two["one_time"] == 999


def test_one_time_option_prices_and_the_text_forms(client):
    _build(client)
    assert pm.parse_impacts("Up to 300 Mbps: +499 per month") == [{"value": "Up to 300 Mbps", "type": "flat", "amount": 499.0, "charge": "recurring"}]
    assert pm.parse_impacts("Installation: +1,500 one-time")[0]["charge"] == "one_time"
    assert pm.parse_impacts("*: 2 each")[0]["type"] == "per_unit"
    r = client.put(f"{A}/price-sheet", json={"attributes": [{"name": "Speed Tier", "impacts": [
        {"value": "Up to 500 Mbps", "type": "flat", "amount": 600}, {"value": "Up to 300 Mbps", "type": "flat", "amount": 2000, "charge": "one_time"}]}]})
    assert r.status_code == 200, r.text
    done = _price(client, {"Speed Tier": "Up to 300 Mbps"})
    assert done["configured"] == 1550 and done["one_time"] == 999 + 2000
    # a per-unit price can't go on a list again
    bad = client.post(f"{A}/attributes", json={"name": "Speed Tier", "affects_price": True, "values": ["Up to 100 Mbps"],
                                              "price_impacts": [{"value": "*", "type": "per_unit", "amount": 5}]})
    assert bad.status_code == 400 and "option its own price" in bad.text


def test_the_price_sheet_finds_and_fixes_the_anomalies(client):
    _build(client)
    sheet = client.get(f"{A}/price-sheet").json()
    assert sheet["base"]["list_price"] == 1300 and sheet["example"]["ok"] and sheet["example"]["monthly"] == 1550
    stale = next(f for f in sheet["findings"] if "per unit on a list" in f["text"])
    assert stale["level"] == "error" and stale["fix"]
    unsaid = next(f for f in sheet["findings"] if f["text"].startswith("Data SIM"))
    for fix in (stale["fix"], unsaid["fix"]):
        assert client.put(f"{A}/price-sheet", json=fix).status_code == 200
    after = client.get(f"{A}/price-sheet").json()
    assert not [f for f in after["findings"] if f["level"] != "info"], after["findings"]
    speed = next(a for a in after["attributes"] if a["name"] == "Speed Tier")
    assert not any(i["type"] == "per_unit" for i in speed["impacts"]) and not speed["number"]
    assert next(c for c in after["components"] if c["name"] == "Data SIM")["charge_set"]
    tried = client.post(f"{A}/price-sheet/try", json={"picks": {"Data Top-up Pack": "1", "Top-up Size": "50 GB"}}).json()
    assert tried["monthly"] == 1550 + 100 + 49
