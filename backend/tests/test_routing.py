"""routing のテスト。

小さな手作りグラフで「α を上げると、遠回りでもリスクの低い道を選ぶ」ことを確かめる。

    1 ──幹線 100m (risk 1.0)──▶ 2
    │                          ▲
    └─生活道路 80m ─▶ 3 ─80m──┘ (risk 0.3)
"""

import networkx as nx
import pytest

from saferoute.routing import find_route, nearest_node


@pytest.fixture
def graph() -> nx.MultiDiGraph:
    g = nx.MultiDiGraph()
    g.add_node(1, y=33.580, x=130.370)
    g.add_node(2, y=33.580, x=130.372)
    g.add_node(3, y=33.579, x=130.371)
    g.add_edge(1, 2, length=100.0, risk=1.0)
    g.add_edge(1, 3, length=80.0, risk=0.3)
    g.add_edge(3, 2, length=80.0, risk=0.3)
    return g


def test_alpha_zero_is_plain_shortest_path(graph):
    route = find_route(graph, 1, 2, alpha=0)
    assert route.nodes == [1, 2]
    assert route.length_m == 100.0
    assert route.high_risk_length_m == 100.0


def test_high_alpha_avoids_risky_road(graph):
    # 幹線: 100 × (1+3×1.0) = 400、迂回: 160 × (1+3×0.3) = 304 → 迂回を選ぶ
    route = find_route(graph, 1, 2, alpha=3)
    assert route.nodes == [1, 3, 2]
    assert route.length_m == 160.0
    assert route.mean_risk == pytest.approx(0.3)
    assert route.high_risk_length_m == 0.0


def test_parallel_edges_choose_cheapest(graph):
    # 1→2 に低リスクの並行区間を追加すると、そちらを通る
    graph.add_edge(1, 2, length=120.0, risk=0.0)
    route = find_route(graph, 1, 2, alpha=3)
    assert route.edges == [(1, 2, 1)]


def test_nearest_node(graph):
    assert nearest_node(graph, lat=33.5791, lon=130.3711) == 3
