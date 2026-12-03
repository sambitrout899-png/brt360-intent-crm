"""System fields (ids, BRT ID, timestamps, who changed a record) are shown, never edited - for every role,
administrators included: on pages, in Master data, through Update this record / flows, and as custom fields."""

from app import system_fields


def _run(client, code, **entities):
    return client.post("/api/intents", json={"text": "", "structured": {"intent_type": code, "entities": entities}}).json()


def test_what_counts_as_a_system_field():
    for key in ("id", "brt_id", "tenant_id", "created_at", "updated_at", "validated_at", "profile.created_at", "version"):
        assert system_fields.is_system(key), key
    for key in ("name", "phone", "status", "add_on", "contract_months", "site_address"):
        assert not system_fields.is_system(key), key


def test_nobody_edits_a_system_field_of_a_record(client):
    party = _run(client, "INT-15", name="Sys Co", segment="B2B", email="ops@sysco.com")["result"]["party_id"]
    refused = _run(client, "INT-29", entity_type="party", entity_id=party, fields={"brt_id": "X-1"})
    assert refused["status"] != "executed" and "system field" in str(refused), refused
    view = client.get(f"/api/admin/master-data/party/{party}").json()
    system = next(s for s in view["sections"] if s["title"] == "System")
    assert {f["key"] for f in system["fields"]} >= {"brt_id", "created_at"} and all(f["readonly"] for f in system["fields"])
    assert client.put(f"/api/admin/master-data/party/{party}", json={"fields": {"created_at": "2020-01-01"}}).status_code in (400, 422)


def test_a_system_field_is_read_only_on_every_page_and_cannot_be_a_custom_field(client):
    catalog = {f["key"]: f for f in client.get("/api/admin/pages/catalog/order").json()}
    for key in ("brt_id", "created_at", "updated_at"):
        assert catalog[key]["locked"], key
    contact = {f["key"]: f for f in client.get("/api/admin/pages/catalog/contact").json()}
    assert contact["brt_id"]["locked"] and contact["created_at"]["locked"]
    made = client.post("/api/admin/pages/fields", json={"entity_type": "party", "label": "Created at", "key": "created_at"})
    assert made.status_code == 400 and "system field" in made.text
