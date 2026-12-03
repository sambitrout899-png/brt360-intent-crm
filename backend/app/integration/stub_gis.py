"""The simulated GIS (Integration Hub -> Simulated systems -> "GIS (Smallworld / PostGIS)") - what the operator's own
GIS would answer the two operations BRT 360 calls:

  GIS_GEOCODE   POST /geocode {"address"} -> {"lat", "lon", "matched", "precision", "confidence"} - from a Bangalore
                gazetteer (localities and PIN codes); an address it doesn't know -> 404, as a real geocoder says "no match"
  GIS_FEATURES  GET /wfs?service=WFS&request=GetFeature&outputFormat=application/json -> a GeoJSON FeatureCollection:
                serviceable / build-on-demand / partner / no-go zones, PoPs, splice points and fibre routes of the
                Bangalore network - the sample map's, plus a few features only the GIS has (Jayanagar), so a sync shows
                what it adds

Positions are placeholders. Swapping it for the real GIS is the Hub connection's base URL and the two operations'
paths - nothing in BRT 360 changes.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

# locality -> (lat, lon, PIN codes) - centroids, placeholder precision
GAZETTEER: dict[str, tuple[float, float, tuple[str, ...]]] = {
    "5th block koramangala": (12.9342, 77.6172, ("560095",)),
    "koramangala": (12.9352, 77.6245, ("560034", "560095")),
    "hsr layout": (12.9116, 77.6474, ("560102",)),
    "btm layout": (12.9166, 77.6101, ("560076", "560029")),
    "indiranagar": (12.9719, 77.6412, ("560038",)),
    "domlur": (12.9610, 77.6387, ("560071",)),
    "ejipura": (12.9450, 77.6280, ("560047",)),
    "viveknagar": (12.9500, 77.6250, ("560047",)),
    "itpl": (12.9860, 77.7320, ()),
    "whitefield": (12.9698, 77.7500, ("560066",)),
    "electronic city": (12.8452, 77.6602, ("560100",)),
    "old airport road": (12.9560, 77.6660, ("560017",)),
    "mg road": (12.9756, 77.6066, ("560001",)),
    "jayanagar": (12.9250, 77.5938, ("560041", "560011")),
    "marathahalli": (12.9591, 77.6974, ("560037",)),
    "bellandur": (12.9304, 77.6784, ("560103",)),
    "sarjapur road": (12.9100, 77.6850, ("560035",)),
    "hebbal": (13.0358, 77.5970, ("560024",)),
    "yelahanka": (13.1007, 77.5963, ("560064",)),
    "peenya": (13.0285, 77.5197, ("560058",)),
}


def _norm(text: str) -> str:
    return " " + re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip() + " "


def geocode(address: str) -> tuple[int, dict[str, Any]]:
    """(HTTP status, body) for an address: its locality's position, set a little apart per address (the same address
    always lands on the same spot) - or 404 when the gazetteer has no match."""
    text = _norm(address)
    hit = next(((name, v) for name, v in sorted(GAZETTEER.items(), key=lambda kv: -len(kv[0])) if f" {name} " in text), None)
    precision = "locality"
    if hit is None:
        pin = next((p for p in re.findall(r"\b(5\d{5})\b", text)), None)
        hit = next(((name, v) for name, v in GAZETTEER.items() if pin and pin in v[2]), None)
        precision = "pincode"
    if hit is None:
        return 404, {"code": "404", "reason": "Not Found", "message": f"No match in the GIS gazetteer for '{address.strip()[:120]}'", "@type": "Error"}
    name, (lat, lon, _pins) = hit
    digest = hashlib.sha1(text.encode()).digest()
    dlat = (digest[0] / 255 - 0.5) * 0.004  # within ~200 m of the locality's centre
    dlon = (digest[1] / 255 - 0.5) * 0.004
    pin = next((p for p in re.findall(r"\b(5\d{5})\b", text)), None) or (_pins[0] if _pins else "")
    return 200, {"lat": round(lat + dlat, 6), "lon": round(lon + dlon, 6), "matched": name.title(), "precision": precision,
                 "confidence": 0.82 if precision == "locality" else 0.6, "source": "Simulated GIS gazetteer (Bangalore)", "crs": "EPSG:4326",
                 # the administrative areas, as a geocoder's address components give them
                 "locality": name.title(), "district": "Bengaluru Urban", "city": "Bengaluru", "state": "Karnataka", "country": "India",
                 "postal_code": pin}


# what the GIS has on top of the sample map
_GIS_ONLY_POINTS = [("pop", "BLR-EX-03", "Bangalore Jayanagar exchange", 12.9250, 77.5938), ("splice", "BLR-SP-06", "Jayanagar 9th block splice", 12.9200, 77.6020)]
_GIS_ONLY_ROUTES = [("Jayanagar - BTM link", [[77.5938, 12.9250], [77.6020, 12.9200], [77.6101, 12.9166]])]
_GIS_ONLY_ZONES = [
    ("Jayanagar", "serviceable", "", "", [[77.580, 12.915], [77.605, 12.915], [77.605, 12.940], [77.580, 12.940]]),
    ("Lalbagh", "no_go", "heritage (Lalbagh botanical garden)", "", [[77.580, 12.945], [77.592, 12.945], [77.592, 12.957], [77.580, 12.957]]),
]


def features() -> dict[str, Any]:
    """The network as the GIS keeps it - a WFS GetFeature answer (GeoJSON)."""
    from app import capabilities

    sample = capabilities.service("gis.sample_network")()  # the sample map's network (crm_core/gis_service.py)
    out: list[dict[str, Any]] = []
    for kind, code, name, lat, lon in [*sample["points"], *_GIS_ONLY_POINTS]:
        out.append({"type": "Feature", "id": f"GIS-PT-{code}", "geometry": {"type": "Point", "coordinates": [lon, lat]},
                    "properties": {"id": f"GIS-PT-{code}", "kind": kind, "code": code, "name": name, "inventory_ref": code}})
    for i, (name, line) in enumerate([*sample["routes"], *_GIS_ONLY_ROUTES], start=1):
        out.append({"type": "Feature", "id": f"GIS-RT-{i:03d}", "geometry": {"type": "LineString", "coordinates": line},
                    "properties": {"id": f"GIS-RT-{i:03d}", "kind": "fibre", "name": name}})
    for i, (name, kind, reason, partner, ring) in enumerate([*sample["zones"], *_GIS_ONLY_ZONES], start=1):
        out.append({"type": "Feature", "id": f"GIS-ZN-{i:03d}", "geometry": {"type": "Polygon", "coordinates": [[*ring, ring[0]]]},
                    "properties": {"id": f"GIS-ZN-{i:03d}", "kind": kind, "name": name, "reason": reason, "partner": partner}})
    return {"type": "FeatureCollection", "name": "network", "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
            "numberMatched": len(out), "numberReturned": len(out), "features": out}


def answer(method: str, url: str, request: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    if "/geocode" in url:
        return geocode(str(request.get("address") or request.get("q") or ""))
    if "/wfs" in url or "GetFeature" in url:
        return 200, features()
    return 404, {"code": "404", "reason": "Not Found", "message": f"The GIS has no '{url.split('?')[0].rsplit('/', 1)[-1]}' service", "@type": "Error"}
