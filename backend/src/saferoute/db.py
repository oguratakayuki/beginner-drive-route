"""DB（PostgreSQL + PostGIS）への接続と、テーブルの定義。

ルート探索用の道路グラフはファイル＋メモリのまま（設計書 step3 §4.6）。
DB には「記録・集計するデータ」（事故データなど）を置く（§5.4）。

[SQLAlchemy の考え方（Rails との対比）]
- Engine … DB への接続の入口（接続プールを持つ）。Rails の ActiveRecord::Base.connection の元。
- Session … 1まとまりの作業（追加・変更をためて commit する）。Rails のトランザクションに近い。
- モデル … `class Accident(Base)` に列を書くと、テーブルと対応づく（ActiveRecord のモデル）。
  ただし Rails と違い、列はモデルに明示的に書く（schema.rb から自動で読み込まない）。
- テーブルの作成・変更は Alembic のマイグレーション（migrations/versions/）で行う
  （rails db:migrate）。
"""

import os
from datetime import datetime
from typing import Any

from geoalchemy2 import Geometry, WKBElement
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Engine,
    Float,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
    create_engine,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# 接続先の既定値。手元で `uv run` するとき（compose.yaml の db に localhost:5432 で接続）。
# コンテナの中では compose.yaml が DATABASE_URL を db:5432 にして渡す。
# 「postgresql+psycopg」は「PostgreSQL に psycopg（3）で接続する」という SQLAlchemy の書き方。
DEFAULT_DATABASE_URL = "postgresql+psycopg://saferoute:saferoute@localhost:5432/saferoute"
DEFAULT_TEST_DATABASE_URL = "postgresql+psycopg://saferoute:saferoute@localhost:5432/saferoute_test"

# 位置の座標系。4326 = WGS84（GPS と同じ緯度経度）。OSM の道路も事故データ（世界測地系）もこれ。
SRID = 4326


def database_url() -> str:
    """接続先の URL（環境変数 DATABASE_URL があればそれを使う）。

    os.environ.get(キー, 既定値) は Ruby の ENV.fetch("DATABASE_URL", 既定値) と同じ。
    """
    return os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)


def make_engine(url: str | None = None) -> Engine:
    """DB への接続の入口を作る。url を省略すると database_url() を使う。"""
    # `a or b` は「a が空（None や ""）なら b」（Ruby の a || b）。
    return create_engine(url or database_url())


# すべてのモデルの親クラス。Base.metadata にテーブルの定義が集まる
# （Rails の ApplicationRecord に相当）。
class Base(DeclarativeBase):
    pass


class Accident(Base):
    """交通事故1件（警察庁オープンデータの「本票」1行）。設計書 step3 §5.1。

    コード値（道路形状 "01" など）は、先頭の 0 に意味があるので文字列のまま持つ。
    """

    __tablename__ = "accidents"
    __table_args__ = (
        # 警察庁のデータの中で1件を表すキー。同じ年のデータを取り込み直しても重複しないようにする
        UniqueConstraint(
            "year", "pref_code", "station_code", "report_no", name="uq_accidents_report"
        ),
        # 位置での検索（「この点から 30m 以内」など）を速くする空間インデックス（GiST）
        Index("ix_accidents_geom", "geom", postgresql_using="gist"),
    )

    # Mapped[int] は「この属性は int」という型ヒント。mapped_column で DB の列の詳細を指定する。
    # 型ヒントだけ書いた列（例: year: Mapped[int]）は、型から列の型が決まる（int → INTEGER）。
    id: Mapped[int] = mapped_column(primary_key=True)
    year: Mapped[int]  # データの年（ファイルの年）
    pref_code: Mapped[str] = mapped_column(String(2))  # 都道府県コード（福岡は "90"）
    station_code: Mapped[str] = mapped_column(String(3))  # 警察署等コード
    report_no: Mapped[str] = mapped_column(String(4))  # 本票番号
    # timezone=True：タイムゾーン付きで保存する（発生日時は日本時間）
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    severity: Mapped[int] = mapped_column(SmallInteger)  # 事故内容：1=死亡, 2=負傷
    deaths: Mapped[int] = mapped_column(SmallInteger)  # 死者数
    injuries: Mapped[int] = mapped_column(SmallInteger)  # 負傷者数
    road_shape: Mapped[str] = mapped_column(String(2))  # 道路形状（01=交差点, 14=単路 など）
    accident_type: Mapped[str] = mapped_column(String(2))  # 事故類型（01=人対車両 など）
    # 発生地点。Geometry は GeoAlchemy2 が提供する PostGIS の図形の列。
    # spatial_index=False：インデックスは上の __table_args__ で名前を付けて明示的に作る。
    geom: Mapped[WKBElement] = mapped_column(Geometry("POINT", srid=SRID, spatial_index=False))
    # 元の行をまるごと（見出し → 値）。年によって項目が違うので、使わない項目も捨てずに残す
    raw: Mapped[dict[str, Any]] = mapped_column(JSONB)


class RoadNode(Base):
    """道路グラフのノード（交差点・行き止まり）。事故を交差点に割り当てるために DB にも置く。

    ルート探索は今までどおりメモリのグラフで行う。ここは「最寄りの交差点」を検索するための写し。
    """

    __tablename__ = "road_nodes"
    __table_args__ = (Index("ix_road_nodes_geom", "geom", postgresql_using="gist"),)

    # OSM のノード ID は 100億を超えるので、64ビットの整数（BIGINT）にする。
    # autoincrement=False：ID は OSM のものを使い、DB に連番を振らせない
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    street_count: Mapped[int] = mapped_column(SmallInteger)  # つながる道路の数（3以上が交差点）
    geom: Mapped[WKBElement] = mapped_column(Geometry("POINT", srid=SRID, spatial_index=False))


class RoadEdge(Base):
    """道路区間（向きを区別しない）。事故を道路区間に割り当てるために DB にも置く。

    グラフでは対面通行の道路が往復2本（u→v と v→u）の有向エッジになっているが、
    事故の割り当てでは向きを区別しないので、1本にまとめる（u < v の向きで持つ。road_store.py）。
    """

    __tablename__ = "road_edges"
    __table_args__ = (Index("ix_road_edges_geom", "geom", postgresql_using="gist"),)

    # (u, v, key) の3つで1本を表す（グラフのエッジのキーと同じ）。複合主キー
    u: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    v: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    key: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    highway: Mapped[str] = mapped_column(String(64))  # 道路の種別（リストのときは "a,b"）
    length_m: Mapped[float] = mapped_column(Float)
    geom: Mapped[WKBElement] = mapped_column(Geometry("LINESTRING", srid=SRID, spatial_index=False))


class AccidentAssignment(Base):
    """事故1件を、交差点（ノード）か道路区間（エッジ）のどちらか1つに割り当てた結果。

    距離の上限（交差点 30m・交差点付近 60m・区間 30m）は、分布を見て決めた（road_store.py）。
    上限を超えた事故と駐車場などの事故は、この表に入らない。
    """

    __tablename__ = "accident_assignments"
    __table_args__ = (
        # target が "node" なら node_id、"edge" なら u, v, key が入っていること
        CheckConstraint(
            "(target = 'node' AND node_id IS NOT NULL AND u IS NULL)"
            " OR (target = 'edge' AND node_id IS NULL AND u IS NOT NULL)",
            name="ck_accident_assignments_target",
        ),
    )

    # 事故1件につき1行なので、事故の ID をそのまま主キーにする。
    # ForeignKey(..., ondelete="CASCADE")：事故が消えたら割り当ても消える
    # （Rails の dependent: :destroy）
    accident_id: Mapped[int] = mapped_column(
        ForeignKey("accidents.id", ondelete="CASCADE"), primary_key=True
    )
    target: Mapped[str] = mapped_column(String(4))  # "node" または "edge"
    # `int | None` の列は NULL を許す（nullable）
    node_id: Mapped[int | None] = mapped_column(BigInteger)
    u: Mapped[int | None] = mapped_column(BigInteger)
    v: Mapped[int | None] = mapped_column(BigInteger)
    key: Mapped[int | None] = mapped_column(SmallInteger)
    distance_m: Mapped[float] = mapped_column(Float)  # 事故の地点から割り当て先までの距離


class Spot(Base):
    """練習シーンの候補地（コンビニの駐車場・広い駐車場）。spots.py で OSM から集める。

    取得し直すたびに全件を入れ替える（OSM の ID は残るが、タグや形は変わりうるため）。
    """

    __tablename__ = "practice_spots"
    __table_args__ = (
        UniqueConstraint("kind", "osm_type", "osm_id", name="uq_practice_spots_osm"),
        Index("ix_practice_spots_geom", "geom", postgresql_using="gist"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))  # "convenience" または "turnaround"
    osm_type: Mapped[str] = mapped_column(String(8))  # "node" / "way" / "relation"
    osm_id: Mapped[int] = mapped_column(BigInteger)
    name: Mapped[str | None] = mapped_column(String(200))
    area_m2: Mapped[float | None] = mapped_column(Float)  # 駐車場の面積
    geom: Mapped[WKBElement] = mapped_column(Geometry("POINT", srid=SRID, spatial_index=False))
    tags: Mapped[dict[str, Any]] = mapped_column(JSONB)  # OSM のタグをまるごと
