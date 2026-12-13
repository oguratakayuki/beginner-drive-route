"""道路グラフの全エッジにリスクスコアを付与する。

    risk(edge) = min(1, Σ weight_i × score_i(edge))

付与する属性:
  risk               : 0〜1 の float
  reasons            : 当てはまったリスク要因の理由文（list[str]）
  junction_penalty_m : 行き先の交差点を通る負担（メートル相当。事故の多い交差点ほど大きい）
"""

from typing import Any

import networkx as nx

from saferoute.core.roads import EdgeAttr, NodeAttr

# 丸括弧で囲むと、import する名前を複数行に分けて書ける。
from saferoute.core.scoring.factors import (
    AccidentFactor,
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
# - 事故（区間）は 0.3。下の交差点の負担 100m と組み合わせて、ルートへの影響を見て決めた
#   （scripts/compare_accidents.py）。六本松→天神では、距離がほぼ同じまま、通る場所の事故件数が
#   263件 → 114件に減った。これより重くしても、遠回りが増えるわりに件数は減らなかった。
# 変数名の後の `: list[RiskFactor]` は変数の型ヒント（実行時には影響しない）。
DEFAULT_FACTORS: list[RiskFactor] = [
    RoadClassFactor(weight=1.0),
    MultiLaneFactor(weight=0.2),
    NarrowRoadFactor(weight=0.2),
    AccidentFactor(weight=0.3),
]

# 事故の多い交差点（accident_score = 1）を通る負担を、何 m 余分に走るのと同じとみなすか。
# 交差点は長さがないので、区間のように「長さ × リスク」では表せない。そこで routing の
# コストに α × この値 × スコア を足す（α=2 なら、最も事故の多い交差点は 200m の遠回りと同じ）。
JUNCTION_PENALTY_M = 100.0


# 【Python の落とし穴】デフォルト引数（factors=DEFAULT_FACTORS）は、関数を定義した時に
# 1回だけ評価され、呼び出しのたびに同じオブジェクトが使い回される（Ruby は毎回評価し直す）。
# 関数の中で factors を書き換えると次の呼び出しにも影響するが、ここでは読むだけなので問題ない。
#
# 戻り値の `tuple[float, list[str]]` は「(リスク, 理由文のリスト) の2つ組」を返すという意味。
def score_edge(
    edge: dict[str, Any], factors: list[RiskFactor] = DEFAULT_FACTORS
) -> tuple[float, list[str]]:
    """1本のエッジのリスクと理由文を計算する。"""
    total = 0.0
    reasons: list[str] = []
    for factor in factors:
        result = factor.evaluate(edge)
        if result.score <= 0:
            continue  # 当てはまらない要因は、合計にも理由文にも入れない
        total += factor.weight * result.score
        # reason が None や空文字のときは偽になるので追加しない（`if result.reason`）。
        if result.reason:
            reasons.append(result.reason)  # append は Ruby の << / push
    # `return a, b` はタプル (a, b) を返す。Ruby の `return a, b`（配列を返す）とほぼ同じ。
    return min(1.0, total), reasons


def score_graph(
    graph: nx.MultiDiGraph,
    factors: list[RiskFactor] = DEFAULT_FACTORS,
    junction_penalty_m: float = JUNCTION_PENALTY_M,
) -> nx.MultiDiGraph:
    """グラフの全エッジに risk と reasons を書き込んで返す（グラフ自体を変更する）。"""
    # graph.edges(keys=True, data=True) は (始点, 終点, キー, 属性辞書) の4つ組を順に返す。
    # for 文で4つの変数に分解して受け取っている（Ruby の each { |u, v, key, edge| ... }）。
    # 名前の先頭の _ は「受け取るけれど使わない」という慣習（Ruby の |_u, _v| と同じ）。
    #
    # edge は NetworkX が持っている属性辞書そのもの（コピーではない）なので、
    # edge[EdgeAttr.RISK] = ... と書き込むとグラフ本体が変わる。
    for _u, v, _key, edge in graph.edges(keys=True, data=True):
        # 左辺に2つ並べると、戻り値のタプルを分解して代入する（Ruby の多重代入 a, b = ...）。
        edge[EdgeAttr.RISK], edge[EdgeAttr.REASONS] = score_edge(edge, factors)
        # 行き先の交差点 v の事故スコア（事故データがなければ 0）
        edge[EdgeAttr.JUNCTION_PENALTY_M] = junction_penalty_m * graph.nodes[v].get(
            NodeAttr.ACCIDENT_SCORE, 0.0
        )
    return graph
