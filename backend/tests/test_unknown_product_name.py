"""A product named by the AI that isn't in the catalog ("model a product based on standard eTOM principles" read as
Release a product model of "Product standard eTOM principles based product") must not make the form say Ready with
an empty Product box: the name is taken out and the user is told; a real product in other letter case is fixed up."""

from test_configurator import _setup
from test_product_hierarchy import BBI

PREPARE = "/api/intents/prepare"


def test_a_made_up_product_name_is_not_ready(client):
    form = client.post(PREPARE, json={"intent_type": "INT-48", "entities": {"offering_name": "Product standard eTOM principles based product"}}).json()
    assert not form["ready"]
    assert not form["values"].get("offering_name")
    assert "offering_name" in form["missing"]
    assert any("no product called" in b["message"] and b.get("field") == "offering_name" for b in form["blockers"]), form["blockers"]


def test_a_real_product_in_other_letter_case_is_matched(client):
    _setup(client)
    form = client.post(PREPARE, json={"intent_type": "INT-48", "entities": {"offering_name": "  " + BBI.upper() + " "}}).json()
    assert form["values"]["offering_name"] == BBI
    assert not any("no product called" in b["message"] for b in form["blockers"])
