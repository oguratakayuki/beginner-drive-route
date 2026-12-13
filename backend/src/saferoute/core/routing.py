"""リスクを考慮した最短経路探索（設計書 §4.2）。

    cost(edge) = length_m × (1 + α × risk(edge)) + α × junction_penalty_m(edge)

α（リスク回避度）は「risk=1 の道を何倍の距離に感じるか」を決める。
junction_penalty_m は行き先の交差点の事故の多さ（scoring/score.py）。
交差点は長さがないので、掛け算ではなく足し算にする。
α=0 なら通常の最短経路（距離だけ）になり、比較のベースラインになる。

前提: グラフには scoring.score_graph で risk が付与済みであること。
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import networkx as nx

# NumPy は数値計算ライブラリ。np.array は「同じ型の数値を並べた配列」で、
# 配列全体に対する計算を（Python のループを書かずに）まとめて高速に行える。
import numpy as np
import osmnx as ox

from saferoute.core.roads import EdgeAttr, NodeAttr

# α の既定値。六本松→天神の比較（scripts/compare_alpha.py）で、
# 遠回り +13% で幹線道路の走行距離を 1,276m → 74m に減らせた値。
DEFAULT_ALPHA = 2.0

# 「リスクが高い道」とみなすしきい値。primary(0.8) 以上の幹線道路がここに入る。
HIGH_RISK_THRESHOLD = 0.7

# ルートを (u, v, key) の列で表す。MultiDiGraph では同じ2ノード間に
# 複数の道路区間がありうるので、どの区間を通ったかまで記録する。
# ↓ 型に別名を付けている（型エイリアス）。以降 EdgeKey と書けば (int, int, int) のタプルの意味。
EdgeKey = tuple[int, int, int]


@dataclass(frozen=True)
class Route:
    """探索結果のルートと、比較用の集計値。"""

    alpha: float
    nodes: list[int]
    edges: list[EdgeKey]
    length_m: float  # 総距離
    mean_risk: float  # 距離で重み付けした平均リスク
    high_risk_length_m: float  # risk ≥ HIGH_RISK_THRESHOLD の道を走る距離
    accident_count: int  # 通る交差点・区間で記録された事故の合計（事故データがなければ 0）


def edge_cost(edge: dict[str, Any], alpha: float) -> float:
    """1本の道路区間のコスト（メートル相当）。"""
    # .get(キー, 既定値)：事故データを読み込んでいないグラフでは属性がないので 0 とみなす
    return edge["length"] * (1 + alpha * edge[EdgeAttr.RISK]) + alpha * edge.get(
        EdgeAttr.JUNCTION_PENALTY_M, 0.0
    )


@dataclass(frozen=True)
class NearestNode:
    """最寄りのノードと、そこまでの直線距離。"""

    node: int
    distance_m: float


class NodeIndex:
    """「最寄りの交差点」を何度も探すための下準備（全ノードの座標を配列にしておく）。

    osmnx.distance.nearest_nodes は緯度経度のグラフだと scikit-learn が必要になるので、
    全ノードとの距離を NumPy でまとめて計算し、最小を選ぶ。
    県全域（約25万ノード）でも、配列を作っておけば1回 5ms 程度で済む。
    配列を作るほう（Python のループ）は約0.3秒かかるので、サーバーの起動時に1回だけ作る。
    """

    def __init__(self, graph: nx.MultiDiGraph) -> None:
        # list(graph.nodes) でノード ID の一覧を配列にする（Ruby の to_a）。
        self._node_ids = list(graph.nodes)
        # [式 for n in リスト] はリスト内包表記
        # （Ruby の node_ids.map { |n| graph.nodes[n]["y"] }）。
        # それを np.array で NumPy 配列にする。lats[i] と node_ids[i] は同じノードを指す。
        self._lats = np.array([graph.nodes[n]["y"] for n in self._node_ids])
        self._lons = np.array([graph.nodes[n]["x"] for n in self._node_ids])

    def nearest(self, lat: float, lon: float) -> NearestNode:
        """指定した緯度経度に最も近いノード（交差点）と、その距離を返す。"""
        # 1点 (lat, lon) と、配列で渡した全ノードとの距離を「一度に」計算し、距離の配列を返す。
        distances = ox.distance.great_circle(lat, lon, self._lats, self._lons)
        # np.argmin は「最小値がある位置（添字）」を返す
        # （Ruby の distances.each_with_index.min_by { |d, _| d }[1]）。
        # NumPy の整数型を Python の int に変換してから、ノード ID の配列を引いている。
        i = int(np.argmin(distances))
        return NearestNode(node=self._node_ids[i], distance_m=float(distances[i]))


def nearest_node(graph: nx.MultiDiGraph, lat: float, lon: float) -> int:
    """指定した緯度経度に最も近いノード（交差点）を返す（1回だけ探すとき用）。

    何度も探すときは、NodeIndex を1回作って使い回す（毎回配列を作り直すと遅い）。
    """
    return NodeIndex(graph).nearest(lat, lon).node


# 名前の先頭の _ は「このモジュールの中だけで使う関数」という慣習
# （Ruby の private に近いが、強制力はない）。
def _cheapest_parallel_edge(
    graph: nx.MultiDiGraph, u: int, v: int, alpha: float
) -> tuple[int, dict[str, Any]]:
    """u→v 間に並行する区間が複数あるとき、コストが最小のものを返す。"""
    # graph[u][v] は {キー: 属性辞書} の辞書。辞書をそのまま min に渡すと「キー」を順に調べる。
    # lambda k: ... は無名関数（Ruby の ->(k) { ... }）。
    # つまり Ruby の graph[u][v].keys.min_by { |k| edge_cost(graph[u][v][k], alpha) } と同じ。
    key = min(graph[u][v], key=lambda k: edge_cost(graph[u][v][k], alpha))
    return key, graph[u][v][key]


# 戻り値の型 Callable[[引数の型...], 戻り値の型] は「関数」を表す（Ruby の Proc / lambda）。
def cost_function(alpha: float) -> Callable[[int, int, dict[int, dict[str, Any]]], float]:
    """NetworkX の探索関数に渡す「重み関数」を作る。

    MultiDiGraph では第3引数に {key: 属性辞書} が渡されるので、並行区間のうち最小コストを返す。
    返す関数は外側の引数 alpha を覚えている
    （クロージャ。Ruby のブロックが外の変数を見られるのと同じ）。
    経由地の選択（waypoints.py）でも同じコストで探索するため、関数として切り出している。
    """

    def weight(u: int, v: int, parallel_edges: dict[int, dict[str, Any]]) -> float:
        # min(式 for e in ...) はジェネレータ式。リストを作らずに順に値を出して最小を取る。
        # Ruby の parallel_edges.values.map { |e| edge_cost(e, alpha) }.min と同じ結果。
        return min(edge_cost(e, alpha) for e in parallel_edges.values())

    return weight


def find_route(graph: nx.MultiDiGraph, origin: int, destination: int, alpha: float) -> Route:
    """α を指定して origin → destination のルートを探索する。"""
    # 関数そのもの（重み関数）を引数として渡せる。
    # NetworkX はエッジを調べるたびに weight(u, v, 辞書) を呼ぶ。
    # Ruby で言えば method(:weight) や lambda を渡すイメージ。
    nodes = nx.shortest_path(graph, origin, destination, weight=cost_function(alpha))
    return route_from_nodes(graph, nodes, alpha)


def route_from_nodes(graph: nx.MultiDiGraph, nodes: list[int], alpha: float) -> Route:
    """通るノードの列から、通った区間を特定し、距離などを集計して Route にする。

    経由地を通るルート（区間ごとに探索してつないだノードの列）にも使う。
    """
    edges: list[EdgeKey] = []
    # a = b = c = 0.0 は3つの変数をまとめて 0.0 で初期化する（数値は変更不可なので共有しても安全）。
    length = risk_length = high_risk_length = 0.0
    # 通る交差点の事故（sum に式を渡すと、その合計。Ruby の nodes.sum { |n| ... }）
    accident_count = sum(graph.nodes[n].get(NodeAttr.ACCIDENT_COUNT, 0) for n in nodes)
    # 隣り合う2ノードを順に取り出す。Ruby の nodes.each_cons(2) { |u, v| ... } と同じ。
    #   nodes[:-1] … 最後の要素を除いたリスト（スライス。Ruby の nodes[0...-1]）
    #   nodes[1:]  … 先頭の要素を除いたリスト（Ruby の nodes[1..]）
    #   zip(a, b)  … 2つのリストを先頭から組にする（Ruby の a.zip(b)）
    #   strict=True … 長さが違ったらエラーにする（取りこぼしの防止）
    for u, v in zip(nodes[:-1], nodes[1:], strict=True):
        # 戻り値のタプル (キー, 属性辞書) を2つの変数に分解して受け取る。
        key, edge = _cheapest_parallel_edge(graph, u, v, alpha)
        edges.append((u, v, key))
        length += edge["length"]
        risk_length += edge["length"] * edge[EdgeAttr.RISK]
        if edge[EdgeAttr.RISK] >= HIGH_RISK_THRESHOLD:
            high_risk_length += edge["length"]
        accident_count += edge.get(EdgeAttr.ACCIDENT_COUNT, 0)

    return Route(
        alpha=alpha,
        nodes=nodes,
        edges=edges,
        length_m=length,
        # 出発地と目的地が同じ（距離0）だと 0 で割ってしまうので、そのときは 0.0 にする。
        mean_risk=risk_length / length if length > 0 else 0.0,
        high_risk_length_m=high_risk_length,
        accident_count=accident_count,
    )
