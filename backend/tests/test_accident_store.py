"""accident_store（事故件数を DB から読み、グラフに書き込む）のテスト。

[このファイルが担保すること]
- DB が使えないときは、グラフに何も書き込まずに、事故なしで続けられること
- 割り当ての結果を、交差点・区間ごとの件数と期間にまとめて読み込むこと（Docker の DB が必要）

平滑化の計算そのものは test_accident_risk.py で確かめている。
"""

import pytest
from sqlalchemy import create_engine

import saferoute.infra.accident_store as accident_store
from saferoute.infra.accident_store import attach_accidents, load_accident_counts
from saferoute.infra.road_store import assign_accidents, load_roads

from conftest import add_accident


def test_attach_accidents_without_db_keeps_graph_unchanged(area_graph, monkeypatch):
    """DB に接続できないときは False を返し、グラフに何も書き込まないこと。

    担保すること: DB を起動していなくても、API が（事故を考慮せずに）起動できること。
    monkeypatch は、テストの間だけ関数を差し替える pytest の仕組み
    （RSpec の allow(...).to receive に近い）。
    ここでは接続先を、誰も待ち受けていないポートに差し替えている。
    """
    unreachable = create_engine("postgresql+psycopg://x:x@127.0.0.1:1/x")
    monkeypatch.setattr(accident_store, "make_engine", lambda: unreachable)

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
