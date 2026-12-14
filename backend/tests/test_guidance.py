"""案内リスト（guidance.build_steps）のテスト。

[このファイルが担保すること]
- ただ直進するだけの交差点は手順にならず、その距離が次の手順に足されること
  （手順が交差点の数だけ並ぶと、案内として読めない）
- 右折（信号あり・なし）・左折・合流の判定が、「このルートで練習できること」と同じになること
- 要注意ポイントがある交差点は、直進でも手順になり、caution_index が付くこと
  （要注意ポイントの一覧を案内に統合したので、1つでも抜けると画面から消えてしまう）
- 経由地の交差点は、U ターンでも「立ち寄る」の手順になること
- 手順の距離を全部足すと、ルートの距離と一致すること（まとめ方に抜けがない）

グラフは conftest.py の area_graph（十字路）と、ここで作る一直線の道を使う。
"""

import networkx as nx
import pytest

from saferoute.core.caution import Caution, find_cautions
from saferoute.core.guidance import build_steps
from saferoute.core.routing import find_route, route_from_nodes
from saferoute.core.scoring import score_graph
from saferoute.core.waypoints import Candidate


@pytest.fixture
def straight_road() -> nx.MultiDiGraph:
    """西から東への一直線の道。途中の 2・3 は交差点（北への脇道がある）。

        5   6
        │   │
    1 ─ 2 ─ 3 ─ 4      1-2-3 は生活道路、3-4 は primary（大きな道路）。各区間 100m

    1 → 3 は、交差点 2 をまっすぐ通るだけ。3 → 4 は生活道路から primary への合流（直進）。
    """
    g = nx.MultiDiGraph()
    coords = {
        1: (33.585, 130.383),
        2: (33.585, 130.384),
        3: (33.585, 130.385),
        4: (33.585, 130.386),
        5: (33.586, 130.384),
        6: (33.586, 130.385),
    }
    for n, (lat, lon) in coords.items():
        g.add_node(n, y=lat, x=lon, street_count=3 if n in (2, 3) else 1)
    for a, b, hw in [
        (1, 2, "residential"),
        (2, 3, "residential"),
        (3, 4, "primary"),
        (2, 5, "residential"),
        (3, 6, "residential"),
    ]:
        g.add_edge(a, b, highway=hw, length=100.0, oneway=False)
        g.add_edge(b, a, highway=hw, length=100.0, oneway=False)
    return score_graph(g)


def caution_at(graph: nx.MultiDiGraph, node: int) -> Caution:
    """テスト用の要注意ポイント（場所だけ合っていればよい）。"""
    data = graph.nodes[node]
    return Caution(
        node=node, lat=data["y"], lon=data["x"], turn_angle_deg=0, kinds=["accident_hotspot"]
    )


def stop_at(graph: nx.MultiDiGraph, node: int, name: str | None = "ファミリーマート") -> Candidate:
    data = graph.nodes[node]
    return Candidate(
        spot_id=1,
        kind="convenience",
        name=name,
        lat=data["y"],
        lon=data["x"],
        area_m2=None,
        node=node,
    )


def test_straight_junctions_are_folded_into_distance(straight_road):
    """交差点 2 をまっすぐ通るだけなら手順にならず、出発から到着まで 200m の1区間になること。"""
    route = find_route(straight_road, 1, 3, alpha=0)

    steps = build_steps(straight_road, route, [], [])

    assert [s.kind for s in steps] == ["start", "arrive"]
    assert [s.distance_m for s in steps] == [0, 200]


def test_merge_without_turning(straight_road):
    """曲がらなくても、生活道路から大きな道路（primary）に入る交差点は「合流」になること。"""
    route = find_route(straight_road, 2, 4, alpha=0)

    steps = build_steps(straight_road, route, [], [])

    assert [s.kind for s in steps] == ["start", "merge", "arrive"]
    assert steps[1].label == "大きな道路に合流"


def test_right_turn_matches_practice(area_graph):
    """十字路 2 で primary へ右折する交差点は「信号のない交差点で右折」になること。

    同じ交差点は合流にも当てはまるが、曲がる方を優先する（練習できることの数え方と同じ判定）。
    要注意ポイント（右折）もあるので、caution_index が付く。
    """
    route = find_route(area_graph, 1, 3, alpha=0)
    cautions = find_cautions(area_graph, route)

    steps = build_steps(area_graph, route, cautions, [])

    assert [s.kind for s in steps] == ["start", "right_turn", "arrive"]
    assert steps[1].label == "信号のない交差点で右折"
    assert steps[1].caution_index == 0


def test_right_turn_with_signal(area_graph):
    """十字路 2 に信号があれば「信号のある交差点で右折」になること。"""
    area_graph.nodes[2]["highway"] = "traffic_signals"
    route = find_route(area_graph, 1, 3, alpha=0)

    steps = build_steps(area_graph, route, [], [])

    assert steps[1].kind == "right_turn_signal"


def test_left_turn(area_graph):
    """東（3）から十字路 2 に入って南（1）へ曲がるのは左折になること。"""
    route = find_route(area_graph, 3, 1, alpha=0)

    steps = build_steps(area_graph, route, [], [])

    assert [s.kind for s in steps] == ["start", "left_turn", "arrive"]


def test_caution_on_straight_junction_becomes_step(straight_road):
    """要注意ポイントがある交差点は、まっすぐ通るだけでも「直進」の手順になること。"""
    route = find_route(straight_road, 1, 3, alpha=0)

    steps = build_steps(straight_road, route, [caution_at(straight_road, 2)], [])

    assert [s.kind for s in steps] == ["start", "straight", "arrive"]
    assert steps[1].caution_index == 0
    assert [s.distance_m for s in steps] == [0, 100, 100]


def test_stop_with_u_turn(straight_road):
    """経由地（交差点 3）に寄って引き返すルートでも、そこが「立ち寄る」の手順になること。

    1 → 3 → 1 は、3 で U ターンする（右左折の判定には当たらない）。
    """
    route = route_from_nodes(straight_road, [1, 2, 3, 2, 1], alpha=0)

    steps = build_steps(straight_road, route, [], [stop_at(straight_road, 3)])

    assert [s.kind for s in steps] == ["start", "stop", "arrive"]
    assert steps[1].label == "コンビニに駐車：ファミリーマート"
    assert steps[1].stop_order == 1


def test_stop_without_name(straight_road):
    """名前のない駐車場は、シーン名だけを表示すること。"""
    route = route_from_nodes(straight_road, [1, 2, 3, 2, 1], alpha=0)

    steps = build_steps(straight_road, route, [], [stop_at(straight_road, 3, name=None)])

    assert steps[1].label == "コンビニに駐車"


def test_distances_add_up_to_route_length(area_graph):
    """手順の距離を全部足すと、ルートの距離と一致すること。"""
    route = route_from_nodes(area_graph, [1, 2, 3, 2, 5], alpha=0)

    steps = build_steps(area_graph, route, [], [])

    assert sum(s.distance_m for s in steps) == pytest.approx(route.length_m)
