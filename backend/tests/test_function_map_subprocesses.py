"""Sub-process maps (Siebel workflow / sub-workflow style): a version keeps its
sub-processes (BRT's with the tenant's steps and names, and the tenant's own)
and where the boxes sit on the process map and on each sub-process map - all
through drafts and activation, never live."""

from test_function_map import MAP, _draft, _mine


def _new_version(client):
    made = client.post(f"{MAP}/versions", json={"source": "active"})
    assert made.status_code == 200, made.text
    return made.json()["version"]["id"]


def test_a_draft_keeps_its_sub_processes_and_layouts_and_they_go_live_on_activation(client):
    vid = _new_version(client)
    procs = [
        {"key": "l2q", "label": "Lead to Cash quote", "steps": ["INT-35", "INT-04", "INT-16"]},
        {"key": "t_vip_care", "label": "VIP care", "steps": ["INT-10", "INT-11", "INT-10"]},
    ]
    layouts = {"__processes__": {"l2q": {"x": 40, "y": 80}}, "l2q": {"INT-35": {"x": 0, "y": 0}, "INT-04": {"x": 270.4, "y": 0}}, "bad": "x"}
    saved = client.put(f"{MAP}/versions/{vid}", json={"processes": procs, "layouts": layouts})
    assert saved.status_code == 200, saved.text
    m = saved.json()
    by = {p["key"]: p for p in m["processes"]}
    assert by["l2q"]["label"] == "Lead to Cash quote" and by["l2q"]["steps"] == ["INT-35", "INT-04", "INT-16"]
    assert by["t_vip_care"]["tenant"] is True and by["t_vip_care"]["steps"] == ["INT-10", "INT-11"]  # repeats dropped
    assert m["layouts"] == {"__processes__": {"l2q": {"x": 40, "y": 80}}, "l2q": {"INT-35": {"x": 0, "y": 0}, "INT-04": {"x": 270, "y": 0}}}

    # saving the picture alone leaves the sub-processes and layouts as they were
    again = client.put(f"{MAP}/versions/{vid}", json=_draft(m)).json()
    assert {p["key"] for p in again["processes"]} >= {"l2q", "t_vip_care"} and again["layouts"] == m["layouts"]

    # the map in use is untouched until the version is activated
    assert not any(p["key"] == "t_vip_care" for p in _mine(client)["processes"])
    assert client.post(f"{MAP}/versions/{vid}/activate").status_code == 200
    live = _mine(client)
    assert any(p["key"] == "t_vip_care" for p in live["processes"])
    assert live["layouts"]["l2q"]["INT-04"] == {"x": 270, "y": 0}

    # a copy of the map in use carries them on
    copy = client.get(f"{MAP}/versions/{_new_version(client)}").json()
    assert next(p for p in copy["processes"] if p["key"] == "l2q")["label"] == "Lead to Cash quote"
    assert copy["layouts"] == live["layouts"]


def test_the_original_and_active_maps_still_cannot_take_sub_process_changes(client):
    vid = _new_version(client)
    assert client.post(f"{MAP}/versions/{vid}/activate").status_code == 200
    refused = client.put(f"{MAP}/versions/{vid}", json={"processes": [{"key": "t_x", "label": "X", "steps": []}]})
    assert refused.status_code == 409
