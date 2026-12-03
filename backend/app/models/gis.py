"""GIS & geo-fencing (crm_core/gis_service.py) - feasibility on the map and field work checked against the site.

zones      serviceable / build-on-demand / partner last-mile / no-go polygons (RoW, defence, heritage) - drawn on the
           map or imported from the operator's GIS (GeoJSON, WFS)
points     PoPs, splice points, aggregation switches - where a site is connected from
routes     fibre routes / ducts as polylines - distance to a site is measured along them
sites      a customer site's position (geocoded, imported, or placed on the map), by its address
stamps     an engineer's en-route / arrival / departure location, checked against the site's geo-fence
settings   fence radius, build cost per metre, how far own build goes, the GIS it syncs from

Coordinates are WGS84 longitude/latitude; polygons and lines are [[lon, lat], ...] as in GeoJSON.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.timeutils import utcnow

ZONE_KINDS = {"serviceable": "Serviceable", "build_on_demand": "Build on demand", "partner": "Partner last mile", "no_go": "No-go"}
POINT_KINDS = {"pop": "PoP", "splice": "Splice point", "agg_switch": "Aggregation switch", "olt": "OLT", "cabinet": "Cabinet"}
ROUTE_KINDS = {"fibre": "Fibre route", "duct": "Duct", "proposed": "Proposed"}
STAMP_EVENTS = ("en_route", "arrived", "departed")


class GeoZone(Base):
    __tablename__ = "geo_zones"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(150))
    kind: Mapped[str] = mapped_column(String(20), default="serviceable")
    reason: Mapped[str] = mapped_column(String(150), default="")  # a no-go zone's why (RoW, defence, heritage)
    partner_name: Mapped[str] = mapped_column(String(150), default="")  # a partner zone's last-mile partner
    polygon_json: Mapped[str] = mapped_column(Text, default="[]")
    source: Mapped[str] = mapped_column(String(20), default="manual")  # manual / import / gis
    external_id: Mapped[str] = mapped_column(String(100), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class GeoPoint(Base):
    __tablename__ = "geo_points"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20), default="splice")
    code: Mapped[str] = mapped_column(String(60), default="")
    name: Mapped[str] = mapped_column(String(150), default="")
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    inventory_ref: Mapped[str] = mapped_column(String(100), default="")  # the network-inventory item it is (identifier)
    source: Mapped[str] = mapped_column(String(20), default="manual")
    external_id: Mapped[str] = mapped_column(String(100), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class GeoRoute(Base):
    __tablename__ = "geo_routes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    name: Mapped[str] = mapped_column(String(150), default="")
    kind: Mapped[str] = mapped_column(String(20), default="fibre")
    points_json: Mapped[str] = mapped_column(Text, default="[]")
    length_m: Mapped[float] = mapped_column(Float, default=0.0)
    source: Mapped[str] = mapped_column(String(20), default="manual")
    external_id: Mapped[str] = mapped_column(String(100), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class GeoSite(Base):
    __tablename__ = "geo_sites"
    __table_args__ = (UniqueConstraint("tenant_id", "address_key", name="uq_geo_sites_address"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    address_key: Mapped[str] = mapped_column(String(400))
    address: Mapped[str] = mapped_column(String(400), default="")
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    party_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    located_by: Mapped[str] = mapped_column(String(20), default="map")  # map / gis / import / field
    located_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class GeoStamp(Base):
    __tablename__ = "geo_stamps"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    activity_id: Mapped[int] = mapped_column(Integer, index=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    event: Mapped[str] = mapped_column(String(20))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    accuracy_m: Mapped[float] = mapped_column(Float, default=0.0)
    distance_m: Mapped[float | None] = mapped_column(Float, nullable=True)  # from the site; None when the site isn't on the map
    inside: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    fence_m: Mapped[float] = mapped_column(Float, default=150.0)
    at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)


class GeoSettings(Base):
    __tablename__ = "geo_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), unique=True)
    fence_radius_m: Mapped[float] = mapped_column(Float, default=150.0)
    build_cost_per_m: Mapped[float] = mapped_column(Float, default=850.0)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    max_own_build_m: Mapped[float] = mapped_column(Float, default=1000.0)  # beyond it: partner last mile or RF
    max_rf_km: Mapped[float] = mapped_column(Float, default=5.0)  # an RF link from a PoP reaches this far
    gis_url: Mapped[str] = mapped_column(String(400), default="")  # the operator's GIS (WFS / REST) - synced through the Integration Hub
    last_sync_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    sync_note: Mapped[str] = mapped_column(String(400), default="")
    # The base map under the operator's layers (streets / satellite). Only the map area on screen is asked of the provider;
    # customers, sites and the network are drawn on top in the browser. osm | google_roadmap | google_satellite |
    # google_hybrid | google_terrain | custom (the operator's own tile server) | none
    basemap: Mapped[str] = mapped_column(String(30), default="osm", server_default="osm")
    basemap_key: Mapped[str] = mapped_column(String(200), default="", server_default="")  # a Google Maps browser key (restrict it to this site)
    basemap_url: Mapped[str] = mapped_column(String(400), default="", server_default="")  # custom: https://tiles.example.in/{z}/{x}/{y}.png
    basemap_attribution: Mapped[str] = mapped_column(String(200), default="", server_default="")
