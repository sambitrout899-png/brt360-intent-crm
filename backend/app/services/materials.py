"""The materials service: Material Management (/api/materials) - materials, locations, stock, serials, purchasing and
the materials of every order journey. A functional module of its own (licence "material_management"), like Training.

With SPLIT_SERVICES naming "materials" the main API leaves these routes out, the materials container serves them
(BRT_SERVICE=materials, app/services/split_app.py) and the web container sends /api/materials there (frontend/nginx.conf).
The order journeys reach it through app/capabilities.py (materials.order_event ...) - in the same database, so a
reservation is made in the same transaction as the order step that asks for it.
"""

from __future__ import annotations

from fastapi import APIRouter

PREFIXES = ("/api/materials",)


def routers() -> list[APIRouter]:
    from app.experience import routes_materials

    return [routes_materials.router]
