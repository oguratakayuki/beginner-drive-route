"""network（道路グラフ一式の組み立て）のテスト。

[このファイルが担保すること]
- 事故件数を書き込んでから、リスクスコアを付けること（順番が逆だと事故がスコアに反映されない）
- with_accidents=False なら、事故を読み込まないこと
- load_network が、組み立てたグラフ・県境・最寄りの交差点の索引をまとめて返すこと

本物の道路グラフ・DB は使わず、読み込みの関数を monkeypatch で小さな十字路に差し替える。
monkeypatch はテストの間だけ関数を置き換える pytest の仕組み（RSpec の allow(...).to receive）。
"""

import pytest

from saferoute import network as network_module
from saferoute.network import load_network, prepare_graph

from conftest import CENTER, TEST_AREA


def total_risk(graph) -> float:
    return sum(edge["risk"] for _u, _v, edge in graph.edges(data=True))


@pytest.fixture
def fake_attach(monkeypatch):
    """事故件数の読み込み（DB）を、全区間に「事故が多い」と書き込む偽物に差し替える。"""
    calls = []

    def attach(graph):
        calls.append(graph)
        for _u, _v, edge in graph.edges(data=True):
            edge["accident_count"] = 5
            edge["accident_score"] = 1.0
        return True

    monkeypatch.setattr(network_module, "attach_accidents", attach)
    return calls


def test_prepare_graph_scores_after_attaching_accidents(area_graph, fake_attach):
    """事故を書き込んだあとにスコアを付けるので、事故の分だけリスクが上がること。"""
    without = total_risk(prepare_graph(area_graph.copy(), with_accidents=False))

    with_accidents = total_risk(prepare_graph(area_graph))

    assert len(fake_attach) == 1
    assert with_accidents > without


def test_prepare_graph_without_accidents_skips_db(area_graph, fake_attach):
    """with_accidents=False なら、事故の読み込み（DB）を呼ばないこと。"""
    prepare_graph(area_graph, with_accidents=False)

    assert fake_attach == []


def test_load_network_builds_everything(area_graph, fake_attach, monkeypatch):
    """グラフと県境を読み込み、スコア付きのグラフ・県境・索引をまとめて返すこと。"""
    monkeypatch.setattr(network_module, "load_graph", lambda: area_graph)
    monkeypatch.setattr(network_module, "load_area", lambda: TEST_AREA)

    network = load_network()

    assert network.graph is area_graph
    assert network.area is TEST_AREA
    assert all("risk" in edge for _u, _v, edge in network.graph.edges(data=True))
    assert network.index.nearest(*CENTER).node == 2  # 十字路の交差点が見つかる
