"""GIS base map - the streets / satellite map under the operator's layers (app/models/gis.py GeoSettings).

- geo_settings.basemap: osm | google_roadmap | google_satellite | google_hybrid | google_terrain | custom | none
- geo_settings.basemap_key: a Google Maps browser key (Map Tiles API)
- geo_settings.basemap_url / basemap_attribution: the operator's own tile server

Revision ID: a1b3c5d7e9f2
Revises: e6a8c0e2b4d7
Create Date: 2026-12-01
"""

import sqlalchemy as sa
from alembic import op

revision = "a1b3c5d7e9f2"
down_revision = "e6a8c0e2b4d7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("geo_settings") as batch:
        batch.add_column(sa.Column("basemap", sa.String(30), nullable=False, server_default="osm"))
        batch.add_column(sa.Column("basemap_key", sa.String(200), nullable=False, server_default=""))
        batch.add_column(sa.Column("basemap_url", sa.String(400), nullable=False, server_default=""))
        batch.add_column(sa.Column("basemap_attribution", sa.String(200), nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("geo_settings") as batch:
        for col in ("basemap_attribution", "basemap_url", "basemap_key", "basemap"):
            batch.drop_column(col)
