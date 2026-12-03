"""The AS-IS architecture page: read from the running platform (services and the modules they host, data,
observability, the tenant's outside systems), versioned - the same architecture keeps its number, a change gets
the next with what changed - and its containers kept in step with deploy/compose/docker-compose.yml."""

import pathlib
import re

from app import architecture

A = "/api/admin/architecture"


def test_the_picture_is_read_from_the_platform_and_versioned(client):
    first = client.get(A)
    assert first.status_code == 200, first.text
    first = first.json()
    assert re.match(r"^v\d+$", first["version"]) and first["history"][0]["version"] == first["version"]
    layers = {n["layer"] for n in first["nodes"]}
    assert {"channels", "edge", "services", "data", "observability", "outside"} <= layers
    core = next(n for n in first["nodes"] if n["id"] == "api")
    assert {"crm", "telecom"} <= set(core["modules"])  # the modules the core service hosts, from its routes
    assert next(n for n in first["nodes"] if n["id"] == "flow")["modules"] == ["flow"]
    assert first["stats"]["tables"] > 100 and first["stats"]["intents"] > 100
    ids = {n["id"] for n in first["nodes"]}
    assert all(link["from"] in ids and link["to"] in ids for link in first["links"])

    assert client.get(A).json()["version"] == first["version"]  # nothing changed - same number

    client.get("/api/integration/simulated")  # the tenant now talks to the simulated outside systems
    after = client.get(A).json()
    assert int(after["version"][1:]) == int(first["version"][1:]) + 1
    assert any("ext-stub_billing" in c for c in after["history"][0]["changes"])
    assert any(n["id"] == "ext-stub_billing" and n["simulated"] for n in after["nodes"])


def test_agents_cant_see_it(client):
    from tests.test_custom_record_types import _as, _user

    assert client.get(A, headers=_as(_user(client, "arch_agent"))).status_code == 403


def test_the_containers_match_the_compose_file():
    compose = pathlib.Path(__file__).resolve().parents[2] / "deploy" / "compose" / "docker-compose.yml"
    text = compose.read_text(encoding="utf-8")
    services_block = text.split("\nservices:", 1)[1].split("\nvolumes:", 1)[0]
    declared = set(re.findall(r"^  ([a-z][\w-]*):\s*$", services_block, re.M))
    assert declared == {c["id"] for c in architecture.CONTAINERS}, declared ^ {c["id"] for c in architecture.CONTAINERS}
