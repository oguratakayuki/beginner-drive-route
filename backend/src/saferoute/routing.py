"""リスクを考慮した最短経路探索（設計書 §4.2）。

    cost(edge) = length_m × (1 + α × risk(edge))

α（リスク回避度）は「risk=1 の道を何倍の距離に感じるか」を決める。
α=0 なら通常の最短経路（距離だけ）になり、比較のベースラインになる。

前提: グラフには scoring.score_graph で risk が付与済みであること。
"""

from dataclasses import dataclass
from typing import Any

import networkx as nx
import numpy as np
import osmnx as ox

# α の既定値。六本松→天神の比較（scripts/compare_alpha.py）で、
# 遠回り +13% で幹線道路の走行距離を 1,276m → 74m に減らせた値。
DEFAULT_ALPHA = 2.0

# 「リスクが高い道」とみなすしきい値。primary(0.8) 以上の幹線道路がここに入る。
HIGH_RISK_THRESHOLD = 0.7

# ルートを (u, v, key) の列で表す。MultiDiGraph では同じ2ノード間に
# 複数の道路区間がありうるので、どの区間を通ったかまで記録する。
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


def edge_cost(edge: dict[str, Any], alpha: float) -> float:
    """1本の道路区間のコスト（メートル相当）。"""
    return edge["length"] * (1 + alpha * edge["risk"])


def nearest_node(graph: nx.MultiDiGraph, lat: float, lon: float) -> int:
    """指定した緯度経度に最も近いノード（交差点）を返す。

    osmnx.distance.nearest_nodes は緯度経度のグラフだと scikit-learn が必要になる。
    対象エリアのノードは 2,000 個程度なので、全ノードとの距離を計算して最小を選ぶ。
    """
    node_ids = list(graph.nodes)
    lats = np.array([graph.nodes[n]["y"] for n in node_ids])
    lons = np.array([graph.nodes[n]["x"] for n in node_ids])
    distances = ox.distance.great_circle(lat, lon, lats, lons)
    return node_ids[int(np.argmin(distances))]


def _cheapest_parallel_edge(
    graph: nx.MultiDiGraph, u: int, v: int, alpha: float
) -> tuple[int, dict[str, Any]]:
    """u→v 間に並行する区間が複数あるとき、コストが最小のものを返す。"""
    key = min(graph[u][v], key=lambda k: edge_cost(graph[u][v][k], alpha))
    return key, graph[u][v][key]


def find_route(graph: nx.MultiDiGraph, origin: int, destination: int, alpha: float) -> Route:
    """α を指定して origin → destination のルートを探索する。"""

    # NetworkX に渡す重み関数。MultiDiGraph では第3引数に
    # {key: 属性辞書} が渡されるので、並行区間のうち最小コストを返す。
    def weight(u: int, v: int, parallel_edges: dict[int, dict[str, Any]]) -> float:
        return min(edge_cost(e, alpha) for e in parallel_edges.values())

    nodes = nx.shortest_path(graph, origin, destination, weight=weight)

    edges: list[EdgeKey] = []
    length = risk_length = high_risk_length = 0.0
    for u, v in zip(nodes[:-1], nodes[1:], strict=True):
        key, edge = _cheapest_parallel_edge(graph, u, v, alpha)
        edges.append((u, v, key))
        length += edge["length"]
        risk_length += edge["length"] * edge["risk"]
        if edge["risk"] >= HIGH_RISK_THRESHOLD:
            high_risk_length += edge["length"]

    return Route(
        alpha=alpha,
        nodes=nodes,
        edges=edges,
        length_m=length,
        mean_risk=risk_length / length if length > 0 else 0.0,
        high_risk_length_m=high_risk_length,
    )
