"""score_edge / score_graph のテスト。"""

import networkx as nx
import pytest

from saferoute.scoring import score_edge, score_graph


def test_score_edge_sums_weighted_factors():
    # 主要地方道 0.8 + 片側2車線 0.2×0.5 = 0.9
    risk, reasons = score_edge({"highway": "primary", "lanes": "4", "oneway": False})
    assert risk == pytest.approx(0.9)
    assert reasons == ["主要地方道(primary)", "片側2車線"]


def test_score_edge_is_capped_at_one():
    risk, _ = score_edge({"highway": "trunk", "lanes": "6", "oneway": False})
    assert risk == 1.0


def test_score_graph_writes_attributes_to_every_edge():
    graph = nx.MultiDiGraph()
    graph.add_edge(1, 2, highway="residential", lanes="1", oneway=False)
    graph.add_edge(2, 1, highway="residential", lanes="1", oneway=False)
    graph.add_edge(2, 3, highway="tertiary", oneway=True)

    score_graph(graph)

    for _u, _v, edge in graph.edges(data=True):
        assert 0.0 <= edge["risk"] <= 1.0
        assert isinstance(edge["reasons"], list)
    assert graph.edges[1, 2, 0]["risk"] == pytest.approx(0.5)  # 生活道路 + 対面1車線
