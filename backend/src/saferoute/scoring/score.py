"""道路グラフの全エッジにリスクスコアを付与する。

    risk(edge) = min(1, Σ weight_i × score_i(edge))

付与する属性:
  risk    : 0〜1 の float
  reasons : 当てはまったリスク要因の理由文（list[str]）
"""

from typing import Any

import networkx as nx

from saferoute.scoring.factors import (
    MultiLaneFactor,
    NarrowRoadFactor,
    RiskFactor,
    RoadClassFactor,
)

# 使用する Factor と重み。重みの調整はここだけで行う。
# - 道路種別は値自体が 0〜1 に調整済みなので、重み 1.0 でそのまま効かせる。
# - 車線数系は道路種別への「上乗せ」として小さめにする（仮説値）。
#   例: 片側2車線の主要地方道 = 0.8 + 0.2×0.5 = 0.9
#       対面1車線の生活道路   = 0.3 + 0.2×1.0 = 0.5（県道と同程度）
DEFAULT_FACTORS: list[RiskFactor] = [
    RoadClassFactor(weight=1.0),
    MultiLaneFactor(weight=0.2),
    NarrowRoadFactor(weight=0.2),
]


def score_edge(
    edge: dict[str, Any], factors: list[RiskFactor] = DEFAULT_FACTORS
) -> tuple[float, list[str]]:
    """1本のエッジのリスクと理由文を計算する。"""
    total = 0.0
    reasons: list[str] = []
    for factor in factors:
        result = factor.evaluate(edge)
        if result.score <= 0:
            continue
        total += factor.weight * result.score
        if result.reason:
            reasons.append(result.reason)
    return min(1.0, total), reasons


def score_graph(
    graph: nx.MultiDiGraph, factors: list[RiskFactor] = DEFAULT_FACTORS
) -> nx.MultiDiGraph:
    """グラフの全エッジに risk と reasons を書き込んで返す（グラフ自体を変更する）。"""
    for _u, _v, _key, edge in graph.edges(keys=True, data=True):
        edge["risk"], edge["reasons"] = score_edge(edge, factors)
    return graph
