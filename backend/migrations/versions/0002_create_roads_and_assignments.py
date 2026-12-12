"""道路（road_nodes, road_edges）と、事故の割り当て結果（accident_assignments）のテーブルを作る。

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-12

設計書 step3 §5.2 の②（道路への割り当て）で使う。
道路はルート探索用のグラフ（メモリ）の写しで、「最寄りの交差点・道路区間」を
PostGIS の空間インデックスで検索するために置く。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geometry

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "road_nodes",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=False),
        sa.Column("street_count", sa.SmallInteger, nullable=False),
        sa.Column("geom", Geometry("POINT", srid=4326, spatial_index=False), nullable=False),
    )
    op.create_index("ix_road_nodes_geom", "road_nodes", ["geom"], postgresql_using="gist")

    op.create_table(
        "road_edges",
        sa.Column("u", sa.BigInteger, primary_key=True, autoincrement=False),
        sa.Column("v", sa.BigInteger, primary_key=True, autoincrement=False),
        sa.Column("key", sa.SmallInteger, primary_key=True, autoincrement=False),
        sa.Column("highway", sa.String(64), nullable=False),
        sa.Column("length_m", sa.Float, nullable=False),
        sa.Column("geom", Geometry("LINESTRING", srid=4326, spatial_index=False), nullable=False),
    )
    op.create_index("ix_road_edges_geom", "road_edges", ["geom"], postgresql_using="gist")

    op.create_table(
        "accident_assignments",
        sa.Column(
            "accident_id",
            sa.Integer,
            sa.ForeignKey("accidents.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("target", sa.String(4), nullable=False),
        sa.Column("node_id", sa.BigInteger),
        sa.Column("u", sa.BigInteger),
        sa.Column("v", sa.BigInteger),
        sa.Column("key", sa.SmallInteger),
        sa.Column("distance_m", sa.Float, nullable=False),
        sa.CheckConstraint(
            "(target = 'node' AND node_id IS NOT NULL AND u IS NULL)"
            " OR (target = 'edge' AND node_id IS NULL AND u IS NOT NULL)",
            name="ck_accident_assignments_target",
        ),
    )


def downgrade() -> None:
    op.drop_table("accident_assignments")
    op.drop_index("ix_road_edges_geom", table_name="road_edges")
    op.drop_table("road_edges")
    op.drop_index("ix_road_nodes_geom", table_name="road_nodes")
    op.drop_table("road_nodes")
