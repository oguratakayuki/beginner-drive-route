"""練習シーンの候補地（practice_spots）を作る（ステップ3c 手順10）。

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geometry
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "practice_spots",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("osm_type", sa.String(8), nullable=False),
        sa.Column("osm_id", sa.BigInteger, nullable=False),
        sa.Column("name", sa.String(200)),
        sa.Column("area_m2", sa.Float),
        sa.Column("geom", Geometry("POINT", srid=4326, spatial_index=False), nullable=False),
        sa.Column("tags", JSONB, nullable=False),
        sa.UniqueConstraint("kind", "osm_type", "osm_id", name="uq_practice_spots_osm"),
    )
    op.create_index("ix_practice_spots_geom", "practice_spots", ["geom"], postgresql_using="gist")


def downgrade() -> None:
    op.drop_index("ix_practice_spots_geom", table_name="practice_spots")
    op.drop_table("practice_spots")
