"""Product Modeller - the 'Business Broadband 200 Mbps' report: an attribute rule compared speeds without their
units ('1 Gbps' read as 1), so 200-500 Mbps were crossed out and 1 Gbps wasn't; band price notes ('100-200: +10%')
never applied; the Rules count left attribute rules out; the model check said nothing about any of it."""

from app.crm_core import configurator, product_config_service as pc

SPEEDS = ["100 Mbps", "200 Mbps", "300 Mbps", "400 Mbps", "500 Mbps", "1 Gbps"]
NAME = "Business Broadband 200 Mbps"


def _product(client, rule=True):
    client.post("/api/intents", json={"text": f"Launch a new bundle. name: {NAME}, composition: Fiber500, segment: B2B, channel: B2B, price: 3999, discount: 0"})
    db = client.TestSessionLocal()
    try:
        from app.models.tenant import Tenant

        tid = db.query(Tenant).first().id
        ops = [
            {"op": "upsert_attribute", "name": "Download Speed", "kind": "pricing", "data_type": "enum", "values": SPEEDS, "required": True,
             "price_impacts": [{"value": "100-200", "type": "percent", "amount": 10}, {"value": "201-300", "type": "percent", "amount": 15},
                               {"value": "301-500", "type": "percent", "amount": 20}]},
            {"op": "upsert_attribute", "name": "Upload Speed", "kind": "pricing", "data_type": "enum", "values": SPEEDS},
            {"op": "upsert_attribute", "name": "Contract", "kind": "pricing", "data_type": "enum", "values": ["12 months", "24 months", "36 months"],
             "default": "12 months"},
            {"op": "upsert_attribute", "name": "Static IP", "kind": "pricing", "data_type": "enum", "values": ["None", "8", "16"], "default": "None"},
            {"op": "upsert_attribute", "name": "SLA", "kind": "pricing", "data_type": "enum", "values": ["99.5%", "99.9%"], "default": "99.5%"},
        ]
        if rule:  # the hidden rule: above 100 Mbps the contract must be 60 months - which the product doesn't offer
            ops.append({"op": "add_rule", "if_attribute": "Download Speed", "operator": "gt", "if_value": "100 Mbps",
                        "then_attribute": "Contract", "effect": "requires", "then_value": "60 months"})
        pc.apply_design(db, tid, NAME, ops)
        db.commit()
        return tid
    finally:
        db.close()


def _states(client):
    out = client.post(f"/api/configurator/{NAME}/session", json={"picks": {}, "workspace": True})
    assert out.status_code == 200, out.text
    var = next(v for v in out.json()["variables"] if v["name"] == "Download Speed")
    return {v["value"]: v for v in var["values"] if v["value"]}


def test_more_and_less_than_compare_speeds_with_their_units():
    assert pc.magnitude("1 Gbps") > pc.magnitude("500 Mbps") > pc.magnitude("100 Mbps")
    assert pc._compare("gt", "1 Gbps", "100 Mbps") and not pc._compare("gt", "100 Mbps", "100 Mbps")
    assert pc._compare("lt", "512 kbps", "1 Mbps") and pc._compare("gte", "200", "100 Mbps", "Mbps")


def test_a_rule_above_100_mbps_rules_out_every_faster_speed_including_1_gbps(client):
    _product(client)
    states = _states(client)
    assert states["100 Mbps"]["state"] != "excluded"
    for speed in ("200 Mbps", "300 Mbps", "500 Mbps", "1 Gbps"):  # 1 Gbps too - it is more than 100 Mbps
        assert states[speed]["state"] == "excluded", (speed, states[speed])
    assert "Contract" in (states["200 Mbps"].get("reason") or "") or states["200 Mbps"].get("reason")


def test_band_price_notes_apply_to_the_speeds_inside_them(client):
    tid = _product(client, rule=False)
    db = client.TestSessionLocal()
    try:
        design = pc.schema(db, tid, NAME, workspace=True)
        priced = {s: pc.price(3999, design, {"Download Speed": s})[0] for s in SPEEDS}
    finally:
        db.close()
    assert priced["100 Mbps"] == priced["200 Mbps"] == round(3999 * 1.10, 2)
    assert priced["300 Mbps"] == round(3999 * 1.15, 2)
    assert priced["400 Mbps"] == priced["500 Mbps"] == round(3999 * 1.20, 2)
    assert priced["1 Gbps"] == 3999  # in no band
    assert pc.impact_applies("301+", "1 Gbps", options=SPEEDS) and pc.impact_applies("up to 100 Mbps", "100 Mbps")
    assert not pc.impact_applies(">500", "500 Mbps") and pc.impact_applies("200 Mbps", "200 Mbps")


def test_the_model_check_and_the_rule_count_tell_what_is_wrong(client):
    tid = _product(client)
    db = client.TestSessionLocal()
    try:
        findings = [f["text"] for f in configurator.lint(pc.schema(db, tid, NAME, workspace=True))]
    finally:
        db.close()
    assert any("1 Gbps is in no price band" in f for f in findings), findings
    assert any("The name says 200 Mbps" in f for f in findings), findings
    assert any("Download Speed = 200 Mbps can never be chosen" in f for f in findings), findings
    listed = next(p for p in client.get("/api/admin/product-model").json() if p["name"] == NAME)
    assert listed["rules"] >= 1 and listed["attribute_rules"] == 1
    tree = client.get(f"/api/admin/product-model/{NAME}").json()
    assert len(tree["attribute_rules"]) == 1 and tree["attribute_rules"][0]["id"]
