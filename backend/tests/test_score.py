"""score_edge / score_graph（リスクの合算）のテスト。

[このファイルが担保すること]
- 各 Factor の結果が「Σ 重み × スコア、上限 1」で正しく合算されること
- 当てはまった要因の理由文が、順番どおりに残ること
- グラフの全エッジに risk と reasons が書き込まれること（書き漏れがあると、後のルート探索で
  KeyError になる）

個々の Factor の判定は test_factors.py で確かめているので、ここでは「合算の仕組み」に集中する。
"""

import networkx as nx
import pytest

from saferoute.core.scoring import score_edge, score_graph


def test_score_edge_sums_weighted_factors():
    """重み付き和が設計どおりになり、当てはまった要因の理由文だけが残ること。

    計算: 主要地方道 1.0×0.8 + 片側2車線 0.2×0.5 + 狭い道 0.2×0 = 0.9
    狭い道（NarrowRoadFactor）は当てはまらないので、理由文には入らないことも確かめている。
    """
    # 関数が返すタプル (リスク, 理由文) を2つの変数に分解して受け取る。
    risk, reasons = score_edge({"highway": "primary", "lanes": "4", "oneway": False})
    # 0.8 + 0.1 は浮動小数点の誤差で 0.9000000000000001 になりうるので、approx で比較する。
    assert risk == pytest.approx(0.9)
    # リストの == は「要素と順番がすべて同じ」（Ruby の配列の == と同じ）。
    assert reasons == ["主要地方道(primary)", "片側2車線"]


def test_score_edge_is_capped_at_one():
    """合計が 1 を超えても、リスクは 1.0 で止まること。

    計算: trunk 1.0 + 片側3車線 0.2×1.0 = 1.2 → 1.0
    担保すること: リスクが常に 0〜1 に収まること（経路コストや色分けの前提）。
    """
    # `_` は「受け取るけれど使わない」変数（ここでは理由文を見ない）。
    risk, _ = score_edge({"highway": "trunk", "lanes": "6", "oneway": False})
    assert risk == 1.0


def test_score_graph_writes_attributes_to_every_edge():
    """グラフの全エッジに risk（0〜1）と reasons（リスト）が書き込まれること。

    往復の生活道路（1⇄2）と一方通行の市道（2→3）という、性質の違うエッジを混ぜて確かめる。
    """
    # 手作りの小さなグラフ。add_edge(始点, 終点, 属性=値, ...) でエッジと属性を追加する
    # （キーワード引数がそのまま属性辞書になる）。
    graph = nx.MultiDiGraph()
    graph.add_edge(1, 2, highway="residential", lanes="1", oneway=False)
    graph.add_edge(2, 1, highway="residential", lanes="1", oneway=False)
    graph.add_edge(2, 3, highway="tertiary", oneway=True)

    score_graph(graph)

    # 全エッジについて確かめる（1本でも書き漏れがあれば失敗する）。
    for _u, _v, edge in graph.edges(data=True):
        # 0.0 <= x <= 1.0 は「範囲内か」を1つの式で書ける Python の連鎖比較
        # （Ruby の x.between?(0.0, 1.0)）。
        assert 0.0 <= edge["risk"] <= 1.0
        assert isinstance(edge["reasons"], list)
    # 代表して1本の値も確かめる: 生活道路 0.3 + 対面1車線 0.2×1.0 = 0.5
    # graph.edges[1, 2, 0] は「1→2 の0本目のエッジ」の属性辞書。
    assert graph.edges[1, 2, 0]["risk"] == pytest.approx(0.5)


def test_score_graph_writes_junction_penalty_from_destination_node():
    """各エッジの junction_penalty_m が「行き先の交差点のスコア × 負担の m」になること。

    担保すること: 交差点の負担を、その交差点に入るエッジに付けていること（出るエッジではない）。
    """
    g = nx.MultiDiGraph()
    g.add_node(1, accident_score=0.0)
    g.add_node(2, accident_score=0.5)
    g.add_edge(1, 2, highway="residential", length=100.0)
    g.add_edge(2, 1, highway="residential", length=100.0)

    score_graph(g, junction_penalty_m=100.0)

    assert g.edges[1, 2, 0]["junction_penalty_m"] == 50.0  # 2 に入る
    assert g.edges[2, 1, 0]["junction_penalty_m"] == 0.0  # 1 に入る
