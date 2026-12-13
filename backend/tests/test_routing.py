"""routing（リスクを考慮した経路探索）のテスト。

[このファイルが担保すること]
- α=0 では、リスクを無視した普通の最短経路になること（比較の基準として使えること）
- α を上げると、遠回りでもリスクの低い道を選ぶこと（このアプリの中心となる振る舞い）
- 同じ2交差点間に道が複数あるとき、コストの安い方を通り、それを正しく記録すること
- 緯度経度から最寄りの交差点を選べること（その距離もわかること）

[テスト用のグラフ]
実データではなく、結果を手計算できる小さなグラフを使う。

    1 ──幹線 100m (risk 1.0)──▶ 2
    │                          ▲
    └─生活道路 80m ─▶ 3 ─80m──┘ (risk 0.3)

    直進（1→2）は短いが危ない。迂回（1→3→2）は長いが安全。
"""

import networkx as nx
import pytest

from saferoute.core.routing import NodeIndex, find_route, nearest_node


# fixture：テスト関数の引数に `graph` と書くと、この関数の戻り値が渡される（RSpec の let(:graph)）。
# テストごとに新しく作り直されるので、あるテストでグラフを変更しても他のテストに影響しない。
@pytest.fixture
def graph() -> nx.MultiDiGraph:
    g = nx.MultiDiGraph()
    # ノードには最寄り探索で使う座標（y=緯度, x=経度）を持たせる。
    g.add_node(1, y=33.580, x=130.370)
    g.add_node(2, y=33.580, x=130.372)
    g.add_node(3, y=33.579, x=130.371)
    # エッジには経路探索で使う length と risk だけを持たせる（score_graph 済みの状態を再現）。
    g.add_edge(1, 2, length=100.0, risk=1.0)
    g.add_edge(1, 3, length=80.0, risk=0.3)
    g.add_edge(3, 2, length=80.0, risk=0.3)
    return g


def test_alpha_zero_is_plain_shortest_path(graph):
    """α=0 ではリスクを無視し、距離だけで最短の経路（直進 100m）を選ぶこと。

    担保すること: α=0 が「普通の最短経路」として比較の基準に使えること。
    あわせて、高リスク区間の距離（risk ≥ 0.7 の道を走った距離）が集計されることも確かめる。
    """
    route = find_route(graph, 1, 2, alpha=0)
    assert route.nodes == [1, 2]
    assert route.length_m == 100.0
    assert route.high_risk_length_m == 100.0  # 幹線（risk 1.0）を 100m 走った


def test_high_alpha_avoids_risky_road(graph):
    """α を上げると、遠回りでもリスクの低い迂回路を選ぶこと。

    手計算（コスト = 距離 × (1 + α × リスク)、α=3）:
      直進: 100 × (1 + 3×1.0) = 400
      迂回:  80 × (1 + 3×0.3) × 2本 = 304  → 迂回の方が安い
    距離は 160m に増えるが、高リスク区間は 0m になる。
    """
    route = find_route(graph, 1, 2, alpha=3)
    assert route.nodes == [1, 3, 2]
    assert route.length_m == 160.0
    # 平均リスクは距離で重み付けした平均: (80×0.3 + 80×0.3) / 160 = 0.3
    assert route.mean_risk == pytest.approx(0.3)
    assert route.high_risk_length_m == 0.0


def test_parallel_edges_choose_cheapest(graph):
    """同じ2交差点間に道が複数あるとき、コストが安い方を通り、その道を記録すること。

    1→2 に「120m・risk 0.0」の安全な道を追加する（MultiDiGraph なので2本目として入る）。
    α=3 のコスト: 元の幹線 400、新しい道 120、迂回 304 → 新しい道（キー 1）を通る。

    担保すること: ルートを (始点, 終点, キー) で記録しているので、
    地図に描くときに「実際に通った方の道」の形を使えること。
    """
    graph.add_edge(1, 2, length=120.0, risk=0.0)  # キー 0 は既存の幹線、これはキー 1
    route = find_route(graph, 1, 2, alpha=3)
    # 1→2 のキー 1（追加した安全な道）を通っていること。
    assert route.edges == [(1, 2, 1)]


def test_nearest_node(graph):
    """指定した緯度経度に最も近い交差点を返すこと。

    (33.5791, 130.3711) はノード3 (33.579, 130.371) のすぐ近くなので、3 が選ばれる。
    担保すること: 画面やコマンドで指定した地点を、グラフ上の出発点・到着点に変換できること。
    """
    # lat=..., lon=... のようにキーワード引数で渡すと、緯度と経度の取り違えを防げる。
    assert nearest_node(graph, lat=33.5791, lon=130.3711) == 3


def test_node_index_returns_node_and_distance(graph):
    """NodeIndex.nearest が、最寄りのノードとそこまでの距離（メートル）を返すこと。

    緯度 0.001度は約111m。(33.578, 130.371) はノード3 (33.579, 130.371) の約111m 南
    （ノード1・2 は約240m 離れている）。
    担保すること: service が「海の上など、道路から遠すぎる地点」を距離で判断できること。
    NodeIndex は座標の配列を1回だけ作り、何度でも使い回せる（API は起動時に1回作る）。
    """
    index = NodeIndex(graph)

    nearest = index.nearest(lat=33.578, lon=130.371)

    assert nearest.node == 3
    # pytest.approx は「ほぼ等しい」を確かめる（浮動小数点の誤差を許す）。
    # RSpec の be_within(1).of(111) に相当。
    assert nearest.distance_m == pytest.approx(111, abs=1)


def test_junction_penalty_avoids_accident_hotspot(graph):
    """行き先の交差点の負担（junction_penalty_m）がコストに足され、遠回りを選ぶことがあること。

    直進の 1→2 のリスクを 0.3 にそろえてから、直進の道だけに「事故の多い交差点を通る負担」
    150m を付ける。α=1 のとき:
      直進: 100 × (1 + 0.3) + 1 × 150 = 280
      迂回:  80 × (1 + 0.3) × 2本   = 208  → 迂回
    α=0（最短経路）では負担を無視するので、直進のまま。
    通る場所の事故件数（accident_count）も、交差点と区間の合計で集計されることを確かめる。
    """
    graph.edges[1, 2, 0].update(risk=0.3, junction_penalty_m=150.0)
    graph.edges[1, 3, 0]["accident_count"] = 2
    graph.nodes[3]["accident_count"] = 4

    assert find_route(graph, 1, 2, alpha=0).nodes == [1, 2]
    detour = find_route(graph, 1, 2, alpha=1)
    assert detour.nodes == [1, 3, 2]
    assert detour.accident_count == 2 + 4
