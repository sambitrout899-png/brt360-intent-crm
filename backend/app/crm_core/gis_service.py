"""GIS & geo-fencing - feasibility on the map, field work checked against the site (models/gis.py).

    check_point(db, tenant_id, lat, lon)        the zone a point is in, the nearest PoP / splice point measured along
                                                the fibre routes (and the drop to them), the build length and cost, and
                                                how it would be served: own fibre, own build, partner last mile, RF - or not
    check_site(db, tenant_id, address)          the same for an address (its position: placed on the map, imported, or
                                                asked of the operator's GIS through the Integration Hub)
    feasibility_result(db, tenant_id, address)  the "GIS last mile" check the feasibility assessment adds when the map is used
    stamp(db, tenant_id, user, activity, event, lat, lon, accuracy)
                                                an engineer's en-route / arrival / departure, checked against the site fence
    import_geojson(db, tenant_id, features, source)   zones, points and routes from the operator's GIS - by external id:
                                                updated, added, and the ones gone switched off (never deleted)

Nothing is sent outside the platform except to the operator's own GIS, and only when an administrator has set up the
Integration Hub operations "GIS_GEOCODE" / "GIS_FEATURES" for it; otherwise sites are placed on the map by hand.
"""

from __future__ import annotations

import heapq
import json
import math
import re
from typing import Any

from sqlalchemy.orm import Session

from app.models.gis import POINT_KINDS, ROUTE_KINDS, STAMP_EVENTS, ZONE_KINDS, GeoPoint, GeoRoute, GeoSettings, GeoSite, GeoStamp, GeoZone
from app.timeutils import utcnow

EARTH_M = 6_371_000.0
SNAP_M = 60.0  # a PoP / splice point this close to a route is on it
# the most restrictive zone decides
ZONE_ORDER = ("no_go", "partner", "serviceable", "build_on_demand")


# ------------------------------------------------------------------ geometry

def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_M * math.asin(min(1.0, math.sqrt(a)))


def inside(polygon: list[list[float]], lon: float, lat: float) -> bool:
    """Ray casting - polygon [[lon, lat], ...]."""
    hit, n = False, len(polygon)
    for i in range(n):
        x1, y1 = polygon[i][0], polygon[i][1]
        x2, y2 = polygon[(i + 1) % n][0], polygon[(i + 1) % n][1]
        if (y1 > lat) != (y2 > lat) and lon < (x2 - x1) * (lat - y1) / ((y2 - y1) or 1e-12) + x1:
            hit = not hit
    return hit


def line_length(points: list[list[float]]) -> float:
    return sum(distance_m(a[1], a[0], b[1], b[0]) for a, b in zip(points, points[1:]))


def _project(lat0: float, lon: float, lat: float) -> tuple[float, float]:
    k = math.pi / 180 * EARTH_M
    return lon * k * math.cos(math.radians(lat0)), lat * k


def _on_segment(a: list[float], b: list[float], lon: float, lat: float) -> tuple[float, float, float]:
    """(t along a->b in 0..1, the nearest point's lon, lat)."""
    ax, ay = _project(lat, a[0], a[1])
    bx, by = _project(lat, b[0], b[1])
    px, py = _project(lat, lon, lat)
    dx, dy = bx - ax, by - ay
    t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return t, a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t


def _clean_ring(raw: Any) -> list[list[float]]:
    pts = [[float(p[0]), float(p[1])] for p in (raw or []) if isinstance(p, (list, tuple)) and len(p) >= 2]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    for lon, lat in pts:
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise ValueError("Coordinates are [longitude, latitude] in degrees")
    return pts


# ------------------------------------------------------------------ settings, records

def settings(db: Session, tenant_id: int) -> GeoSettings:
    s = db.query(GeoSettings).filter(GeoSettings.tenant_id == tenant_id).first()
    if s is None:
        s = GeoSettings(tenant_id=tenant_id)
        db.add(s)
        db.flush()
    return s


def settings_out(s: GeoSettings) -> dict[str, Any]:
    return {"fence_radius_m": s.fence_radius_m, "build_cost_per_m": s.build_cost_per_m, "currency": s.currency,
            "max_own_build_m": s.max_own_build_m, "max_rf_km": s.max_rf_km, "gis_url": s.gis_url,
            "last_sync_at": s.last_sync_at.isoformat() if s.last_sync_at else None, "sync_note": s.sync_note, **basemap_out(s)}


BASEMAPS = {
    "osm": "OpenStreetMap (streets)",
    "google_roadmap": "Google Maps - roadmap",
    "google_satellite": "Google Maps - satellite",
    "google_hybrid": "Google Maps - satellite with labels",
    "google_terrain": "Google Maps - terrain",
    "custom": "Your own tile server",
    "none": "No base map (layers only)",
}


def basemap_out(s: GeoSettings) -> dict[str, Any]:
    """What a map in the browser needs to draw the base map - every map page reads it (the Google key is a browser key)."""
    return {"basemap": s.basemap or "osm", "basemap_key": s.basemap_key or "", "basemap_url": s.basemap_url or "",
            "basemap_attribution": s.basemap_attribution or "", "basemaps": BASEMAPS}


def _check_basemap(data: dict[str, Any]) -> None:
    kind = data.get("basemap")
    if kind is not None and kind not in BASEMAPS:
        raise ValueError(f"Base map must be one of: {', '.join(BASEMAPS)}")
    url = (data.get("basemap_url") or "").strip()
    if url:
        if not re.match(r"^https://[^\s]+$|^http://(?:localhost|127\.0\.0\.1)(?::\d+)?/[^\s]*$", url):
            raise ValueError("The tile server address must start with https://")
        if not all(p in url for p in ("{z}", "{x}", "{y}")):
            raise ValueError("The tile server address needs {z}, {x} and {y} - e.g. https://tiles.example.in/{z}/{x}/{y}.png")
    if kind == "custom" and not url:
        raise ValueError("Give your tile server's address for a custom base map")
    if kind and kind.startswith("google_") and not (data.get("basemap_key") or "").strip():
        raise ValueError("A Google base map needs your Google Maps API key (Map Tiles API enabled)")


def save_settings(db: Session, tenant_id: int, data: dict[str, Any]) -> GeoSettings:
    s = settings(db, tenant_id)
    for key, lo in (("fence_radius_m", 10), ("build_cost_per_m", 0), ("max_own_build_m", 0), ("max_rf_km", 0)):
        if data.get(key) is not None:
            setattr(s, key, max(lo, float(data[key])))
    if data.get("currency"):
        s.currency = str(data["currency"]).upper()[:3]
    if "gis_url" in data:
        s.gis_url = str(data["gis_url"] or "")[:400]
    if any(k in data for k in ("basemap", "basemap_key", "basemap_url", "basemap_attribution")):
        merged = {"basemap": data.get("basemap", s.basemap), "basemap_key": data.get("basemap_key", s.basemap_key),
                  "basemap_url": data.get("basemap_url", s.basemap_url)}
        _check_basemap(merged)
        s.basemap = merged["basemap"] or "osm"
        s.basemap_key = str(merged["basemap_key"] or "").strip()[:200]
        s.basemap_url = str(merged["basemap_url"] or "").strip()[:400]
        if "basemap_attribution" in data:
            s.basemap_attribution = str(data["basemap_attribution"] or "").strip()[:200]
    db.flush()
    return s


def in_use(db: Session, tenant_id: int) -> bool:
    """Whether this organisation keeps its network on the map - only then does feasibility add the GIS check."""
    return db.query(GeoZone.id).filter(GeoZone.tenant_id == tenant_id, GeoZone.active.is_(True)).first() is not None or \
        db.query(GeoRoute.id).filter(GeoRoute.tenant_id == tenant_id, GeoRoute.active.is_(True)).first() is not None


def zone_out(z: GeoZone) -> dict[str, Any]:
    return {"id": z.id, "name": z.name, "kind": z.kind, "kind_label": ZONE_KINDS.get(z.kind, z.kind), "reason": z.reason,
            "partner_name": z.partner_name, "polygon": json.loads(z.polygon_json or "[]"), "source": z.source, "external_id": z.external_id,
            "active": z.active}


def point_out(p: GeoPoint) -> dict[str, Any]:
    return {"id": p.id, "kind": p.kind, "kind_label": POINT_KINDS.get(p.kind, p.kind), "code": p.code, "name": p.name, "lat": p.lat, "lon": p.lon,
            "inventory_ref": p.inventory_ref, "source": p.source, "external_id": p.external_id, "active": p.active}


def route_out(r: GeoRoute) -> dict[str, Any]:
    return {"id": r.id, "name": r.name, "kind": r.kind, "kind_label": ROUTE_KINDS.get(r.kind, r.kind), "points": json.loads(r.points_json or "[]"),
            "length_m": round(r.length_m), "source": r.source, "external_id": r.external_id, "active": r.active}


def site_out(s: GeoSite) -> dict[str, Any]:
    return {"id": s.id, "address": s.address, "lat": s.lat, "lon": s.lon, "party_id": s.party_id, "located_by": s.located_by,
            "located_at": s.located_at.isoformat() if s.located_at else None}


def _own(db: Session, model, tenant_id: int, rid: int, what: str):
    row = db.get(model, rid)
    if row is None or row.tenant_id != tenant_id:
        raise ValueError(f"No {what} #{rid}")
    return row


def save_zone(db: Session, tenant_id: int, data: dict[str, Any], zone_id: int | None = None) -> GeoZone:
    z = _own(db, GeoZone, tenant_id, zone_id, "zone") if zone_id else GeoZone(tenant_id=tenant_id)
    if "polygon" in data or not zone_id:
        ring = _clean_ring(data.get("polygon"))
        if len(ring) < 3:
            raise ValueError("A zone needs at least three corners")
        z.polygon_json = json.dumps(ring)
    if data.get("kind") is not None:
        if data["kind"] not in ZONE_KINDS:
            raise ValueError(f"Zone kind is one of: {', '.join(ZONE_KINDS)}")
        z.kind = data["kind"]
    for key, size in (("name", 150), ("reason", 150), ("partner_name", 150)):
        if data.get(key) is not None:
            setattr(z, key, str(data[key]).strip()[:size])
    if not (z.name or "").strip():
        z.name = f"{ZONE_KINDS.get(z.kind, 'Zone')} zone"
    if data.get("active") is not None:
        z.active = bool(data["active"])
    if not zone_id:
        db.add(z)
    db.flush()
    return z


def save_point(db: Session, tenant_id: int, data: dict[str, Any], point_id: int | None = None) -> GeoPoint:
    p = _own(db, GeoPoint, tenant_id, point_id, "point") if point_id else GeoPoint(tenant_id=tenant_id)
    for key in ("lat", "lon"):
        if data.get(key) is not None:
            setattr(p, key, float(data[key]))
    if p.lat is None or p.lon is None or not (-90 <= p.lat <= 90 and -180 <= p.lon <= 180):
        raise ValueError("A point needs a latitude and a longitude")
    if data.get("kind") is not None:
        if data["kind"] not in POINT_KINDS:
            raise ValueError(f"Point kind is one of: {', '.join(POINT_KINDS)}")
        p.kind = data["kind"]
    for key, size in (("code", 60), ("name", 150), ("inventory_ref", 100)):
        if data.get(key) is not None:
            setattr(p, key, str(data[key]).strip()[:size])
    if data.get("active") is not None:
        p.active = bool(data["active"])
    if not point_id:
        db.add(p)
    db.flush()
    return p


def save_route(db: Session, tenant_id: int, data: dict[str, Any], route_id: int | None = None) -> GeoRoute:
    r = _own(db, GeoRoute, tenant_id, route_id, "route") if route_id else GeoRoute(tenant_id=tenant_id)
    if "points" in data or not route_id:
        line = [[float(p[0]), float(p[1])] for p in (data.get("points") or []) if isinstance(p, (list, tuple)) and len(p) >= 2]
        if len(line) < 2:
            raise ValueError("A route needs at least two points")
        r.points_json = json.dumps(line)
        r.length_m = line_length(line)
    if data.get("kind") is not None:
        if data["kind"] not in ROUTE_KINDS:
            raise ValueError(f"Route kind is one of: {', '.join(ROUTE_KINDS)}")
        r.kind = data["kind"]
    if data.get("name") is not None:
        r.name = str(data["name"]).strip()[:150]
    if data.get("active") is not None:
        r.active = bool(data["active"])
    if not route_id:
        db.add(r)
    db.flush()
    return r


def remove(db: Session, tenant_id: int, kind: str, rid: int) -> None:
    model = {"zone": GeoZone, "point": GeoPoint, "route": GeoRoute, "site": GeoSite}[kind]
    db.delete(_own(db, model, tenant_id, rid, kind))
    db.flush()


def layers(db: Session, tenant_id: int) -> dict[str, Any]:
    """Everything on the map, for the map page."""
    return {
        "zones": [zone_out(z) for z in db.query(GeoZone).filter(GeoZone.tenant_id == tenant_id).order_by(GeoZone.id)],
        "points": [point_out(p) for p in db.query(GeoPoint).filter(GeoPoint.tenant_id == tenant_id).order_by(GeoPoint.id)],
        "routes": [route_out(r) for r in db.query(GeoRoute).filter(GeoRoute.tenant_id == tenant_id).order_by(GeoRoute.id)],
        "sites": [site_out(s) for s in db.query(GeoSite).filter(GeoSite.tenant_id == tenant_id).order_by(GeoSite.id.desc()).limit(500)],
        "settings": settings_out(settings(db, tenant_id)), "zone_kinds": ZONE_KINDS, "point_kinds": POINT_KINDS, "route_kinds": ROUTE_KINDS,
    }


# ------------------------------------------------------------------ sites

def address_key(address: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (address or "").lower()).strip()[:400]


def place_site(db: Session, tenant_id: int, address: str, lat: float, lon: float, located_by: str = "map", party_id: int | None = None) -> GeoSite:
    key = address_key(address)
    if not key:
        raise ValueError("Say which address the position is for")
    if not (-90 <= float(lat) <= 90 and -180 <= float(lon) <= 180):
        raise ValueError("Latitude is -90..90 and longitude -180..180")
    site = db.query(GeoSite).filter(GeoSite.tenant_id == tenant_id, GeoSite.address_key == key).first()
    if site is None:
        site = GeoSite(tenant_id=tenant_id, address_key=key, address=address.strip()[:400])
        db.add(site)
    site.lat, site.lon, site.located_by, site.located_at = float(lat), float(lon), located_by[:20], utcnow()
    if party_id:
        site.party_id = party_id
    db.flush()
    return site


_FILLER = {"the", "and", "of", "road", "rd", "main", "cross", "layout", "bengaluru", "bangalore", "india", "karnataka", "near", "opp", "block", "phase"}


def _site_like(db: Session, tenant_id: int, key: str) -> GeoSite | None:
    """A site on the map written another way ("Acme Software (5th Block Koramangala)" for "Acme Software, 5th Block
    Koramangala, Bengaluru 560095"): every telling word of what was typed is in its address - and only one site fits."""
    words = {w for w in key.split() if len(w) > 1 and w not in _FILLER}
    if len(words) < 2:
        return None
    fits = [s for s in db.query(GeoSite).filter(GeoSite.tenant_id == tenant_id).all() if words <= set(s.address_key.split())]
    return fits[0] if len(fits) == 1 else None


def locate(db: Session, tenant_id: int, address: str, ask_gis: bool = True) -> GeoSite | None:
    """The site's position: placed or imported before - else asked of the operator's GIS (Integration Hub "GIS_GEOCODE"),
    when an administrator set it up. None when nobody knows yet (place it on the map)."""
    key = address_key(address)
    if not key:
        return None
    site = db.query(GeoSite).filter(GeoSite.tenant_id == tenant_id, GeoSite.address_key == key).first() or _site_like(db, tenant_id, key)
    if site is not None or not ask_gis:
        return site
    from app import capabilities

    try:
        reply = capabilities.service("hub.call")(db, tenant_id, "GIS_GEOCODE", {"address": address}, source="GIS geocode", force_sync=True)
    except Exception:  # noqa: BLE001 - not set up, no match, or the GIS didn't answer: the site waits to be placed on the map
        return None
    body = _reply_body(reply)
    lat, lon = (body or {}).get("lat"), (body or {}).get("lon", (body or {}).get("lng"))
    if lat is None or lon is None:
        return None
    return place_site(db, tenant_id, address, float(lat), float(lon), "gis")


AREA_PARTS = ("locality", "district", "city", "state", "country", "postal_code")


def admin_area(db: Session, tenant_id: int, address: str) -> dict[str, Any]:
    """Where an address is: {"lat", "lon"} and the administrative areas (locality, district, city, state, country, PIN)
    the operator's GIS gives for it (Integration Hub "GIS_GEOCODE"). Falls back to a site already on the map (position
    only). {} when nobody knows. Nothing goes anywhere but the operator's own GIS."""
    if not address_key(address):
        return {}
    from app import capabilities

    try:
        body = _reply_body(capabilities.service("hub.call")(db, tenant_id, "GIS_GEOCODE", {"address": address}, source="GIS geocode",
                                                            force_sync=True)) or {}
    except Exception:  # noqa: BLE001 - not set up, no match, or no answer
        body = {}
    lat, lon = body.get("lat"), body.get("lon", body.get("lng"))
    if lat is not None and lon is not None:
        place_site(db, tenant_id, address, float(lat), float(lon), "gis")
        return {"lat": float(lat), "lon": float(lon), "source": "gis",
                **{k: str(body[k]).strip() for k in AREA_PARTS if body.get(k) not in (None, "")}}
    site = locate(db, tenant_id, address, ask_gis=False)
    return {"lat": site.lat, "lon": site.lon, "source": "map"} if site is not None and site.lat is not None else {}


# ------------------------------------------------------------------ the network graph and the check

def _zones_at(db: Session, tenant_id: int, lat: float, lon: float) -> list[GeoZone]:
    rows = db.query(GeoZone).filter(GeoZone.tenant_id == tenant_id, GeoZone.active.is_(True)).all()
    found = [z for z in rows if inside(json.loads(z.polygon_json or "[]"), lon, lat)]
    return sorted(found, key=lambda z: ZONE_ORDER.index(z.kind) if z.kind in ZONE_ORDER else 99)


def _graph(routes: list[GeoRoute], points: list[GeoPoint]) -> tuple[dict, dict, dict]:
    """Nodes: route vertices (rounded); edges along the routes; each PoP / splice point joined to the nearest vertex
    within SNAP_M. -> (adjacency {node: [(node, metres)]}, coordinates {node: (lon, lat)}, {node: point})."""
    adj: dict[tuple, list] = {}
    coord: dict[tuple, tuple[float, float]] = {}

    def node(p: list[float]) -> tuple:
        key = (round(p[0], 6), round(p[1], 6))
        coord[key] = (p[0], p[1])
        adj.setdefault(key, [])
        return key

    for r in routes:
        line = json.loads(r.points_json or "[]")
        for a, b in zip(line, line[1:]):
            na, nb = node(a), node(b)
            d = distance_m(a[1], a[0], b[1], b[0])
            adj[na].append((nb, d))
            adj[nb].append((na, d))
    at_point: dict[tuple, GeoPoint] = {}
    for p in points:
        best = min(coord, key=lambda k: distance_m(p.lat, p.lon, coord[k][1], coord[k][0]), default=None)
        if best is None:
            continue
        d = distance_m(p.lat, p.lon, coord[best][1], coord[best][0])
        if d <= SNAP_M:
            key = ("point", p.id)
            coord[key] = (p.lon, p.lat)
            adj[key] = [(best, d)]
            adj[best].append((key, d))
            at_point[key] = p
    return adj, coord, at_point


def _nearest_along(db: Session, tenant_id: int, lat: float, lon: float) -> dict[str, Any] | None:
    routes = db.query(GeoRoute).filter(GeoRoute.tenant_id == tenant_id, GeoRoute.active.is_(True), GeoRoute.kind != "proposed").all()
    points = db.query(GeoPoint).filter(GeoPoint.tenant_id == tenant_id, GeoPoint.active.is_(True)).all()
    if not points:
        return None
    straight = min(points, key=lambda p: distance_m(lat, lon, p.lat, p.lon))
    straight_m = distance_m(lat, lon, straight.lat, straight.lon)
    out = {"point": point_out(straight), "straight_m": round(straight_m), "drop_m": round(straight_m), "along_m": 0, "total_m": round(straight_m),
           "path": [[lon, lat], [straight.lon, straight.lat]], "measured": "straight line (no fibre route reaches it)"}
    if not routes:
        return out
    adj, coord, at_point = _graph(routes, points)
    if not at_point:
        return out
    # where the drop meets the network: the nearest point on any route segment
    best = None
    for r in routes:
        line = json.loads(r.points_json or "[]")
        for a, b in zip(line, line[1:]):
            t, plon, plat = _on_segment(a, b, lon, lat)
            d = distance_m(lat, lon, plat, plon)
            if best is None or d < best[0]:
                best = (d, a, b, plon, plat, t)
    drop, a, b, plon, plat, _t = best
    na, nb = (round(a[0], 6), round(a[1], 6)), (round(b[0], 6), round(b[1], 6))
    start = ("entry",)
    coord[start] = (plon, plat)
    adj[start] = [(na, distance_m(plat, plon, a[1], a[0])), (nb, distance_m(plat, plon, b[1], b[0]))]
    # Dijkstra from the entry to the first PoP / splice point
    dist, prev, heap = {start: 0.0}, {}, [(0.0, 0, start)]
    seq = 1
    found = None
    while heap:
        d, _, n = heapq.heappop(heap)
        if d > dist.get(n, math.inf):
            continue
        if n in at_point:
            found = n
            break
        for m, w in adj.get(n, []):
            nd = d + w
            if nd < dist.get(m, math.inf):
                dist[m], prev[m] = nd, n
                heapq.heappush(heap, (nd, seq, m))
                seq += 1
    if found is None:
        return out
    path, n = [], found
    while n is not None:
        path.append(list(coord[n]))
        n = prev.get(n)
    path.reverse()
    along = dist[found]
    return {"point": point_out(at_point[found]), "straight_m": round(distance_m(lat, lon, at_point[found].lat, at_point[found].lon)),
            "drop_m": round(drop), "along_m": round(along), "total_m": round(drop + along), "path": [[lon, lat], *path],
            "measured": "along the fibre route"}


def check_point(db: Session, tenant_id: int, lat: float, lon: float) -> dict[str, Any]:
    s = settings(db, tenant_id)
    zones = _zones_at(db, tenant_id, lat, lon)
    zone = zones[0] if zones else None
    near = _nearest_along(db, tenant_id, lat, lon)
    total = near["total_m"] if near else None
    cost = round(total * s.build_cost_per_m) if total is not None else None
    reasons = []
    if zone is not None and zone.kind == "no_go":
        method, feasible = "not_feasible", False
        reasons.append(f"Inside the no-go zone “{zone.name}”" + (f" ({zone.reason})" if zone.reason else ""))
    elif zone is not None and zone.kind == "partner":
        method, feasible = "partner_last_mile", True
        reasons.append(f"Partner last mile zone “{zone.name}”" + (f" - {zone.partner_name}" if zone.partner_name else ""))
    elif total is not None and total <= s.max_own_build_m:
        method, feasible = ("own_fibre" if zone is not None and zone.kind == "serviceable" else "own_build"), True
        reasons.append(f"{total} m to {near['point']['name'] or near['point']['code'] or near['point']['kind_label']} {near['measured']}"
                       f" - {'serviceable' if method == 'own_fibre' else 'own build'}, about {s.currency} {cost:,}")
    elif near is not None and near["straight_m"] <= s.max_rf_km * 1000:
        method, feasible = "rf", True
        reasons.append(f"{total} m of fibre is beyond own build ({round(s.max_own_build_m)} m) - an RF link from "
                       f"{near['point']['name'] or near['point']['code']} ({near['straight_m']} m away) reaches it")
    else:
        method, feasible = "not_feasible", False
        reasons.append("No PoP or splice point on the map" if near is None else
                       f"{total} m from the nearest point - beyond own build ({round(s.max_own_build_m)} m) and RF ({s.max_rf_km} km)")
    if zone is not None and zone.kind == "build_on_demand" and feasible:
        reasons.append(f"Build-on-demand zone “{zone.name}” - the build cost is quoted to the customer")
    labels = {"own_fibre": "Own fibre", "own_build": "Own build", "partner_last_mile": "Partner last mile", "rf": "RF link", "not_feasible": "Not feasible"}
    return {"lat": lat, "lon": lon, "zone": zone_out(zone) if zone else None, "zones": [zone_out(z) for z in zones[1:]],
            "nearest": near, "build_m": total, "build_cost": cost, "currency": s.currency, "method": method, "method_label": labels[method],
            "feasible": feasible, "detail": "; ".join(reasons)}


def check_site(db: Session, tenant_id: int, address: str) -> dict[str, Any]:
    site = locate(db, tenant_id, address)
    if site is None:
        return {"located": False, "address": address, "feasible": None,
                "detail": f"“{address}” is not on the map yet - place it on the map (GIS page), or set up the Integration Hub operation "
                          "GIS_GEOCODE to ask your GIS"}
    return {"located": True, "address": site.address, "site": site_out(site), **check_point(db, tenant_id, site.lat, site.lon)}


def site_geo(db: Session, tenant_id: int, address: str) -> dict[str, Any]:
    """The site on the map for Presales' network check: its coordinates (placed before, or asked of the operator's GIS)
    and - when the network is kept on the map - its zone, the distance along the fibre to the nearest point and the build
    method. Never raises: a GIS that can't answer leaves the site 'not on the map yet'."""
    if not address_key(address or ""):
        return {"located": False, "map_in_use": False, "detail": "No site address yet"}
    used = in_use(db, tenant_id)
    try:
        if used:
            out = check_site(db, tenant_id, address)
        else:
            site = locate(db, tenant_id, address)
            out = {"located": site is not None, "address": address, "feasible": None,
                   "detail": "" if site is not None else f"“{address}” is not on the map yet - place it on the map (Map & coverage), "
                                                         "or set up the Integration Hub operation GIS_GEOCODE to ask your GIS"}
            if site is not None:
                out.update(site=site_out(site), lat=site.lat, lon=site.lon)
    except Exception:  # noqa: BLE001 - the map is extra information here, never the reason the check fails
        out = {"located": False, "address": address, "feasible": None, "detail": "The GIS couldn't be read just now"}
    site = out.get("site") or {}
    return {**out, "map_in_use": used, "located_by": site.get("located_by", ""),
            "fence_m": settings(db, tenant_id).fence_radius_m if out.get("located") else None}


def feasibility_result(db: Session, tenant_id: int, address: str) -> tuple[str, str] | None:
    """('passed' | 'failed' | 'pending', detail) for the feasibility assessment - None when the map isn't used."""
    if not in_use(db, tenant_id):
        return None
    out = check_site(db, tenant_id, address)
    if not out["located"]:
        return "pending", out["detail"]
    return ("passed" if out["feasible"] else "failed"), f"{out['method_label']}: {out['detail']}"


# ------------------------------------------------------------------ geo-fenced field work

def activity_site(db: Session, tenant_id: int, activity) -> GeoSite | None:
    """Where the job is: the activity's address on the map - else the customer's service address."""
    if (activity.address or "").strip():
        site = locate(db, tenant_id, activity.address, ask_gis=False)
        if site is not None:
            return site
    if activity.party_id:
        site = db.query(GeoSite).filter(GeoSite.tenant_id == tenant_id, GeoSite.party_id == activity.party_id).order_by(GeoSite.id.desc()).first()
        if site is not None:
            return site
        from app.crm_core import feasibility_service

        text, _ = feasibility_service.party_site(db, tenant_id, activity.party_id)
        if text:
            return locate(db, tenant_id, text, ask_gis=False)
    return None


def stamp(db: Session, tenant_id: int, user_id: int | None, activity, event: str, lat: float, lon: float, accuracy_m: float = 0.0) -> GeoStamp:
    if event not in STAMP_EVENTS:
        raise ValueError(f"Event is one of: {', '.join(STAMP_EVENTS)}")
    if not (-90 <= float(lat) <= 90 and -180 <= float(lon) <= 180):
        raise ValueError("The phone's position is not a valid latitude / longitude")
    fence = settings(db, tenant_id).fence_radius_m
    site = activity_site(db, tenant_id, activity)
    dist = distance_m(float(lat), float(lon), site.lat, site.lon) if site is not None else None
    # the phone's own accuracy counts in the engineer's favour, up to the fence itself
    within = None if dist is None else (event == "en_route" or dist <= fence + min(float(accuracy_m or 0), fence))
    row = GeoStamp(tenant_id=tenant_id, activity_id=activity.id, user_id=user_id, event=event, lat=float(lat), lon=float(lon),
                   accuracy_m=float(accuracy_m or 0), distance_m=round(dist, 1) if dist is not None else None, inside=within, fence_m=fence)
    db.add(row)
    if event == "arrived" and activity.actual_start is None:
        activity.actual_start = row.at or utcnow()
    if event == "departed" and activity.actual_end is None:
        activity.actual_end = row.at or utcnow()
    db.flush()
    return row


def stamp_out(s: GeoStamp) -> dict[str, Any]:
    return {"id": s.id, "activity_id": s.activity_id, "event": s.event, "lat": s.lat, "lon": s.lon, "accuracy_m": s.accuracy_m,
            "distance_m": s.distance_m, "inside": s.inside, "fence_m": s.fence_m, "at": s.at.isoformat() if s.at else None,
            "verdict": ("site not on the map - position kept" if s.inside is None else "inside the site fence" if s.inside
                        else f"{round(s.distance_m or 0)} m from the site - outside the {round(s.fence_m)} m fence")}


def stamps(db: Session, tenant_id: int, activity_id: int) -> list[dict[str, Any]]:
    return [stamp_out(s) for s in db.query(GeoStamp).filter(GeoStamp.tenant_id == tenant_id, GeoStamp.activity_id == activity_id)
            .order_by(GeoStamp.id)]


def on_time_arrivals(db: Session, tenant_id: int, activity_ids: list[int]) -> dict[int, dict[str, Any]]:
    """For the performance index: each activity's first arrival - inside the fence or not, and when."""
    out: dict[int, dict[str, Any]] = {}
    if not activity_ids:
        return out
    for s in (db.query(GeoStamp).filter(GeoStamp.tenant_id == tenant_id, GeoStamp.activity_id.in_(activity_ids), GeoStamp.event == "arrived")
              .order_by(GeoStamp.id)):
        out.setdefault(s.activity_id, {"at": s.at, "inside": s.inside, "stamp_id": s.id})
    return out


# ------------------------------------------------------------------ import from the operator's GIS

def import_geojson(db: Session, tenant_id: int, data: dict[str, Any], source: str = "import") -> dict[str, Any]:
    """A GeoJSON FeatureCollection: Polygons are zones (properties.kind: serviceable / build_on_demand / partner / no_go),
    Points are PoPs / splice points (properties.kind), LineStrings are fibre routes. properties.id (or the feature id)
    is the external id: a feature seen before is updated; one of this source not in the file any more is switched off."""
    if not isinstance(data, dict) or data.get("type") != "FeatureCollection":
        raise ValueError("Expected a GeoJSON FeatureCollection")
    counts = {"zones": 0, "points": 0, "routes": 0, "updated": 0, "switched_off": 0, "skipped": 0}
    seen: dict[type, set[str]] = {GeoZone: set(), GeoPoint: set(), GeoRoute: set()}
    adopted_ids: set[tuple[str, int]] = set()  # (table, id) - ids repeat across the three tables

    def _unclaimed(db_: Session, model, tenant: int, column, value: Any):
        """A row drawn by hand or loaded as the sample, with this code / name and no external id yet - the feature is it
        (taken over, not added twice)."""
        if not value:
            return None
        row = db_.query(model).filter(model.tenant_id == tenant, column == str(value), model.external_id == "").first()
        if row is not None:
            adopted_ids.add((model.__tablename__, row.id))
        return row

    for i, f in enumerate(data.get("features") or []):
        geom, props = (f or {}).get("geometry") or {}, (f or {}).get("properties") or {}
        ext = str(props.get("id") or f.get("id") or f"{source}-{i}")[:100]
        gtype, coords = geom.get("type"), geom.get("coordinates")
        try:
            if gtype in ("Polygon", "MultiPolygon"):
                ring = coords[0] if gtype == "Polygon" else coords[0][0]
                kind = props.get("kind") if props.get("kind") in ZONE_KINDS else "serviceable"
                row = db.query(GeoZone).filter(GeoZone.tenant_id == tenant_id, GeoZone.external_id == ext).first() \
                    or _unclaimed(db, GeoZone, tenant_id, GeoZone.name, props.get("name"))
                payload = {"polygon": ring, "kind": kind, "name": props.get("name") or ext, "reason": props.get("reason") or "",
                           "partner_name": props.get("partner") or props.get("partner_name") or "", "active": True}
                row = save_zone(db, tenant_id, payload, row.id if row else None)
                model, key = GeoZone, "zones"
            elif gtype == "Point":
                kind = props.get("kind") if props.get("kind") in POINT_KINDS else "splice"
                row = db.query(GeoPoint).filter(GeoPoint.tenant_id == tenant_id, GeoPoint.external_id == ext).first() \
                    or _unclaimed(db, GeoPoint, tenant_id, GeoPoint.code, props.get("code"))
                payload = {"lat": coords[1], "lon": coords[0], "kind": kind, "code": props.get("code") or ext, "name": props.get("name") or "",
                           "inventory_ref": props.get("inventory_ref") or "", "active": True}
                row = save_point(db, tenant_id, payload, row.id if row else None)
                model, key = GeoPoint, "points"
            elif gtype in ("LineString", "MultiLineString"):
                line = coords if gtype == "LineString" else coords[0]
                kind = props.get("kind") if props.get("kind") in ROUTE_KINDS else "fibre"
                row = db.query(GeoRoute).filter(GeoRoute.tenant_id == tenant_id, GeoRoute.external_id == ext).first() \
                    or _unclaimed(db, GeoRoute, tenant_id, GeoRoute.name, props.get("name"))
                row = save_route(db, tenant_id, {"points": line, "kind": kind, "name": props.get("name") or ext, "active": True}, row.id if row else None)
                model, key = GeoRoute, "routes"
            else:
                counts["skipped"] += 1
                continue
        except (ValueError, TypeError, IndexError):
            counts["skipped"] += 1
            continue
        if (row.source == source and row.external_id == ext) or (model.__tablename__, row.id) in adopted_ids:
            counts["updated"] += 1
        else:
            counts[key] += 1
        row.source, row.external_id = source, ext
        seen[model].add(ext)
    for model, exts in seen.items():
        for row in db.query(model).filter(model.tenant_id == tenant_id, model.source == source, model.active.is_(True)):
            if row.external_id not in exts:
                row.active = False
                counts["switched_off"] += 1
    db.flush()
    return counts


# ------------------------------------------------------------------ a sample map, when asked for

# the sample network's sites (inventory_service.load_sample) at their places in Bangalore - placeholder positions
_BLR_POINTS = [
    ("pop", "BLR-EX-01", "Bangalore Koramangala exchange", 12.9352, 77.6245),
    ("pop", "BLR-EX-02", "Bangalore Indiranagar exchange", 12.9719, 77.6412),
    ("cabinet", "BLR-CAB-17", "Koramangala 5th block cabinet", 12.9348, 77.6188),
    ("pop", "BLR-RS-01", "Koramangala cell site", 12.9330, 77.6290),
    ("splice", "BLR-SP-01", "Sony World junction splice", 12.9370, 77.6270),
    ("splice", "BLR-SP-02", "BTM Layout splice", 12.9166, 77.6101),
    ("splice", "BLR-SP-03", "HSR Layout splice", 12.9116, 77.6474),
    ("splice", "BLR-SP-04", "Ejipura splice", 12.9450, 77.6280),
    ("splice", "BLR-SP-05", "Domlur splice", 12.9610, 77.6387),
]
_BLR_ROUTES = [
    ("Koramangala - BTM ring", [[77.6245, 12.9352], [77.6270, 12.9370], [77.6188, 12.9348], [77.6140, 12.9260], [77.6101, 12.9166]]),
    ("Koramangala - HSR feeder", [[77.6245, 12.9352], [77.6350, 12.9230], [77.6474, 12.9116]]),
    ("Koramangala - Indiranagar backbone", [[77.6245, 12.9352], [77.6280, 12.9450], [77.6387, 12.9610], [77.6412, 12.9719]]),
    ("Koramangala cell site backhaul", [[77.6245, 12.9352], [77.6290, 12.9330]]),
]
_BLR_ZONES = [
    ("Koramangala - HSR - BTM", "serviceable", "", "", [[77.600, 12.905], [77.655, 12.905], [77.655, 12.945], [77.600, 12.945]]),
    ("Indiranagar - Domlur", "serviceable", "", "", [[77.630, 12.955], [77.655, 12.955], [77.655, 12.985], [77.630, 12.985]]),
    ("Ejipura - Viveknagar", "build_on_demand", "", "", [[77.615, 12.945], [77.640, 12.945], [77.640, 12.955], [77.615, 12.955]]),
    ("Whitefield", "partner", "", "Sai Netlink", [[77.730, 12.950], [77.770, 12.950], [77.770, 12.990], [77.730, 12.990]]),
    ("HAL airport", "no_go", "defence (HAL airport)", "", [[77.656, 12.940], [77.680, 12.940], [77.680, 12.965], [77.656, 12.965]]),
]
_BLR_SITES = [
    ("Acme Software, 5th Block Koramangala, Bengaluru 560095", 12.9342, 77.6172),
    ("Beta Networks, Sector 2 HSR Layout, Bengaluru 560102", 12.9108, 77.6440),
    ("Zeta Labs, Domlur Layout, Bengaluru 560071", 12.9600, 77.6372),
    ("Gamma Pharma, Old Airport Road, Bengaluru 560017", 12.9560, 77.6660),
    ("Delta Retail, ITPL Main Road Whitefield, Bengaluru 560066", 12.9860, 77.7320),
    ("Omega Foods, Ejipura Main Road, Bengaluru 560047", 12.9480, 77.6270),
    ("Sigma Telecom, Electronic City Phase 1, Bengaluru 560100", 12.8452, 77.6602),
]


def sample_network() -> dict[str, list]:
    """The sample map's network - what the simulated GIS (integration/stub_gis.py) serves as its own."""
    return {"points": list(_BLR_POINTS), "routes": list(_BLR_ROUTES), "zones": list(_BLR_ZONES)}


def load_sample(db: Session, tenant_id: int) -> dict[str, Any]:
    """The sample network's sites on the map of Bangalore - zones (serviceable, build on demand, a partner's, a no-go),
    the exchanges, cabinet and cell site as PoPs, splice points, fibre routes between them and a few customer sites -
    each kind of feasibility answer to try. Placeholder positions, loaded only when an administrator asks."""
    if db.query(GeoPoint.id).filter(GeoPoint.tenant_id == tenant_id, GeoPoint.code == "BLR-EX-01").first():
        raise ValueError("The Bangalore sample map is already loaded")
    rows: list[Any] = []
    for kind, code, name, lat, lon in _BLR_POINTS:
        rows.append(save_point(db, tenant_id, {"kind": kind, "code": code, "name": name, "lat": lat, "lon": lon, "inventory_ref": code}))
    for name, line in _BLR_ROUTES:
        rows.append(save_route(db, tenant_id, {"name": name, "kind": "fibre", "points": line}))
    for name, kind, reason, partner, ring in _BLR_ZONES:
        rows.append(save_zone(db, tenant_id, {"name": name, "kind": kind, "reason": reason, "partner_name": partner, "polygon": ring}))
    for row in rows:
        row.source = "sample"  # a GIS sync (source "gis") never switches these off; delete them on the map when done
    for address, lat, lon in _BLR_SITES:
        place_site(db, tenant_id, address, lat, lon, "map")
    settings(db, tenant_id).currency = "INR"
    db.flush()
    return {"points": len(_BLR_POINTS), "routes": len(_BLR_ROUTES), "zones": len(_BLR_ZONES), "sites": len(_BLR_SITES),
            "try": [a for a, _, _ in _BLR_SITES]}


def _reply_body(reply: Any) -> Any:
    """What the system answered: the Hub's call result carries it as "reply" (a request-reply operation)."""
    if isinstance(reply, dict) and "reply" in reply:
        return reply["reply"]
    return reply


def connect_simulated(db: Session, tenant_id: int) -> dict[str, Any]:
    """Connects the simulated GIS (Integration Hub -> Simulated systems): its connection and the two operations this
    page calls (GIS_GEOCODE, GIS_FEATURES) - so geocoding and Sync work end to end, every exchange in the Hub's message
    log. Swap it for the real GIS by pointing the connection's base URL and the operations' paths at it."""
    from app.integration import stub_systems
    from app.models.integration_hub import HubOperation

    conn = stub_systems._connection(db, tenant_id, "stub_gis")
    conn.is_active = True
    added = []
    for code in ("GIS_GEOCODE", "GIS_FEATURES"):
        system, name, method, path, pattern, what = stub_systems.OPERATIONS[code]
        op = db.query(HubOperation).filter(HubOperation.tenant_id == tenant_id, HubOperation.code == code).first()
        if op is None:
            op = HubOperation(tenant_id=tenant_id, code=code)
            db.add(op)
            added.append(code)
        op.connection_id, op.name, op.description = conn.id, name, f"{what} (simulated {stub_systems.SYSTEMS[system]['name']})"
        op.protocol, op.method, op.path, op.pattern, op.mode, op.reply_via, op.is_active = "rest", method, path, pattern, "sync", "response", True
    s = settings(db, tenant_id)
    s.gis_url = conn.base_url + "/wfs"
    db.flush()
    return {"connection": conn.name, "operations": ["GIS_GEOCODE", "GIS_FEATURES"], "added": added, "base_url": conn.base_url}


def sync_from_gis(db: Session, tenant_id: int) -> dict[str, Any]:
    """Pull zones, points and routes from the operator's GIS (Integration Hub operation "GIS_FEATURES" - a WFS GetFeature
    or REST call answering GeoJSON) and import them as source "gis"."""
    from app import capabilities

    s = settings(db, tenant_id)
    try:
        reply = capabilities.service("hub.call")(db, tenant_id, "GIS_FEATURES", {"url": s.gis_url}, source="GIS sync", force_sync=True)
    except Exception as exc:  # noqa: BLE001
        s.sync_note = f"Not synced: {exc}"[:400]
        db.flush()
        raise ValueError(f"The GIS couldn't be read - set up the Integration Hub operation “GIS_FEATURES” ({exc})") from exc
    if reply.get("simulated"):
        raise ValueError("Nothing is sent during a rehearsal - sync for real")
    body = _reply_body(reply)
    if not isinstance(body, dict) or body.get("type") != "FeatureCollection":
        raise ValueError("The GIS operation is simulated - point it at your GIS in the Integration Hub first")
    counts = import_geojson(db, tenant_id, body, "gis")
    s.last_sync_at, s.sync_note = utcnow(), f"{counts['zones']} zones, {counts['points']} points, {counts['routes']} routes added; " \
                                            f"{counts['updated']} updated; {counts['switched_off']} switched off"
    db.flush()
    return counts
