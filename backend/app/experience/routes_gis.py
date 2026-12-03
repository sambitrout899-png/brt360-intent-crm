"""GIS & geo-fencing (crm_core/gis_service.py) - page "gis", part of Telecom CRM.

  GET  /api/gis/layers                      zones, points, routes, placed sites and the settings - the map
  POST/PATCH/DELETE /api/gis/zones[/{id}]   serviceable / build-on-demand / partner / no-go polygons (admins)
  POST/PATCH/DELETE /api/gis/points[/{id}]  PoPs, splice points, switches (admins)
  POST/PATCH/DELETE /api/gis/routes[/{id}]  fibre routes and ducts (admins)
  POST /api/gis/import                      a GeoJSON FeatureCollection from the operator's GIS (admins)
  POST /api/gis/sync                        pull it from the GIS through the Integration Hub ("GIS_FEATURES") (admins)
  GET/PUT /api/gis/settings                 fence radius, build cost per metre, own-build and RF reach (PUT: admins)
  POST /api/gis/sites                       place a site (an address) on the map
  DELETE /api/gis/sites/{id}
  POST /api/gis/check                       feasibility at a point or an address: zone, nearest PoP along the route, cost, method
  POST /api/gis/activities/{id}/stamp       the engineer's en route / arrived / departed, checked against the site fence
  GET  /api/gis/activities/{id}/stamps
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.access import require_page
from app.auth import get_current_user, require_roles
from app.crm_core import gis_service as gis
from app.db import get_db
from app.models.auth import User, UserRole
from app.tenancy import get_current_tenant_id

router = APIRouter(prefix="/api/gis", tags=["gis"], dependencies=[Depends(require_roles(UserRole.admin, UserRole.agent))])
_PAGE = [Depends(require_page("gis", "field", "pipeline", "inventory"))]
_ADMIN = [Depends(require_roles(UserRole.admin)), Depends(require_page("gis"))]


def _bad(exc: ValueError) -> HTTPException:
    return HTTPException(400, str(exc))


class ZoneIn(BaseModel):
    name: str | None = Field(default=None, max_length=150)
    kind: str | None = None
    reason: str | None = Field(default=None, max_length=150)
    partner_name: str | None = Field(default=None, max_length=150)
    polygon: list[list[float]] | None = Field(default=None, max_length=5000)
    active: bool | None = None


class PointIn(BaseModel):
    kind: str | None = None
    code: str | None = Field(default=None, max_length=60)
    name: str | None = Field(default=None, max_length=150)
    lat: float | None = None
    lon: float | None = None
    inventory_ref: str | None = Field(default=None, max_length=100)
    active: bool | None = None


class RouteIn(BaseModel):
    name: str | None = Field(default=None, max_length=150)
    kind: str | None = None
    points: list[list[float]] | None = Field(default=None, max_length=20000)
    active: bool | None = None


class SiteIn(BaseModel):
    address: str = Field(min_length=3, max_length=400)
    lat: float
    lon: float
    party_id: int | None = None


class CheckIn(BaseModel):
    address: str | None = Field(default=None, max_length=400)
    lat: float | None = None
    lon: float | None = None


class StampIn(BaseModel):
    event: str = Field(pattern="^(en_route|arrived|departed)$")
    lat: float
    lon: float
    accuracy_m: float = Field(default=0, ge=0, le=100000)


class SettingsIn(BaseModel):
    fence_radius_m: float | None = Field(default=None, ge=10, le=10000)
    build_cost_per_m: float | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, max_length=3)
    max_own_build_m: float | None = Field(default=None, ge=0)
    max_rf_km: float | None = Field(default=None, ge=0, le=200)
    gis_url: str | None = Field(default=None, max_length=400)
    basemap: str | None = Field(default=None, max_length=30)
    basemap_key: str | None = Field(default=None, max_length=200)
    basemap_url: str | None = Field(default=None, max_length=400)
    basemap_attribution: str | None = Field(default=None, max_length=200)


@router.get("/layers", dependencies=_PAGE)
def layers(db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    return gis.layers(db, tenant_id)


def _save(fn, db: Session, tenant_id: int, body: BaseModel, rid: int | None = None) -> dict[str, Any]:
    try:
        row = fn(db, tenant_id, body.model_dump(exclude_none=True), rid)
    except ValueError as exc:
        db.rollback()
        raise _bad(exc)
    db.commit()
    return row


@router.post("/zones", dependencies=_ADMIN, status_code=201)
def add_zone(body: ZoneIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    return gis.zone_out(_save(gis.save_zone, db, tenant_id, body))


@router.patch("/zones/{zone_id}", dependencies=_ADMIN)
def edit_zone(zone_id: int, body: ZoneIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    return gis.zone_out(_save(gis.save_zone, db, tenant_id, body, zone_id))


@router.post("/points", dependencies=_ADMIN, status_code=201)
def add_point(body: PointIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    return gis.point_out(_save(gis.save_point, db, tenant_id, body))


@router.patch("/points/{point_id}", dependencies=_ADMIN)
def edit_point(point_id: int, body: PointIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    return gis.point_out(_save(gis.save_point, db, tenant_id, body, point_id))


@router.post("/routes", dependencies=_ADMIN, status_code=201)
def add_route(body: RouteIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    return gis.route_out(_save(gis.save_route, db, tenant_id, body))


@router.patch("/routes/{route_id}", dependencies=_ADMIN)
def edit_route(route_id: int, body: RouteIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    return gis.route_out(_save(gis.save_route, db, tenant_id, body, route_id))


@router.delete("/{kind}/{rid}", dependencies=_ADMIN, status_code=204)
def delete(kind: str, rid: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> None:
    kinds = {"zones": "zone", "points": "point", "routes": "route", "sites": "site"}
    if kind not in kinds:
        raise HTTPException(404, "Not found")
    try:
        gis.remove(db, tenant_id, kinds[kind], rid)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    db.commit()


@router.post("/import", dependencies=_ADMIN)
def import_geojson(body: dict[str, Any], db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    try:
        counts = gis.import_geojson(db, tenant_id, body, "import")
    except ValueError as exc:
        db.rollback()
        raise _bad(exc)
    db.commit()
    return counts


@router.post("/sample", dependencies=_ADMIN)
def load_sample(db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    """The Bangalore sample map (the Inventory sample network's sites, routes, zones and customer sites) - on request."""
    try:
        out = gis.load_sample(db, tenant_id)
    except ValueError as exc:
        db.rollback()
        raise _bad(exc)
    db.commit()
    return out


@router.post("/connect-simulated", dependencies=_ADMIN)
def connect_simulated(db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    """Connects the simulated GIS in the Integration Hub (geocoding and the network's features) - on request."""
    out = gis.connect_simulated(db, tenant_id)
    db.commit()
    return out


@router.post("/sync", dependencies=_ADMIN)
def sync(db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    try:
        counts = gis.sync_from_gis(db, tenant_id)
    except ValueError as exc:
        db.commit()  # keep the "not synced" note
        raise _bad(exc)
    db.commit()
    return counts


@router.get("/settings", dependencies=_PAGE)
def get_settings(db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    out = gis.settings_out(gis.settings(db, tenant_id))
    db.commit()
    return out


@router.put("/settings", dependencies=_ADMIN)
def put_settings(body: SettingsIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    try:
        out = gis.settings_out(gis.save_settings(db, tenant_id, body.model_dump(exclude_none=True)))
    except ValueError as exc:
        db.rollback()
        raise HTTPException(400, str(exc)) from exc
    db.commit()
    return out


@router.get("/basemap")
def basemap(db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    """The base map every map in the app draws under its layers (streets / satellite) - any signed-in user's map needs it."""
    s = db.query(gis.GeoSettings).filter(gis.GeoSettings.tenant_id == tenant_id).first()
    return gis.basemap_out(s) if s is not None else {"basemap": "osm", "basemap_key": "", "basemap_url": "", "basemap_attribution": "",
                                                     "basemaps": gis.BASEMAPS}


@router.post("/sites", dependencies=_PAGE, status_code=201)
def place_site(body: SiteIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    try:
        site = gis.place_site(db, tenant_id, body.address, body.lat, body.lon, "map", body.party_id)
    except ValueError as exc:
        raise _bad(exc)
    out = gis.site_out(site)
    db.commit()
    return out


@router.post("/check", dependencies=_PAGE)
def check(body: CheckIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    if body.lat is not None and body.lon is not None:
        out = {"located": True, **gis.check_point(db, tenant_id, body.lat, body.lon)}
    elif body.address:
        out = gis.check_site(db, tenant_id, body.address)
    else:
        raise HTTPException(422, "Give an address, or a latitude and longitude")
    db.commit()  # a site the GIS placed is kept
    return out


def _activity(db: Session, tenant_id: int, activity_id: int):
    from app.models.field_service import FsActivity

    a = db.get(FsActivity, activity_id)
    if a is None or a.tenant_id != tenant_id:
        raise HTTPException(404, f"No field activity #{activity_id}")
    return a


@router.post("/activities/{activity_id}/stamp", dependencies=[Depends(require_page("field"))])
def stamp(activity_id: int, body: StampIn, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id),
          user: User = Depends(get_current_user)) -> dict[str, Any]:
    try:
        row = gis.stamp(db, tenant_id, user.id, _activity(db, tenant_id, activity_id), body.event, body.lat, body.lon, body.accuracy_m)
    except ValueError as exc:
        raise _bad(exc)
    out = gis.stamp_out(row)
    db.commit()
    return out


@router.get("/activities/{activity_id}/stamps", dependencies=[Depends(require_page("field", "gis"))])
def stamps(activity_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> list[dict[str, Any]]:
    _activity(db, tenant_id, activity_id)
    return gis.stamps(db, tenant_id, activity_id)


@router.get("/activities/{activity_id}/site", dependencies=[Depends(require_page("field", "gis"))])
def activity_site(activity_id: int, db: Session = Depends(get_db), tenant_id: int = Depends(get_current_tenant_id)) -> dict[str, Any]:
    """Where the job is and its geo-fence - for the engineer's map. located=False when the site isn't on the map."""
    site = gis.activity_site(db, tenant_id, _activity(db, tenant_id, activity_id))
    fence = gis.settings(db, tenant_id).fence_radius_m
    db.commit()
    if site is None:
        return {"located": False, "fence_m": fence}
    return {"located": True, "lat": site.lat, "lon": site.lon, "address": site.address, "fence_m": fence}
