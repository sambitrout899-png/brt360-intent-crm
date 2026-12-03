"""Modify an installed asset, as a user does it from the asset (INT-107):
- the form starts from the installed configuration - its options and technical settings (access medium, technology ...)
  are never asked again, and the site is carried onto the change order;
- the form shows what changes (each parameter old -> new) and the price impact - an Upgrade when the monthly price goes
  up, a Downgrade when it goes down - and the change order is called that;
- a change of a commercial option (bandwidth) goes straight to fulfilment (the out-of-the-box change plan), which
  updates the asset; only a technical change of a consumer fixed line waits for Presales;
- the change order's lines follow the product hierarchy (a child product under its parent)."""

import json

from test_offering_order_intent import invoke
from test_post_order_scenarios import _asset, _installed

from app.models.abo import AssetChange
from app.models.fulfillment import Asset
from app.models.fulfillment_orders import FulfillmentOrder
from app.models.order_mgmt import OmLine, OmOrderDetail
from app.models.orders import Order


def _prepare(client, **entities):
    r = client.post("/api/intents/prepare", json={"intent_type": "INT-107", "entities": entities})
    assert r.status_code == 200, r.text
    return r.json()


def _with_technical(client, asset_id, site="12 MG Road, Bengaluru"):
    """The installed service as fulfilment left it: technical settings (access medium, technology) and its site on the
    order that installed it."""
    with client.TestSessionLocal() as db:
        asset = db.get(Asset, asset_id)
        data = json.loads(asset.instance_json)
        bandwidth = next(a for a in data["definition"]["attributes"] if a["name"] == "Bandwidth")
        for n, (name, values, value) in enumerate((("Access Medium", ["Fiber", "DSL"], "Fiber"), ("Technology", ["GPON", "XGS-PON"], "GPON"))):
            data["definition"]["attributes"].append({**bandwidth, "id": 9100 + n, "definition_id": 9100 + n, "name": name, "kind": "technical",
                                                     "affects_price": False, "affects_provisioning": True, "values": values,
                                                     "default": None, "required": True, "price_impacts": [], "unit": None})
            data["configuration"].setdefault("technical", {})[name] = value
        asset.instance_json = json.dumps(data)
        order_id = data["order_id"]
        detail = db.query(OmOrderDetail).filter(OmOrderDetail.order_id == order_id).first()
        if detail is None:
            detail = OmOrderDetail(tenant_id=asset.tenant_id, order_id=order_id, order_number=f"SO-{order_id:06d}")
            db.add(detail)
        detail.installation_address = site
        db.commit()


def test_the_modify_form_starts_from_the_installed_service_and_shows_the_upgrade(client):
    asset_id, _, _ = _installed(client)
    _with_technical(client, asset_id)
    form = _prepare(client, asset_id=asset_id, asset_operation="modify")
    assert form["values"]["pricing_attributes"]["Bandwidth"] == "100 Mbps"
    assert form["values"]["technical_attributes"] == {"Access Medium": "Fiber", "Technology": "GPON"}  # not asked again
    technical = next(f for f in form["fields"] if f["key"] == "technical_attributes")
    assert not technical["required"] and "as they are today" in technical["help"]
    assert form["change_preview"]["changes"] == [] and form["change_preview"]["direction"] == "none"

    up = _prepare(client, asset_id=asset_id, asset_operation="modify", pricing_attributes={"Bandwidth": "500 Mbps"})
    preview = up["change_preview"]
    assert preview["label"] == "Upgrade" and preview["direction"] == "upgrade", preview
    assert preview["changes"] == [{"name": "Bandwidth", "old": "100 Mbps", "new": "500 Mbps", "kind": "attribute"}]
    assert (preview["current_monthly"], preview["new_monthly"], preview["monthly_change"]) == (500, 700, 200)
    assert up["values"]["technical_attributes"] == {"Access Medium": "Fiber", "Technology": "GPON"}  # kept as installed
    with client.TestSessionLocal() as db:  # the preview placed nothing
        assert db.query(AssetChange).filter(AssetChange.asset_id == asset_id).count() == 0


def test_a_bandwidth_upgrade_goes_straight_to_fulfilment_and_a_downgrade_is_called_so(client):
    asset_id, _, _ = _installed(client)
    _with_technical(client, asset_id)
    up = invoke(client, "INT-107", asset_id=asset_id, asset_operation="modify", pricing_attributes={"Bandwidth": "500 Mbps"})
    assert up["status"] == "executed", up
    r = up["result"]
    assert r["operation_label"] == "Upgrade" and r["order_type"] == "Upgrade" and not r.get("presales"), r
    with client.TestSessionLocal() as db:
        order = db.get(Order, r["order_id"])
        assert order.status.value == "completed"  # fulfilled by the change plan - no manual confirmation
        com = db.query(FulfillmentOrder).filter(FulfillmentOrder.crm_order_id == order.id, FulfillmentOrder.layer == "COM").one()
        assert com.status == "completed"
        detail = db.query(OmOrderDetail).filter(OmOrderDetail.order_id == order.id).one()
        assert detail.installation_address == "12 MG Road, Bengaluru"  # the site comes with the change
    status, data, _ = _asset(client, asset_id)
    assert data["configuration"]["pricing"]["Bandwidth"] == "500 Mbps" and data["configuration"]["technical"]["Access Medium"] == "Fiber"
    assert data["site"] == "12 MG Road, Bengaluru"
    view = client.get(f"/api/orders/{r['order_id']}").json()
    assert view["order_action"] == "Upgrade"

    down = invoke(client, "INT-107", asset_id=asset_id, asset_operation="modify", pricing_attributes={"Bandwidth": "100 Mbps"})
    assert down["status"] == "executed" and down["result"]["operation_label"] == "Downgrade", down
    assert client.get(f"/api/orders/{down['result']['order_id']}").json()["order_action"] == "Downgrade"
    with client.TestSessionLocal() as db:
        line = db.query(OmLine).filter(OmLine.context_type == "order", OmLine.context_id == down["result"]["order_id"],
                                       OmLine.line_number == 1).one()
        assert line.note.startswith("Downgrade: Bandwidth: 500 Mbps -> 100 Mbps")


def test_only_a_technical_change_of_a_consumer_fixed_line_waits_for_presales(client):
    from app.crm_core import b2c_order_service as b2c

    asset_id, _, _ = _installed(client)
    _with_technical(client, asset_id)
    with client.TestSessionLocal() as db:
        out = {"asset_id": asset_id, "delta": {"attributes": [{"name": "Bandwidth", "old": "100 Mbps", "new": "500 Mbps"}], "components": []}}
        assert not b2c._changes_the_build(db, out)  # a speed: changed in the network by fulfilment
        out["delta"]["attributes"] = [{"name": "Access Medium", "old": "Fiber", "new": "DSL"}]
        assert b2c._changes_the_build(db, out)  # another access medium: a new build - Presales checks it


def test_only_the_changes_that_apply_to_the_service_are_offered(client):
    asset_id, _, _ = _installed(client)  # a fixed broadband service - no phone number, has a site

    def offered():
        r = client.get(f"/api/comms/assets/{asset_id}/operations")
        assert r.status_code == 200, r.text
        return {o["operation"]: o for o in r.json()}

    ops = offered()
    assert {k for k, o in ops.items() if o["applicable"]} >= {"modify", "suspend", "relocate", "customer_transfer", "disconnect", "terminate"}
    for op in ("number_portability", "port_out"):
        assert not ops[op]["applicable"] and "no phone number" in ops[op]["reason"], ops[op]
    assert (ops["number_portability"]["label"], ops["port_out"]["label"]) == ("FNP Port-In", "FNP Port-Out")
    from app.crm_core import abo_service
    assert abo_service.port_label("number_portability", "mobile") == "MNP Port-In" and abo_service.port_label("port_out", "mobile") == "MNP Port-Out"
    assert not ops["resume"]["applicable"] and not ops["product_change"]["applicable"]  # no other fixed product in this catalog
    refused = invoke(client, "INT-107", asset_id=asset_id, asset_operation="port_out", port_number="9876543210", recipient_operator="Jio")
    assert refused["status"] == "failed" and "no phone number" in refused["rationale"], refused

    assert invoke(client, "INT-107", asset_id=asset_id, asset_operation="suspend")["status"] == "executed"  # fulfilled at once
    ops = offered()
    assert {k for k, o in ops.items() if o["applicable"]} == {"resume", "disconnect", "terminate"}, ops
    assert "suspended" in ops["modify"]["reason"]


def test_the_change_order_lines_follow_the_product_hierarchy(client):
    asset_id, _, _ = _installed(client)
    with client.TestSessionLocal() as db:
        asset = db.get(Asset, asset_id)
        data = json.loads(asset.instance_json)
        base = {"description": "", "min_qty": 0, "max_qty": 5, "default_qty": 0, "mandatory": False, "charge_type": "recurring",
                "price": 0, "affects_provisioning": False, "sequence": 1, "slot": None}
        data["definition"].setdefault("components", []).extend([
            {**base, "id": 9001, "name": "Router", "parent_id": None, "parent": None, "path": ["Router"]},
            {**base, "id": 9002, "name": "Mesh extender", "parent_id": 9001, "parent": "Router", "path": ["Router", "Mesh extender"]},
            {**base, "id": 9003, "name": "Static IP", "parent_id": None, "parent": None, "path": ["Static IP"], "sequence": 2}])
        data["configuration"]["pricing"].update({"Router": "1", "Mesh extender": "1", "Static IP": "1"})
        asset.instance_json = json.dumps(data)
        db.commit()
    changed = invoke(client, "INT-107", asset_id=asset_id, asset_operation="modify",
                     pricing_attributes={"Mesh extender": "2", "Static IP": "0"})
    assert changed["status"] == "executed", changed
    with client.TestSessionLocal() as db:
        rows = db.query(OmLine).filter(OmLine.context_type == "order", OmLine.context_id == changed["result"]["order_id"]) \
            .order_by(OmLine.line_number).all()
        by_id = {r.id: r for r in rows}
        shape = [(r.product_name, r.action_code, by_id[r.parent_id].product_name if r.parent_id else None) for r in rows]
    assert shape == [("Home Fiber", "Update", None), ("Router", "-", "Home Fiber"), ("Mesh extender", "Update", "Router"),
                     ("Static IP", "Delete", "Home Fiber")], shape
    view = client.get(f"/api/order-management/orders/{changed['result']['order_id']}").json()
    assert {line["product_name"]: line["parent_id"] is not None for line in view["lines"]} == \
        {"Home Fiber": False, "Router": True, "Mesh extender": True, "Static IP": True}
