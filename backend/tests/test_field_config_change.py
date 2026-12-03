"""Adding fields is a one-time configuration change, not a process: it goes
into a map version (versioned, promoted, rolled back with it) but no process
is drawn on the Functional Map. Each new field's type and business rules are
asked - mandatory, read-only, text length, characters, a number's range - and
checked on every save."""

import pytest

from app.crm_core import custom_field_service
from app.models.custom_fields import CustomFieldDefinition
from app.orchestration.process_builder import parse_rules

MAP = "/api/admin/function-map"
REQUEST = "On the B2C prospect page add a field Passport Number"


def _design(client, answers=None, steps=None):
    resp = client.post("/api/process-builder/design", json={"request": REQUEST, "answers": answers or {}, **({"steps": steps} if steps else {})})
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_a_new_field_asks_its_type_and_rules(client):
    bp = _design(client)
    asked = {q["id"].rsplit(".", 1)[1]: q for q in bp["questions"] if ".field." in q["id"]}
    assert set(asked) == {"type", "rules"}, bp["questions"]
    assert all(q.get("confirm") for q in asked.values())  # always asked, never decided for the admin
    assert {"text", "number", "date", "picklist"} <= {o["value"] for o in asked["type"]["options"]}

    answers = {asked["type"]["id"]: "text", asked["rules"]["id"]: "mandatory, read-only, up to 12 characters, letters and digits only"}
    done = _design(client, answers, bp["steps"])
    assert not done["questions"], done["questions"]
    op = next(o for o in done["components"][0]["spec"]["ops"] if o["op"] == "add_field")
    assert (op["mandatory"], op["readonly"], op["max_length"], op["char_type"]) == (True, True, 12, "alphanumeric")
    assert "up to 12 characters" in " ".join(done["components"][0]["lines"])


def test_fields_are_a_configuration_change_not_a_process(client):
    bp = _design(client)
    answers = {q["id"]: ("text" if q["id"].endswith(".type") else "up to 10 characters, digits only") for q in bp["questions"]}
    done = _design(client, answers, bp["steps"])
    before = {p["key"] for p in client.get(MAP).json()["processes"]}
    staged = client.post("/api/process-builder/stage", json={"request": REQUEST, "steps": bp["steps"], "answers": answers, "graphs": {},
                                                              "name": "Passport", "placement": {"mode": "new", "label": "Passport"}})
    assert staged.status_code == 200, staged.text
    staged = staged.json()
    assert staged["builds"][0]["placement"]["mode"] == "config"
    assert {p["key"] for p in staged["processes"]} == before  # nothing new on the map
    assert "configuration" in staged["version"]["name"]

    planned = client.post(f"{MAP}/versions/{staged['version']['id']}/plan").json()
    assert any(c["kind"] == "build" and "configuration change" in c["text"] for c in planned["changes"]), planned["changes"]
    out = client.post(f"{MAP}/versions/{staged['version']['id']}/activate")
    assert out.status_code == 200, out.text
    assert {p["key"] for p in client.get(MAP).json()["processes"]} == before
    field = next(f for f in client.get("/api/admin/pages/catalog/party?segment=B2C").json() if f["key"] == "passport_number")
    assert done["ready"] and (field["data_type"], field["max_length"], field["char_type"]) == ("text", 10, "digits")


def test_rules_are_checked_on_save():
    text = CustomFieldDefinition(key="code", label="Code", data_type="text", required=False, max_length=4, char_type="digits")
    assert custom_field_service.coerce(text, "1234") == "1234"
    with pytest.raises(ValueError, match="at most 4"):
        custom_field_service.coerce(text, "12345")
    with pytest.raises(ValueError, match="digits only"):
        custom_field_service.coerce(text, "12a4")
    number = CustomFieldDefinition(key="score", label="Score", data_type="number", required=False, min_value=0, max_value=10)
    assert custom_field_service.coerce(number, "7") == "7"
    with pytest.raises(ValueError, match="at most 10"):
        custom_field_service.coerce(number, "11")


def test_rules_read_from_plain_english():
    assert parse_rules("none", "text") == {"mandatory": False, "readonly": False}
    assert parse_rules("Mandatory, up to 20 characters, letters only", "text") == {"mandatory": True, "readonly": False, "max_length": 20, "char_type": "letters"}
    assert parse_rules("between 1 and 5", "number") == {"mandatory": False, "readonly": False, "min_value": 1.0, "max_value": 5.0}
    assert parse_rules("not mandatory, read-only", "date") == {"mandatory": False, "readonly": True}


def test_page_designer_saves_the_rules(client):
    made = client.post("/api/admin/pages/fields", json={"entity_type": "party", "label": "Tax code", "data_type": "text", "max_length": 8, "char_type": "alphanumeric"})
    assert made.status_code == 200, made.text
    assert (made.json()["max_length"], made.json()["char_type"]) == (8, "alphanumeric")
    bad = client.post("/api/admin/pages/fields", json={"entity_type": "party", "label": "Band", "data_type": "number", "min_value": 9, "max_value": 1})
    assert bad.status_code == 400
