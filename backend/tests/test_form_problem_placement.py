"""The Add a prospect form says what is wrong right where it is wrong (copilot.prepare): a problem with one of the
page's own fields (inside "details") names that field (subfield), and the page's mandatory fields are asked for
before Run - so nothing is left to a message at the bottom of the page."""


def _prepare(client, **entities):
    return client.post("/api/intents/prepare", json={"intent_type": "INT-15", "entities": entities}).json()


def _by_place(prepared):
    return {(b.get("field"), b.get("subfield")): b["message"] for b in prepared["blockers"]}


def test_a_page_fields_problem_names_that_field(client):
    prepared = _prepare(client, name="Pin Co", segment="B2B", details={"postal_code": "12", "tax_id": "27AAPFU0939F1ZV"})
    places = _by_place(prepared)
    assert ("details", "postal_code") in places and "PIN" in places[("details", "postal_code")], prepared["blockers"]
    assert not any(k == ("details", "tax_id") for k in places)  # a good GSTIN says nothing
    assert not prepared["ready"]
    # a problem with one of the form's own fields stays on that field
    assert ("phone", None) in _by_place(_prepare(client, name="X Co", phone="12ab"))


def test_a_b2c_prospects_mandatory_page_fields_are_asked_for_before_run(client):
    prepared = _prepare(client, name="Asha Rao", segment="B2C", phone="98450 12345")
    places = _by_place(prepared)
    assert {("details", "id_type"), ("details", "id_number")} <= set(places), prepared["blockers"]
    assert places[("details", "id_type")] == "ID proof type is mandatory"
    assert not prepared["ready"]
    done = _prepare(client, name="Asha Rao", segment="B2C", phone="98450 12345",
                    details={"id_type": "Aadhaar", "id_number": "2345 6789 0123"})
    assert not [b for b in done["blockers"] if b.get("subfield")], done["blockers"]
