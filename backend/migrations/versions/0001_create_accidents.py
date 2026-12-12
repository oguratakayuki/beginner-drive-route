"""交通事故のテーブル（accidents）を作る。

Revision ID: 0001
Revises:
Create Date: 2026-12-12

自動生成（--autogenerate）ではなく手で書いている。
PostGIS の拡張機能と空間インデックスを、何をしているか読める形で明示するため。
Rails のマイグレーションで言えば create_table と add_index を並べたもの。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from geoalchemy2 import Geometry
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0001"
down_revision: str | None = None  # 最初のマイグレーションなので、前はない
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # PostGIS（図形の型と空間関数）を使えるようにする。すでに入っていれば何もしない
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")

    op.create_table(
        "accidents",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("year", sa.Integer, nullable=False),
        sa.Column("pref_code", sa.String(2), nullable=False),
        sa.Column("station_code", sa.String(3), nullable=False),
        sa.Column("report_no", sa.String(4), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("severity", sa.SmallInteger, nullable=False),
        sa.Column("deaths", sa.SmallInteger, nullable=False),
        sa.Column("injuries", sa.SmallInteger, nullable=False),
        sa.Column("road_shape", sa.String(2), nullable=False),
        sa.Column("accident_type", sa.String(2), nullable=False),
        sa.Column("geom", Geometry("POINT", srid=4326, spatial_index=False), nullable=False),
        sa.Column("raw", JSONB, nullable=False),
        sa.UniqueConstraint(
            "year", "pref_code", "station_code", "report_no", name="uq_accidents_report"
        ),
    )
    # 空間インデックス（GiST）。「ある点から ◯m 以内の事故」などの検索を速くする
    op.create_index("ix_accidents_geom", "accidents", ["geom"], postgresql_using="gist")


def downgrade() -> None:
    op.drop_index("ix_accidents_geom", table_name="accidents")
    op.drop_table("accidents")
    # PostGIS の拡張機能は、他のテーブルが使っている可能性があるので消さない
