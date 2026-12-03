"""The Page Designer offers every page, field and button: every built-in record (sales, master data, service)
and the tenant's own record types have pages; each offers every column it keeps (read-only where its processes
keep it) beside its standard and custom fields; each offers the intents that act on it as buttons, and its
built-in action buttons can be hidden per page."""

from app.crm_core import page_records

ADMIN = "/api/admin/pages"


def _catalog(client, entity, segment=None):
    out = client.get(f"{ADMIN}/catalog/{entity}" + (f"?segment={segment}" if segment else ""))
    assert out.status_code == 200, out.text
    return {f["key"]: f for f in out.json()}


def test_every_built_in_record_has_a_page_and_every_column_is_a_field(client):
    listing = client.get(ADMIN).json()
    keys = {e["key"] for e in listing["entities"]}
    assert set(page_records.RECORDS) <= keys, keys
    assert set(page_records.RECORDS) <= {p["entity_type"] for p in listing["pages"]}
    for entity in page_records.RECORDS:
        fields = _catalog(client, entity, "B2B" if entity in ("party", "lead") else None)
        for col in page_records.columns(entity):
            if entity == "party" and col["column"] in ("segment", "industry"):
                continue  # the curated profile fields stand for them
            assert col["key"] in fields, (entity, col["key"])
    quote = _catalog(client, "quote")
    assert quote["total_price"]["locked"] and quote["status"]["locked"] and quote["status"]["values"]
    assert not quote["discount_justification"]["locked"]  # the record's own update allows it
    opp = _catalog(client, "opportunity")
    assert opp["config.site_address"]["locked"] and opp["config.service_term_months"]


def test_other_columns_wait_in_the_palette_and_can_be_placed(client):
    page = next(p for p in client.get(ADMIN).json()["pages"] if p["page_key"] == "party.B2B")
    placed = {f["key"] for s in page["layout"]["sections"] for f in s["fields"]}
    assert "created_at" not in placed and "brt_id" not in placed  # existing forms (Add a prospect) are unchanged
    layout = page["layout"]
    layout["sections"][0]["fields"].append({"key": "created_at", "mandatory": True})
    saved = client.put(f"{ADMIN}/party.B2B", json={"layout": layout})
    assert saved.status_code == 200, saved.text
    field = next(f for s in saved.json()["layout"]["sections"] for f in s["fields"] if f["key"] == "created_at")
    assert field["readonly"] and not field["mandatory"]  # kept by the system: never mandatory, always read-only
    party = client.post("/api/intents", json={"text": "", "structured": {"intent_type": "INT-15", "entities": {
        "name": "Page Co", "segment": "B2B", "email": "ops@pageco.com"}}}).json()["result"]["party_id"]
    form = client.get(f"/api/pages/party/form?record_id={party}").json()
    shown = next(f for s in form["sections"] for f in s["fields"] if f["key"] == "created_at")
    assert shown["readonly"] and shown["value"]


def test_master_data_records_get_custom_fields_that_the_editor_shows_and_saves(client):
    made = client.post(f"{ADMIN}/fields", json={"entity_type": "contact", "label": "Preferred hours", "data_type": "text"})
    assert made.status_code == 200, made.text
    db = client.TestSessionLocal()
    try:
        from app.models.comms import CmContact
        from app.models.tenant import Tenant

        contact = CmContact(tenant_id=db.query(Tenant).first().id, first_name="Asha", last_name="Rao")
        db.add(contact)
        db.commit()
        cid = contact.id
    finally:
        db.close()
    view = client.get(f"/api/admin/master-data/contact/{cid}").json()
    assert any(f["key"] == "preferred_hours" for s in view["sections"] for f in s["fields"]), view
    saved = client.put(f"/api/admin/master-data/contact/{cid}", json={"fields": {"preferred_hours": "9-5"}, "reason": "asked"})
    assert saved.status_code == 200, saved.text
    assert any(f["key"] == "preferred_hours" and f["value"] == "9-5" for s in saved.json()["record"]["sections"] for f in s["fields"])
    form = client.get(f"/api/pages/contact/form?record_id={cid}").json()
    assert any(f["key"] == "preferred_hours" for s in form["sections"] for f in s["fields"])


def test_a_page_hides_a_records_built_in_buttons_and_offers_its_intents(client):
    from tests.test_sales_to_order import _launch, _opportunity, run

    listing = client.get(ADMIN).json()
    opp_actions = {a["code"] for a in listing["actions"]["opportunity"]}
    assert {"INT-37", "INT-38", "INT-18", "INT-05"} <= opp_actions
    assert {"INT-11", "INT-12"} & {a["code"] for a in listing["actions"]["ticket"]}

    _launch(client)
    opp = _opportunity(client, "Buttons Co")

    def buttons():
        out = client.post("/api/records/actions", json={"refs": [f"opportunity:{opp}"]}).json()
        return {a["intent"] for a in out[f"opportunity:{opp}"]}

    assert "INT-37" in buttons()
    page = next(p for p in listing["pages"] if p["page_key"] == "opportunity")
    layout = {**page["layout"], "hidden_actions": ["INT-37"]}
    assert client.put(f"{ADMIN}/opportunity", json={"layout": layout}).status_code == 200
    assert "INT-37" not in buttons()
    bad = client.put(f"{ADMIN}/opportunity", json={"layout": {**page["layout"], "hidden_actions": ["INT-999"]}})
    assert bad.status_code == 400
    assert run(client, "INT-37", opportunity_id=opp, offering_name="Fiber 900")["status"] == "executed"  # hidden, not forbidden
