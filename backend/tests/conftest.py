"""複数のテストファイルで共有する fixture。

conftest.py は pytest が自動で読み込む特別なファイル。ここで定義した fixture は、
同じディレクトリのどのテストからも import せずに使える
（RSpec の spec_helper / shared_context に近い）。
fixture ではない定数（座標）は、parametrize の表で使うために `from conftest import ...` で読み込む。
"""

import os
from datetime import datetime
from pathlib import Path

import networkx as nx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from saferoute.app.network import RoadNetwork
from saferoute.core.accidents import JST
from saferoute.core.area import TargetArea
from saferoute.core.scoring import score_graph
from saferoute.infra.db import DEFAULT_TEST_DATABASE_URL, SRID, Accident, make_engine

# テスト用の対象エリア。本物は福岡県の境界（複雑なポリゴン）だが、テストでは
# 「中と外」がひと目でわかる矩形にする（値はステップ3a までの中央区の範囲）。
TEST_AREA = TargetArea.from_bounds(west=130.366, south=33.574, east=130.408, north=33.598)

# 地点の座標（緯度, 経度）。TEST_AREA の中に置いている。
# service と API は「エリアの外」を弾くので、テスト用のグラフもエリアの中でなければならない。
SOUTH = (33.584, 130.385)  # ノード1
CENTER = (33.585, 130.385)  # ノード2（十字路）
EAST = (33.585, 130.386)  # ノード3
NORTH = (33.586, 130.385)  # ノード4
WEST = (33.585, 130.384)  # ノード5
ISOLATED = (33.590, 130.390)  # ノード6（出ていく一方通行しかない）
# エリアの南西の角の近く。エリアの中だが、いちばん近いノード1まで約2km 離れている
# （本番では「海の上」に当たる地点）。
FAR_FROM_ROADS = (33.575, 130.367)


@pytest.fixture
def area_graph() -> nx.MultiDiGraph:
    """対象エリア内の小さな十字路。score_graph まで済ませた、実データと同じ状態のグラフ。

              4
              │
        5 ── 2 ── 3     2-3, 2-5 は primary（大きな道路）、1-2, 2-4 は生活道路
              │
              1
                        6 ─▶ 3   6 からは出られるが、6 へは入れない（一方通行）

    1 → 3 のルートは「生活道路を北上し、2 で primary へ右折」になり、要注意ポイントが1つ出る。
    6 は「到着できない地点」を作るためのノード。
    """
    g = nx.MultiDiGraph()
    coords = {1: SOUTH, 2: CENTER, 3: EAST, 4: NORTH, 5: WEST, 6: ISOLATED}
    # .items() で (ノード番号, (緯度, 経度)) の組を順に取り出す（Ruby の each_pair）。
    for n, (lat, lon) in coords.items():
        g.add_node(n, y=lat, x=lon, street_count=4 if n == 2 else 1)
    for a, b, hw in [
        (1, 2, "residential"),
        (2, 4, "residential"),
        (2, 3, "primary"),
        (2, 5, "primary"),
    ]:
        # 対面通行なので往復2本（OSMnx のグラフと同じ表現）。
        g.add_edge(a, b, highway=hw, length=100.0, oneway=False)
        g.add_edge(b, a, highway=hw, length=100.0, oneway=False)
    g.add_edge(6, 3, highway="residential", length=500.0, oneway=True)
    # 本番と同じく、タグから risk と reasons を計算して書き込む。
    return score_graph(g)


@pytest.fixture
def network(area_graph) -> RoadNetwork:
    """area_graph と TEST_AREA をまとめた RoadNetwork（service と API が受け取る形）。

    fixture は別の fixture を引数で受け取れる（area_graph が先に作られる）。
    RSpec の let が別の let を参照するのと同じ。
    """
    return RoadNetwork.build(area_graph, TEST_AREA)


# ===========================================================================
# DB（Docker の PostgreSQL + PostGIS）を使うテスト用。使うテストには @pytest.mark.db を付ける
# ===========================================================================

BACKEND_ROOT = Path(__file__).resolve().parents[1]


# scope="session"：テスト全体で1回だけ作り、使い回す（RSpec の before(:suite)）。
# マイグレーションの実行は数百ミリ秒かかるので、テストごとにはやらない。
@pytest.fixture(scope="session")
def engine():
    url = os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_DATABASE_URL)
    engine = make_engine(url)
    try:
        # 接続できるかを試す。できなければ、この fixture を使うテストをすべて飛ばす
        with engine.connect():
            pass
    except OperationalError:
        # CI では DB を必ず用意するので、つながらなければ skip ではなく失敗にする
        # （skip のままだと、DB のテストが1件も走らないまま「成功」に見えてしまう）
        if os.environ.get("REQUIRE_TEST_DB"):
            pytest.fail(f"テスト用の DB に接続できません: {url}")
        pytest.skip("テスト用の DB に接続できません（docker compose up -d db で起動してください）")

    # Alembic をコードから呼び、テスト用のデータベースを最新の状態にする
    # （rails db:migrate RAILS_ENV=test）
    config = Config(BACKEND_ROOT / "alembic.ini")
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, "head")
    yield engine
    engine.dispose()


@pytest.fixture
def session(engine):
    """テストごとの Session。終わったらテーブルを空にして、他のテストに影響しないようにする。"""
    with Session(engine) as session:
        yield session
        session.rollback()  # 失敗したテストの途中の変更を取り消す
    with engine.begin() as conn:
        # 割り当ては事故を参照しているので、まとめて空にする
        tables = "accidents, accident_assignments, road_nodes, road_edges, practice_spots"
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY"))


def add_accident(
    session, report_no: str, road_shape: str, lat: float, lon: float, year: int = 2025
) -> int:
    """テスト用の事故を1件登録し、その ID を返す。位置と道路形状以外は固定の値。"""
    accident = Accident(
        year=year,
        pref_code="90",
        station_code="101",
        report_no=report_no,
        occurred_at=datetime(year, 1, 1, 12, 0, tzinfo=JST),
        severity=2,
        deaths=0,
        injuries=1,
        road_shape=road_shape,
        accident_type="21",
        geom=f"SRID={SRID};POINT({lon} {lat})",  # 文字列（EWKT）でも渡せる。(経度 緯度) の順
        raw={},
    )
    session.add(accident)
    session.flush()  # flush で INSERT を実行し、ID を確定させる（commit はまだしない）
    return accident.id
