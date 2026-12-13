"""DB（PostgreSQL + PostGIS）とマイグレーションのテスト。

[このファイルが担保すること]
- マイグレーションで accidents テーブルと空間インデックスが作られること
- 緯度経度を PostGIS の点として保存し、取り出したときに緯度と経度が入れ替わっていないこと
- 「◯m 以内」の空間検索がメートル単位で正しく働くこと（3b の割り当ての前提）
- 同じ事故（年・都道府県・警察署・本票番号）を二重に登録できないこと

[実行に必要なもの]
Docker の DB（`docker compose up -d db`）。engine・session の fixture は conftest.py にある。
テスト用のデータベース saferoute_test を使うので、
本番用のデータ（saferoute）には触らない。
DB に接続できないときは、このファイルのテストは飛ばす（skip）。
"""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import Point
from sqlalchemy import func, inspect, select
from sqlalchemy.exc import IntegrityError

from saferoute.infra.db import SRID, Accident

# このファイルのテストすべてに「db」という印を付ける（pyproject.toml の markers に登録済み）。
# `uv run pytest -m "not db"` で、DB を使うテストだけを除いて実行できる。
pytestmark = pytest.mark.db

JST = ZoneInfo("Asia/Tokyo")


def make_accident(**overrides) -> Accident:
    """テスト用の事故1件（天神付近、2025-01-15 08:30）。

    `**overrides` は「キーワード引数をまとめて辞書で受け取る」（Ruby の **opts）。
    `{...} | overrides` で、既定値の一部だけを差し替える（Ruby の Hash#merge）。
    """
    values = {
        "year": 2025,
        "pref_code": "90",
        "station_code": "101",
        "report_no": "0001",
        "occurred_at": datetime(2025, 1, 15, 8, 30, tzinfo=JST),
        "severity": 2,
        "deaths": 0,
        "injuries": 1,
        "road_shape": "01",
        "accident_type": "21",
        # shapely の Point は (経度, 緯度) の順。from_shape で PostGIS に保存できる形にする
        "geom": from_shape(Point(130.3988, 33.5916), srid=SRID),
        "raw": {"本票番号": "0001"},
    } | overrides
    return Accident(**values)


def test_migration_creates_table_and_spatial_index(engine):
    """マイグレーションで、accidents テーブルと位置の空間インデックスができること。

    担保すること: alembic upgrade head だけで、取り込みに必要なテーブルがそろうこと。
    """
    inspector = inspect(engine)  # DB の中のテーブル・インデックスを調べる道具

    assert "accidents" in inspector.get_table_names()
    index_names = {index["name"] for index in inspector.get_indexes("accidents")}
    assert "ix_accidents_geom" in index_names


def test_location_is_stored_as_lon_lat(session):
    """保存した点を取り出すと、経度（X）と緯度（Y）が元の値のままであること。

    PostGIS の点は (X=経度, Y=緯度) の順。取り違えると、日本の事故がインド洋に置かれてしまう。
    """
    session.add(make_accident())
    session.commit()

    # ST_X / ST_Y は PostGIS の関数。func.ST_X(...) と書くと SQL の ST_X(...) になる
    lon, lat = session.execute(select(func.ST_X(Accident.geom), func.ST_Y(Accident.geom))).one()

    assert lon == pytest.approx(130.3988)
    assert lat == pytest.approx(33.5916)


def test_within_distance_in_meters(session):
    """「ある点から ◯m 以内」の検索が、メートル単位で正しく働くこと。

    緯度経度（度）のままでは距離をメートルで測れないので、geography 型に変換して比べる。
    緯度 0.0005度 ≈ 55m 北の点からの距離で確かめる。
    担保すること: 3b で事故を交差点に割り当てるときの「30m 以内」などの条件が正しく書けること。
    """
    session.add(make_accident())
    session.commit()
    # ST_MakePoint(経度, 緯度) で点を作り、ST_SetSRID で座標系（緯度経度）を指定する
    north_55m = func.ST_SetSRID(func.ST_MakePoint(130.3988, 33.5921), SRID)

    def count_within(meters: float) -> int:
        # ::geography に当たる cast。geography 同士の ST_DWithin は距離をメートルで扱う
        near = func.ST_DWithin(func.Geography(Accident.geom), func.Geography(north_55m), meters)
        return session.scalar(select(func.count()).where(near))

    assert count_within(60) == 1  # 55m は 60m 以内
    assert count_within(50) == 0  # 55m は 50m 以内ではない


def test_same_report_cannot_be_inserted_twice(session):
    """同じ事故（年・都道府県・警察署・本票番号が同じ）は二重に登録できないこと。

    担保すること: 同じ年のデータを取り込み直しても、件数が倍にならないこと。
    """
    session.add(make_accident())
    session.commit()

    session.add(make_accident())  # まったく同じキー
    with pytest.raises(IntegrityError):
        session.commit()
