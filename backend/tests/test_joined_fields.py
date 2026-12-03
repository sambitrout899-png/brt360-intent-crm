"""Joined fields: a record shows its parent's and grandparent's fields as its own, through its entity relationships
(a tenant type's parent, a built-in record's link columns, lookup fields) - read live, never stored, never typed in."""

from app.crm_core import custom_field_service, joined_fields, page_service
from app.models.crm import Lead, Opportunity, Party
from tests.test_custom_record_types import _party, _tenant_id
from tests.test_record_type_builder import _create, _field, _type


def _joined(client, entity_type, label, via, source, **extra):
    return client.post("/api/admin/pages/fields", json={"entity_type": entity_type, "label": label, "data_type": "joined", "via": via,
                                                       "source_field": source, **extra})


def test_parent_and_grandparent_fields_on_a_tenant_record_type(client):
    _party(client, "Acme Towers")
    _type(client, "Site", "ST", parent_entity_type="party", parent_required=True)
    _type(client, "Site Survey", "SS", parent_entity_type="x_site")
    _field(client, "x_site", "address", "Address")
    _field(client, "x_site", "floors", "Floors", "number")

    # what a survey can join: its site (parent), and the site's customer (grandparent) - each with its fields
    paths = {p["path_label"]: p for p in client.get("/api/admin/pages/joins", params={"entity_type": "x_site_survey"}).json()["paths"]}
    site_path = next(p for p in paths.values() if p["target"] == "x_site")
    customer_path = next(p for p in paths.values() if p["target"] == "party")
    assert site_path["level"] == 1 and customer_path["level"] == 2 and customer_path["level_word"] == "grandparent"
    assert {"address", "floors"} <= {f["key"] for f in site_path["fields"]}
    assert "name" in {f["key"] for f in customer_path["fields"]}

    address = _joined(client, "x_site_survey", "Site address", ["parent_id"], "address")
    assert address.status_code == 200, address.text
    floors = _joined(client, "x_site_survey", "Site: Floors", ["parent_id"], "Floors").json()  # the field by its label
    customer = _joined(client, "x_site_survey", "Customer", ["parent_id", "parent_id"], "name").json()
    assert address.json()["locked"] and floors["data_type"] == "number" and customer["joined"]["targets"] == ["x_site", "party"]
    assert "From" in customer["help"]

    # refused: a link the record does not have, a field the record does not have, more than two levels up
    assert "no link" in _joined(client, "x_site_survey", "Bad", ["quote_id"], "name").json()["detail"]
    assert "no field" in _joined(client, "x_site_survey", "Bad", ["parent_id"], "colour").json()["detail"]
    assert "at most 3" in _joined(client, "x_site_survey", "Bad", ["parent_id", "parent_id", "parent_id", "parent_id"], "name").json()["detail"]

    site = _create(client, "site", "Head office", parent_id="Acme Towers", fields={"address": "1 MG Road", "floors": 12})
    survey = _create(client, "site_survey", "Roof", parent_id=site["number"])
    assert survey["values"]["site_address"] == "1 MG Road" and survey["values"]["site_floors"] == 12
    assert survey["values"]["customer"] == "Acme Towers"

    # read live: the site changes, the survey shows it
    assert client.patch(f"/api/custom-records/site/{site['id']}", json={"fields": {"address": "9 Park Street"}}).status_code == 200
    again = client.get(f"/api/custom-records/site_survey/{survey['id']}").json()["record"]
    assert again["values"]["site_address"] == "9 Park Street"

    # never typed in on the survey - changed on the site
    refused = client.patch(f"/api/custom-records/site_survey/{survey['id']}", json={"fields": {"site_address": "x"}})
    assert refused.status_code == 400 and "change it there" in refused.json()["detail"]
    # a survey with no site shows nothing - and still saves
    loose = _create(client, "site_survey", "Loose")
    assert loose["values"]["site_address"] is None and loose["values"]["customer"] is None

    # a field a joined field shows can't be deleted from under it
    fields = {f["key"]: f for f in client.get("/api/admin/custom-fields", params={"entity_type": "x_site"}).json()}
    blocked = client.delete(f"/api/admin/custom-fields/{fields['address']['id']}")
    assert blocked.status_code == 400 and "Site address" in blocked.json()["detail"]

    # flows read it (record.site_address) but don't set it
    catalog = client.get("/api/admin/flows/field-catalog", params={"entity_type": "x_site_survey"})
    assert catalog.status_code == 200, catalog.text
    by_path = {f["path"]: f for f in catalog.json()["fields"]}
    assert by_path["record.site_address"]["settable"] is False and by_path["record.site_floors"]["data_type"] == "number"


def test_joined_fields_on_built_in_records(client):
    tenant_id = _tenant_id(client)
    db = client.TestSessionLocal()
    try:
        party = Party(tenant_id=tenant_id, name="Globex", party_type="organization", email="ops@globex.test")
        db.add(party)
        db.flush()
        lead = Lead(tenant_id=tenant_id, party_id=party.id, source="Referral", owner_name="Asha", propensity_score=0.7)
        db.add(lead)
        db.flush()
        opp = Opportunity(tenant_id=tenant_id, lead_id=lead.id, name="Globex fibre", quantity=1)
        db.add(opp)
        db.commit()
        opp_id = opp.id
    finally:
        db.close()

    paths = client.get("/api/admin/pages/joins", params={"entity_type": "opportunity"}).json()["paths"]
    via = {tuple(p["via"]): p for p in paths}
    assert ("lead_id",) in via and ("lead_id", "party_id") in via  # lead (parent), the lead's customer (grandparent)

    source = _joined(client, "opportunity", "Lead source", ["lead_id"], "source")
    assert source.status_code == 200, source.text
    email = _joined(client, "opportunity", "Customer email", ["lead_id", "party_id"], "email").json()
    assert email["data_type"] == "email"
    linked = _joined(client, "opportunity", "Lead's customer", ["lead_id"], "party_id").json()
    assert linked["data_type"] == "text"  # a linked record shows as its name

    db = client.TestSessionLocal()
    try:
        values = custom_field_service.get_values(db, tenant_id, "opportunity", opp_id)
        assert values["lead_source"] == "Referral" and values["customer_email"] == "ops@globex.test"
        assert values["lead_s_customer"] == "Globex"
        # a page sending the value back is not a change, and the page's checks leave it alone
        obj = db.get(Opportunity, opp_id)
        assert page_service.save_values(db, tenant_id, "opportunity", obj, {"customer_email": "x"}) == {}
        assert not [e for e in page_service.validate(db, tenant_id, "opportunity", None, {"customer_email": "not an email"}, partial=True)
                    if "Customer email" in e]
        # the page form shows it read-only, typed like the field it shows
        form_fields = [f for s in page_service.form(db, tenant_id, "opportunity", values=values)["sections"] for f in s["fields"]]
        defs = {d.key: d for d in custom_field_service.list_definitions(db, tenant_id, "opportunity")}
        assert joined_fields.is_joined(defs["customer_email"])
        placed = [f for f in form_fields if f["key"] == "customer_email"]
        assert all(f["readonly"] for f in placed)
    finally:
        db.close()


def test_path_typed_as_text_on_the_custom_fields_endpoint(client):
    _party(client, "Initech")
    _type(client, "Site", "ST", parent_entity_type="party")
    made = client.post("/api/admin/custom-fields", json={"entity_type": "x_site", "key": "customer_name", "label": "Customer name",
                                                         "data_type": "joined", "allowed_values": "parent_id > name"})
    assert made.status_code == 201, made.text
    site = _create(client, "site", "Branch", parent_id="Initech")
    assert site["values"]["customer_name"] == "Initech"
    bad = client.post("/api/admin/custom-fields", json={"entity_type": "x_site", "key": "nope", "label": "Nope", "data_type": "joined",
                                                        "allowed_values": "name"})
    assert bad.status_code == 400
