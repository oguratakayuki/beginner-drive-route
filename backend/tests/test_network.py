"""network（道路グラフ一式の組み立て）のテスト。

[このファイルが担保すること]
- 事故件数を書き込んでから、リスクスコアを付けること（順番が逆だと事故がスコアに反映されない）
- with_accidents=False なら、事故を読み込まないこと
- load_network が、組み立てたグラフ・県境・最寄りの交差点の索引をまとめて返すこと
- RoadNetwork.build が、渡したグラフから最寄りの交差点の索引を作ること
- RoadNetwork は作ったあとに中身を差し替えられないこと（リクエスト間で共有するため）

本物の道路グラフ・DB は使わず、読み込みの関数を monkeypatch で小さな十字路に差し替える。
monkeypatch はテストの間だけ関数を置き換える pytest の仕組み（RSpec の allow(...).to receive）。
"""

import dataclasses

import pytest

from saferoute.app import network as network_module
from saferoute.app.network import RoadNetwork, load_network, prepare_graph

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


def test_road_network_build_makes_index_from_graph(area_graph):
    """build に渡したグラフと県境をそのまま持ち、そのグラフの交差点を索引で探せること。

    CENTER はノード2（十字路）の座標そのものなので、距離はほぼ 0m になる。
    """
    network = RoadNetwork.build(area_graph, TEST_AREA)

    assert network.graph is area_graph
    assert network.area is TEST_AREA
    nearest = network.index.nearest(*CENTER)
    assert nearest.node == 2
    assert nearest.distance_m == pytest.approx(0, abs=1)


def test_road_network_is_frozen(area_graph):
    """作ったあとに graph などを差し替えられないこと。

    RoadNetwork はサーバーの起動時に1回だけ作り、すべてのリクエストで共有する。
    途中で別のグラフに差し替えられると、graph と index（索引）が食い違ってしまう。
    dataclass(frozen=True) が、代入を FrozenInstanceError で防ぐ。
    """
    network = RoadNetwork.build(area_graph, TEST_AREA)

    with pytest.raises(dataclasses.FrozenInstanceError):
        network.graph = area_graph.copy()  # type: ignore[misc]
