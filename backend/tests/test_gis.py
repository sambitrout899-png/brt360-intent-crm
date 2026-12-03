"""GIS & geo-fencing (crm_core/gis_service.py): serviceable areas drawn, not guessed - the zone a site is in, its distance
to the nearest PoP / splice point measured along the fibre route, the build cost and how it is served; the feasibility
assessment adds the GIS check once the network is on the map; an engineer's arrival is checked against the site fence."""

from app.crm_core import feasibility_service, gis_service
from app.models.assurance import WorkOrder
from app.models.feasibility import FeasibilityOutcome
from app.models.field_service import FsActivity

G = "/api/gis"


def _square(lon1, lat1, lon2, lat2):
    return [[lon1, lat1], [lon2, lat1], [lon2, lat2], [lon1, lat2]]


def _network(client):
    for body in ({"name": "Hinjawadi serviceable", "kind": "serviceable", "polygon": _square(73.84, 18.51, 73.86, 18.53)},
                 {"name": "Defence land", "kind": "no_go", "reason": "defence", "polygon": _square(73.90, 18.51, 73.91, 18.52)},
                 {"name": "Wakad partner", "kind": "partner", "partner_name": "Sai Netlink", "polygon": _square(73.95, 18.51, 73.97, 18.53)}):
        assert client.post(f"{G}/zones", json=body).status_code == 201
    assert client.post(f"{G}/points", json={"kind": "pop", "code": "POP-HJW", "name": "PoP Hinjawadi", "lat": 18.515, "lon": 73.845}).status_code == 201
    assert client.post(f"{G}/points", json={"kind": "splice", "code": "SP-14", "name": "Splice 14", "lat": 18.515, "lon": 73.855}).status_code == 201
    route = client.post(f"{G}/routes", json={"name": "Hinjawadi ring", "points": [[73.845, 18.515], [73.850, 18.515], [73.855, 18.515]]})
    assert route.status_code == 201 and 1000 < route.json()["length_m"] < 1100  # 0.01° of longitude at 18.5° N


def test_feasibility_on_the_map_by_zone_and_distance_along_the_route(client):
    _network(client)
    near = client.post(f"{G}/check", json={"lat": 18.516, "lon": 73.852}).json()
    assert near["feasible"] and near["method"] == "own_fibre" and near["zone"]["kind"] == "serviceable"
    n = near["nearest"]
    assert n["point"]["code"] == "SP-14" and n["measured"] == "along the fibre route"  # the splice, not the PoP further along
    assert 90 < n["drop_m"] < 130 and 280 < n["along_m"] < 350 and near["build_cost"] == round(near["build_m"] * 850)
    nogo = client.post(f"{G}/check", json={"lat": 18.515, "lon": 73.905}).json()
    assert not nogo["feasible"] and nogo["method"] == "not_feasible" and "defence" in nogo["detail"]
    partner = client.post(f"{G}/check", json={"lat": 18.52, "lon": 73.96}).json()
    assert partner["feasible"] and partner["method"] == "partner_last_mile" and "Sai Netlink" in partner["detail"]
    rf = client.post(f"{G}/check", json={"lat": 18.515, "lon": 73.88}).json()
    assert rf["feasible"] and rf["method"] == "rf"
    far = client.post(f"{G}/check", json={"lat": 18.60, "lon": 73.80}).json()
    assert not far["feasible"]
    # an address not on the map yet: place it, then it is checked
    assert client.post(f"{G}/check", json={"address": "Acme Pharma, Plot 4, Hinjawadi Phase 1, Pune 411057"}).json()["located"] is False
    assert client.post(f"{G}/sites", json={"address": "Acme Pharma, Plot 4, Hinjawadi Phase 1, Pune 411057", "lat": 18.516, "lon": 73.852}).status_code == 201
    placed = client.post(f"{G}/check", json={"address": "acme pharma plot 4 hinjawadi phase 1 pune 411057"}).json()
    assert placed["located"] and placed["method"] == "own_fibre"
    # settings move the decision: own build only to 200 m -> the same site needs RF
    assert client.put(f"{G}/settings", json={"max_own_build_m": 200}).status_code == 200
    assert client.post(f"{G}/check", json={"lat": 18.516, "lon": 73.852}).json()["method"] == "rf"
    layers = client.get(f"{G}/layers").json()
    assert len(layers["zones"]) == 3 and len(layers["routes"]) == 1 and layers["sites"]


def test_the_feasibility_assessment_adds_the_gis_check(client):
    address = "12 MG Road, Pune 411001"
    with client.TestSessionLocal() as db:
        before = feasibility_service.run_assessment(db, 1, None, address)
        assert not any(r.resource_type == "gis" for r in before.results)  # no map kept: nothing changes
        db.rollback()
    _network(client)
    with client.TestSessionLocal() as db:
        pending = feasibility_service.run_assessment(db, 1, None, address)
        gis = next(r for r in pending.results if r.resource_type == "gis")
        assert gis.outcome == FeasibilityOutcome.pending and "not on the map" in gis.detail
        gis_service.place_site(db, 1, address, 18.905, 73.905)  # far away
        gis_service.place_site(db, 1, address, 18.515, 73.905)  # moved: in the defence zone
        failed = feasibility_service.run_assessment(db, 1, None, address)
        assert failed.outcome == FeasibilityOutcome.failed and "no-go" in next(r for r in failed.results if r.resource_type == "gis").detail
        gis_service.place_site(db, 1, address, 18.516, 73.852)
        passed = feasibility_service.run_assessment(db, 1, None, address)
        assert next(r for r in passed.results if r.resource_type == "gis").outcome == FeasibilityOutcome.passed
        db.rollback()


def test_presales_sees_the_site_coordinates_with_or_without_a_map(client):
    address = "Plot 9, Hinjawadi Phase 2, Pune 411057"
    with client.TestSessionLocal() as db:
        assert gis_service.site_geo(db, 1, "")["located"] is False
        unknown = gis_service.site_geo(db, 1, address)
        assert unknown["located"] is False and "not on the map" in unknown["detail"]
        gis_service.place_site(db, 1, address, 18.516, 73.852)
        plain = gis_service.site_geo(db, 1, address)  # no network on the map: the coordinates alone
        assert plain["located"] and (plain["lat"], plain["lon"]) == (18.516, 73.852) and plain["map_in_use"] is False
        db.commit()
    _network(client)
    with client.TestSessionLocal() as db:
        full = gis_service.site_geo(db, 1, address)
        assert full["map_in_use"] and full["lat"] == 18.516 and full["method_label"] == "Own fibre" and full["nearest"]["path"]


def test_geojson_import_updates_by_id_and_switches_off_what_is_gone(client):
    fc = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"id": "Z1", "kind": "serviceable", "name": "Baner"},
         "geometry": {"type": "Polygon", "coordinates": [[[73.77, 18.55], [73.79, 18.55], [73.79, 18.57], [73.77, 18.57], [73.77, 18.55]]]}},
        {"type": "Feature", "properties": {"id": "P1", "kind": "pop", "name": "PoP Baner"}, "geometry": {"type": "Point", "coordinates": [73.78, 18.56]}},
        {"type": "Feature", "properties": {"id": "R1"}, "geometry": {"type": "LineString", "coordinates": [[73.78, 18.56], [73.785, 18.56]]}},
        {"type": "Feature", "properties": {"id": "X"}, "geometry": {"type": "GeometryCollection"}},
    ]}
    first = client.post(f"{G}/import", json=fc).json()
    assert first["zones"] == 1 and first["points"] == 1 and first["routes"] == 1 and first["skipped"] == 1
    fc["features"] = fc["features"][:2]
    again = client.post(f"{G}/import", json=fc).json()
    assert again["updated"] == 2 and again["switched_off"] == 1
    assert client.post(f"{G}/import", json={"type": "Feature"}).status_code == 400
    # the operator's GIS isn't set up in the Integration Hub: said so, nothing guessed
    assert client.post(f"{G}/sync").status_code == 400


def test_the_bangalore_sample_map_gives_every_kind_of_answer(client):
    loaded = client.post(f"{G}/sample")
    assert loaded.status_code == 200 and loaded.json()["sites"] == 7
    assert client.post(f"{G}/sample").status_code == 400  # once
    answers = {a: client.post(f"{G}/check", json={"address": a}).json() for a in loaded.json()["try"]}
    method = {a.split(",")[0]: r["method"] for a, r in answers.items()}
    assert method["Acme Software"] == "own_fibre"  # next to the 5th block cabinet, along the BTM ring
    assert method["Gamma Pharma"] == "not_feasible"  # HAL airport, defence
    assert method["Delta Retail"] == "partner_last_mile"  # Whitefield - Sai Netlink
    assert method["Sigma Telecom"] == "not_feasible"  # Electronic City: nothing near
    assert method["Beta Networks"] == "own_fibre" and method["Zeta Labs"] == "own_fibre"
    assert answers["Acme Software, 5th Block Koramangala, Bengaluru 560095"]["nearest"]["measured"] == "along the fibre route"
    layers = client.get(f"{G}/layers").json()
    assert len([r for r in layers["routes"] if r["active"]]) == 4 and len(layers["points"]) == 9
    # the site written another way is still the site on the map
    short = client.post(f"{G}/check", json={"address": "Acme Software (5th Block Koramangala)"}).json()
    assert short["located"] and short["address"].startswith("Acme Software, 5th Block") and short["method"] == "own_fibre"
    assert client.post(f"{G}/check", json={"address": "Bengaluru"}).json()["located"] is False  # too little to tell


def test_the_simulated_gis_in_the_integration_hub_geocodes_and_syncs(client):
    from app.models.integration_hub import HubMessage

    # the sample first: a sync takes its rows over (same codes / names) instead of adding them twice
    assert client.post(f"{G}/sample").status_code == 200
    assert client.post(f"{G}/sync").status_code == 400  # nothing connected yet
    connected = client.post(f"{G}/connect-simulated").json()
    assert set(connected["operations"]) == {"GIS_GEOCODE", "GIS_FEATURES"}
    synced = client.post(f"{G}/sync")
    assert synced.status_code == 200, synced.text
    c = synced.json()
    assert c["updated"] == 9 + 4 + 5 and c["points"] == 2 and c["routes"] == 1 and c["zones"] == 2, c  # Jayanagar & Lalbagh are new
    layers = client.get(f"{G}/layers").json()
    assert len([p for p in layers["points"] if p["code"] == "BLR-EX-01"]) == 1 and len(layers["zones"]) == 7
    assert client.post(f"{G}/sync").json()["updated"] == 23  # again: all updated, nothing added
    # an address not on the map: the GIS geocodes it, then it is checked
    nimbus = client.post(f"{G}/check", json={"address": "Nimbus Tech, 3rd Cross, Indiranagar, Bengaluru 560038"}).json()
    assert nimbus["located"] and nimbus["site"]["located_by"] == "gis" and nimbus["method"] == "own_fibre"
    lalbagh = client.post(f"{G}/check", json={"lat": 12.95, "lon": 77.585}).json()
    assert lalbagh["method"] == "not_feasible" and "heritage" in lalbagh["detail"]  # a zone only the GIS had
    assert client.post(f"{G}/check", json={"address": "Somewhere far, Mysuru 570001"}).json()["located"] is False
    with client.TestSessionLocal() as db:
        logged = db.query(HubMessage).filter(HubMessage.direction == "out", HubMessage.url.like("%gis.stub%")).all()
        assert len(logged) >= 4 and any("/geocode" in m.url for m in logged) and any("GetFeature" in m.url for m in logged)
    # the simulated GIS set to fail: the sync says so, nothing changes
    sys_list = client.get("/api/integration/simulated").json() if client.get("/api/integration/simulated").status_code == 200 else None
    with client.TestSessionLocal() as db:
        from app.integration import stub_systems

        stub_systems.set_mode(db, 1, "stub_gis", "fail")
        db.commit()
    failed = client.post(f"{G}/sync")
    assert failed.status_code == 400 and "couldn't be read" in failed.json()["detail"]
    assert sys_list is None or any(s["code"] == "stub_gis" for s in sys_list)


def test_an_engineers_arrival_is_checked_against_the_site_fence(client):
    with client.TestSessionLocal() as db:
        wo = WorkOrder(tenant_id=1, kind="field_dispatch")
        db.add(wo)
        db.flush()
        act = FsActivity(tenant_id=1, work_order_id=wo.id, address="Acme Pharma, Plot 4, Hinjawadi")
        db.add(act)
        gis_service.place_site(db, 1, "Acme Pharma, Plot 4, Hinjawadi", 18.516, 73.852)
        db.commit()
        activity_id = act.id
    far = client.post(f"{G}/activities/{activity_id}/stamp", json={"event": "arrived", "lat": 18.52, "lon": 73.852, "accuracy_m": 20})
    assert far.status_code == 200 and far.json()["inside"] is False and "outside" in far.json()["verdict"]
    there = client.post(f"{G}/activities/{activity_id}/stamp", json={"event": "arrived", "lat": 18.5165, "lon": 73.8522, "accuracy_m": 15}).json()
    assert there["inside"] is True and there["distance_m"] < 80
    assert client.post(f"{G}/activities/{activity_id}/stamp", json={"event": "departed", "lat": 18.5163, "lon": 73.8521}).json()["inside"]
    stamps = client.get(f"{G}/activities/{activity_id}/stamps").json()
    assert [s["event"] for s in stamps] == ["arrived", "arrived", "departed"]
    with client.TestSessionLocal() as db:
        act = db.get(FsActivity, activity_id)
        assert act.actual_start is not None and act.actual_end is not None
    assert client.post(f"{G}/activities/999999/stamp", json={"event": "arrived", "lat": 1, "lon": 1}).status_code == 404
    # the engineer's map: where the site is and its fence
    site = client.get(f"{G}/activities/{activity_id}/site").json()
    assert site["located"] is True and abs(site["lat"] - 18.516) < 1e-6 and site["fence_m"] == 150


def test_the_base_map_is_chosen_by_the_administrator(client):
    """Streets / satellite under the layers: OpenStreetMap until an administrator picks Google (with a key), their own tile
    server (an https XYZ address) or none - every map in the app reads it."""
    b = client.get(f"{G}/basemap").json()
    assert b["basemap"] == "osm" and "google_satellite" in b["basemaps"] and "custom" in b["basemaps"]
    # a Google map needs the key; a tile server needs https and {z}/{x}/{y}
    assert client.put(f"{G}/settings", json={"basemap": "google_hybrid"}).status_code == 400
    assert client.put(f"{G}/settings", json={"basemap": "custom", "basemap_url": "http://tiles.example.in/{z}/{x}/{y}.png"}).status_code == 400
    assert client.put(f"{G}/settings", json={"basemap": "custom", "basemap_url": "https://tiles.example.in/tiles.png"}).status_code == 400
    assert client.put(f"{G}/settings", json={"basemap": "mapquest"}).status_code == 400
    ok = client.put(f"{G}/settings", json={"basemap": "custom", "basemap_url": "https://tiles.example.in/{z}/{x}/{y}.png", "basemap_attribution": "© Example GIS"})
    assert ok.status_code == 200 and ok.json()["basemap"] == "custom"
    assert client.get(f"{G}/basemap").json()["basemap_url"] == "https://tiles.example.in/{z}/{x}/{y}.png"
    google = client.put(f"{G}/settings", json={"basemap": "google_satellite", "basemap_key": "AIza-test-key"}).json()
    assert google["basemap"] == "google_satellite" and google["basemap_key"] == "AIza-test-key"
    # the other settings are untouched by the base map
    assert google["fence_radius_m"] == 150
