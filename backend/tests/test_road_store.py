"""road_store（道路の写しを DB に置き、事故を交差点・道路区間に割り当てる）のテスト。

[このファイルが担保すること]
- 対面通行の道路（往復2本の有向エッジ）を1本にまとめ、一方通行はそのまま残すこと
- 形の情報がない（まっすぐな）区間も、両端の交差点を結んだ線として登録できること
- 割り当てのルール（設計書 step3 §5.2、road_store.py の定数）どおりに振り分けること
    交差点の事故で交差点が近い → 交差点
    交差点の事故でも交差点が遠い → 道路区間（車道のネットワークにない道との交差点）
    交差点付近の事故は 60m まで交差点
    単路の事故 → 道路区間
    駐車場など（一般交通の場所）・道路から遠い事故 → 割り当てない

グラフは tests/conftest.py の area_graph（小さな十字路）を使う。
"""

from datetime import datetime

import networkx as nx
import pytest
from shapely.geometry import LineString
from sqlalchemy import select

from saferoute.accidents import JST
from saferoute.db import SRID, Accident, AccidentAssignment
from saferoute.road_store import assign_accidents, edge_line, load_roads, undirected_edges

# ===========================================================================
# 純粋な関数（DB なし）
# ===========================================================================


def test_undirected_edges_merges_two_way_roads(area_graph):
    """往復2本の有向エッジを1本にまとめ、一方通行は残すこと。

    area_graph は、対面通行が4本（1-2, 2-4, 2-3, 2-5。有向エッジでは8本）と、
    一方通行の 6→3 が1本。まとめると 4 + 1 = 5本になる。
    対面通行は u < v の向き、一方通行は元の向き（6→3）で残る。
    """
    edges = sorted((u, v, key) for u, v, key, _ in undirected_edges(area_graph))

    assert edges == [(1, 2, 0), (2, 3, 0), (2, 4, 0), (2, 5, 0), (6, 3, 0)]


def test_edge_line_without_geometry_connects_end_nodes():
    """geometry がない区間は、両端のノードを結んだ直線になること。

    OSMnx は曲がらない区間に geometry を付けない（県全域で約30万本）。
    """
    g = nx.MultiDiGraph()
    g.add_node(1, x=130.0, y=33.0)
    g.add_node(2, x=130.1, y=33.1)
    g.add_edge(1, 2, length=100.0)

    assert edge_line(g, 1, 2, g.edges[1, 2, 0]) == LineString([(130.0, 33.0), (130.1, 33.1)])


def test_edge_line_uses_geometry_when_present():
    """geometry がある区間は、その曲がった形をそのまま使うこと。"""
    curve = LineString([(130.0, 33.0), (130.05, 33.08), (130.1, 33.1)])
    g = nx.MultiDiGraph()
    g.add_node(1, x=130.0, y=33.0)
    g.add_node(2, x=130.1, y=33.1)
    g.add_edge(1, 2, length=100.0, geometry=curve)

    assert edge_line(g, 1, 2, g.edges[1, 2, 0]) == curve


# ===========================================================================
# 割り当て（Docker の DB が必要）
# ===========================================================================


def add_accident(session, report_no: str, road_shape: str, lat: float, lon: float) -> int:
    """テスト用の事故を1件登録し、その ID を返す。位置と道路形状以外は固定の値。"""
    accident = Accident(
        year=2025,
        pref_code="90",
        station_code="101",
        report_no=report_no,
        occurred_at=datetime(2025, 1, 1, 12, 0, tzinfo=JST),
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


@pytest.mark.db
def test_assign_accidents_follows_rules(session, area_graph):
    """道路形状と距離に応じて、交差点・道路区間・割り当てなしに振り分けること。

    ノード2（十字路）は (33.585, 130.385)。緯度 0.0001度 ≈ 11m、経度 0.0001度 ≈ 9.3m。
    """
    nodes, edges = load_roads(session, area_graph)
    assert (nodes, edges) == (6, 5)

    # 辞書で「名前 → 事故の ID」を持っておき、結果を名前で確かめる
    ids = {
        # 交差点の事故、ノード2から約11m → ノード2
        "交差点・近い": add_accident(session, "0001", "01", 33.5851, 130.385),
        # 交差点の事故だが、ノード2から約50m（30m を超える）。道路 1-2 の上 → 区間 (1, 2)
        "交差点・遠い": add_accident(session, "0002", "01", 33.58455, 130.385),
        # 交差点付近の事故、ノード2から約33m（30m は超えるが 60m 以内）→ ノード2
        # （ノード3 からは約60m なので、ノード2 の方が近い）
        "交差点付近": add_accident(session, "0003", "07", 33.585, 130.38535),
        # 単路の事故、道路 2-3 から約6m → 区間 (2, 3)
        "単路": add_accident(session, "0004", "14", 33.58505, 130.3855),
        # 駐車場など。ノード2の真上でも割り当てない
        "駐車場など": add_accident(session, "0005", "00", 33.585, 130.385),
        # 単路の事故だが、どの道路からも 200m 以上離れている → 割り当てない
        "道路から遠い": add_accident(session, "0006", "14", 33.583, 130.389),
    }

    counts = assign_accidents(session)
    session.commit()

    assert counts == {"node": 2, "edge": 2}
    rows = session.scalars(select(AccidentAssignment)).all()
    # {事故の ID: 割り当て先} の辞書にする（辞書内包表記。Ruby の to_h { |r| [...] }）
    assigned = {
        r.accident_id: ("node", r.node_id) if r.target == "node" else ("edge", (r.u, r.v, r.key))
        for r in rows
    }
    assert assigned[ids["交差点・近い"]] == ("node", 2)
    assert assigned[ids["交差点・遠い"]] == ("edge", (1, 2, 0))
    assert assigned[ids["交差点付近"]] == ("node", 2)
    assert assigned[ids["単路"]] == ("edge", (2, 3, 0))
    assert ids["駐車場など"] not in assigned
    assert ids["道路から遠い"] not in assigned


@pytest.mark.db
def test_load_roads_clears_old_assignments(session, area_graph):
    """道路を登録し直すと、前の割り当てが消えること。

    担保すること: 道路データを取得し直したあとに、古い交差点の ID を指す割り当てが残らないこと。
    """
    load_roads(session, area_graph)
    add_accident(session, "0001", "01", 33.5851, 130.385)
    assign_accidents(session)
    session.commit()

    load_roads(session, area_graph)
    session.commit()

    assert session.scalars(select(AccidentAssignment)).all() == []
