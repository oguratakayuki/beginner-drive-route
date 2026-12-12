"""accident_risk（事故件数の平滑化とグラフへの書き込み）のテスト。

[このファイルが担保すること]
- 平滑化の前提（ガンマ分布）を、手計算どおりに求めること
- 記録が少ない場所ほど、全体の平均に引き寄せられること（偶然の1件に振り回されない）
- 相対リスクを 0〜1 のスコアに直す変換が、平均以下で 0、上限で 1 になること
- 対面通行の往復2本の両方に、同じ件数とスコアが書き込まれること
- DB が使えないときは、事故なしで続けられること
"""

import math

import pytest
from sqlalchemy import create_engine

import saferoute.accident_risk as accident_risk
from saferoute.accident_risk import (
    RELATIVE_RISK_FOR_MAX_SCORE,
    AccidentCounts,
    GammaPrior,
    apply_accident_counts,
    attach_accidents,
    fit_gamma_prior,
    load_accident_counts,
    posterior_rate,
    relative_risk_score,
)
from saferoute.road_store import assign_accidents, load_roads

from conftest import add_accident

# ===========================================================================
# 平滑化の計算（純粋関数）
# ===========================================================================


def test_fit_gamma_prior_by_hand():
    """4か所で件数 [0, 0, 0, 4]（機会の量はすべて 1）のとき、手計算どおりになること。

    手計算:
      平均 m = 4 / 4 = 1
      ばらつき v = [(0-1)² - 1] × 3 + [(4-1)² - 1] = 0 + 8 → 8 / 4 = 2
      率 b = m / v = 0.5、形 a = m × b = 0.5
    """
    prior = fit_gamma_prior([0, 0, 0, 4], [1, 1, 1, 1])

    assert prior.shape == pytest.approx(0.5)
    assert prior.rate == pytest.approx(0.5)
    assert prior.mean == pytest.approx(1.0)


def test_fit_gamma_prior_without_extra_spread_treats_all_places_as_average():
    """場所ごとの差がポアソン分布の揺れより小さいとき、すべての場所を平均とみなすこと。

    担保すること: 件数がそろっているデータで、0 割りや負の値にならないこと。
    """
    prior = fit_gamma_prior([1, 1, 1, 1], [1, 1, 1, 1])

    assert posterior_rate(0, 1, prior) == pytest.approx(1.0)
    assert posterior_rate(5, 1, prior) == pytest.approx(1.0)


def test_fit_gamma_prior_rejects_no_accidents():
    """件数がすべて 0 なら、前提を求められないのでエラーにすること。"""
    with pytest.raises(ValueError, match="平滑化"):
        fit_gamma_prior([0, 0], [1, 1])


def test_posterior_shrinks_little_data_toward_mean():
    """同じ「1m あたり 0.1件」でも、記録が少ない場所ほど全体の平均に近づくこと。

    担保すること: 短い区間でたまたま1件あっただけで「危険」と決めつけないこと。
    全体の平均を 0.01件/m（a=1, b=100）として:
      10m で1件  → (1 + 1) / (10 + 100)    = 0.018（平均の約2倍）
      1000m で100件 → (100 + 1) / (1000 + 100) = 0.092（観測の 0.1 に近い）
    """
    prior = GammaPrior(shape=1.0, rate=100.0)

    short = posterior_rate(1, 10.0, prior)
    long = posterior_rate(100, 1000.0, prior)

    assert short == pytest.approx(2 / 110)
    assert long == pytest.approx(101 / 1100)
    assert short < long


@pytest.mark.parametrize(
    ("relative_risk", "expected"),
    [
        (0.5, 0.0),  # 平均より少ない → 0
        (1.0, 0.0),  # 平均と同じ → 0
        (math.sqrt(RELATIVE_RISK_FOR_MAX_SCORE), 0.5),  # 対数でちょうど半分
        (RELATIVE_RISK_FOR_MAX_SCORE, 1.0),  # 上限
        (100.0, 1.0),  # 上限を超えても 1
    ],
)
def test_relative_risk_score(relative_risk, expected):
    """相対リスクを対数で 0〜1 に直すこと。"""
    assert relative_risk_score(relative_risk) == pytest.approx(expected)


# ===========================================================================
# グラフへの書き込み
# ===========================================================================


def test_apply_accident_counts_writes_nodes_and_both_directions(area_graph):
    """交差点と区間に件数・スコアを書き込み、対面通行は往復とも同じ値になること。

    area_graph の十字路（ノード2）に5件、区間 1-2 に3件があるとする。
    担保すること: 逆向きのエッジ（2→1）でも件数を引けること。DB には u < v の1本しかないため。

    平滑化の前提は「3方向以上に分かれる地点」で求めるので、area_graph の行き止まり
    （ノード1, 3〜6）も交差点として扱う。そうしないと交差点が1か所だけになり、ばらつきを測れない。
    """
    for node in area_graph.nodes:
        area_graph.nodes[node]["street_count"] = 3
    counts = AccidentCounts(first_year=2019, last_year=2025, nodes={2: 5}, edges={(1, 2, 0): 3})

    apply_accident_counts(area_graph, counts)

    assert area_graph.nodes[2]["accident_count"] == 5
    assert area_graph.nodes[2]["accident_score"] > 0
    assert area_graph.nodes[4]["accident_count"] == 0
    assert area_graph.nodes[4]["accident_score"] == 0
    for u, v in [(1, 2), (2, 1)]:
        assert area_graph.edges[u, v, 0]["accident_count"] == 3
    forward, backward = area_graph.edges[1, 2, 0], area_graph.edges[2, 1, 0]
    assert forward["accident_score"] > 0
    assert forward["accident_score"] == backward["accident_score"]
    assert area_graph.edges[2, 3, 0]["accident_score"] == 0
    assert area_graph.graph["accident_period"] == "2019〜2025年"


def test_attach_accidents_without_db_keeps_graph_unchanged(area_graph, monkeypatch):
    """DB に接続できないときは False を返し、グラフに何も書き込まないこと。

    担保すること: DB を起動していなくても、API が（事故を考慮せずに）起動できること。
    monkeypatch は、テストの間だけ関数を差し替える pytest の仕組み
    （RSpec の allow(...).to receive に近い）。
    ここでは接続先を、誰も待ち受けていないポートに差し替えている。
    """
    unreachable = create_engine("postgresql+psycopg://x:x@127.0.0.1:1/x")
    monkeypatch.setattr(accident_risk, "make_engine", lambda: unreachable)

    assert attach_accidents(area_graph) is False
    assert "accident_count" not in area_graph.nodes[2]
    assert "accident_period" not in area_graph.graph


# ===========================================================================
# DB からの読み込み（Docker の DB が必要）
# ===========================================================================


@pytest.mark.db
def test_load_accident_counts_groups_by_place(session, area_graph):
    """割り当ての結果を、交差点・区間ごとの件数と期間にまとめて読み込むこと。"""
    load_roads(session, area_graph)
    add_accident(session, "0001", "01", 33.5851, 130.385, year=2019)  # 交差点2
    add_accident(session, "0002", "01", 33.5849, 130.385, year=2023)  # 交差点2
    add_accident(session, "0003", "14", 33.58505, 130.3855, year=2025)  # 区間 2-3
    assign_accidents(session)
    session.commit()

    counts = load_accident_counts(session)

    assert counts.nodes == {2: 2}
    assert counts.edges == {(2, 3, 0): 1}
    assert counts.period == "2019〜2025年"
