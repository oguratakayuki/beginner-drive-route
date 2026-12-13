"""waypoints（練習シーンの候補地を経由地としてルートに組み込む）のテスト。

[このファイルが担保すること]
- 組み合わせ × 立ち寄る順番をすべて試し、総コストが最小のものを選ぶこと
- どの組み合わせも届かないときは「なし」を返すこと
- 寄り道が小さい候補を選び、その地点を通るルートを作ること（行って戻る道も含む）
- 遠回りの予算を超える候補しかなければ、無理に寄らないこと
- 候補地を交差点に対応づけるとき、同じ交差点に寄る候補と、道路から遠い候補を除くこと
- 全部のシーンには寄れないとき、寄れるシーンだけに寄ること

どれも DB を使わない（DB から読む部分は test_spot_store.py）。
"""

import math

import networkx as nx
import pytest

from saferoute.core.routing import NodeIndex
from saferoute.core.waypoints import (
    Candidate,
    NearbySpot,
    best_order,
    choose_waypoints,
    pick_candidates,
    plan_stops,
)

from conftest import CENTER, EAST


def candidate(node: int, kind: str = "convenience") -> Candidate:
    """テスト用の候補。経由地の選択で使うのは node（寄る交差点）だけなので、ほかは固定の値。"""
    return Candidate(
        spot_id=node, kind=kind, name=f"候補{node}", lat=0, lon=0, area_m2=None, node=node
    )


# ===========================================================================
# best_order（組み合わせと順番の選択。区間のコストは手で与える）
# ===========================================================================


def test_best_order_tries_all_combinations_and_orders():
    """シーン2つ（各2候補）から、総コスト最小の組と順番を選ぶこと。

    出発地 0 → 到着地 9。区間のコストを辞書で決めておく（書いていない区間は届かない）:
      0→1→3→9 = 10 + 10 + 10 = 30
      0→3→1→9 = 1 + 50 + 1   = 52
      0→2→4→9 = 1 + 1 + 1    = 3   ← 最小
      0→4→2→9 = 5 + 5 + 5    = 15
    """
    costs = {
        (0, 1): 10, (1, 3): 10, (3, 9): 10,
        (0, 3): 1, (3, 1): 50, (1, 9): 1,
        (0, 2): 1, (2, 4): 1, (4, 9): 1,
        (0, 4): 5, (4, 2): 5, (2, 9): 5,
    }  # fmt: skip

    # lambda a, b: ... は無名関数（Ruby の ->(a, b) { ... }）。届かない区間は無限大
    result = best_order(
        0,
        9,
        [[candidate(1), candidate(2)], [candidate(3), candidate(4)]],
        lambda a, b: costs.get((a, b), math.inf),
    )

    assert result is not None
    stops, total = result
    assert [c.node for c in stops] == [2, 4]
    assert total == 3


def test_best_order_returns_none_when_unreachable():
    """どの組み合わせも届かなければ None を返すこと（無限大のコストを採用しない）。"""
    assert best_order(0, 9, [[candidate(1)]], lambda a, b: math.inf) is None


# ===========================================================================
# choose_waypoints（小さな道路グラフで、実際に探索する）
# ===========================================================================


@pytest.fixture
def spur_graph() -> nx.MultiDiGraph:
    """まっすぐな道 1─2─3 と、2 から出る行き止まりの枝 2─4（50m）、2─5（300m）、2─6（5km）。

        4
        │50m
    1 ──2── 3      1→3 は 200m（各 100m）
        │300m      リスクはすべて 0（距離だけで比べる）
        5     2─6 は 5km（図では省略）
    """
    g = nx.MultiDiGraph()
    for a, b, length in [(1, 2, 100), (2, 3, 100), (2, 4, 50), (2, 5, 300), (2, 6, 5000)]:
        g.add_edge(a, b, length=float(length), risk=0.0)
        g.add_edge(b, a, length=float(length), risk=0.0)
    return g


def test_choose_waypoints_picks_smallest_detour(spur_graph):
    """寄り道の小さい候補（4 は往復100m、5 は往復600m）を選び、行って戻るルートにすること。"""
    result = choose_waypoints(spur_graph, 1, 3, [[candidate(5), candidate(4)]], alpha=2)

    assert result is not None
    assert [c.node for c in result.stops] == [4]
    assert result.route.nodes == [1, 2, 4, 2, 3]
    assert result.route.length_m == 300  # 200m ＋ 枝の往復 100m


def test_choose_waypoints_on_the_way_adds_no_distance(spur_graph):
    """候補がもともとの道の上（交差点 2）にあれば、距離は増えないこと。"""
    result = choose_waypoints(spur_graph, 1, 3, [[candidate(2)]], alpha=2)

    assert result is not None
    assert result.route.nodes == [1, 2, 3]
    assert result.route.length_m == 200


def test_choose_waypoints_two_scenes_in_best_order(spur_graph):
    """シーン2つ（4 と 5）に寄るとき、両方を通るルートになること。

    1→4→5→3 も 1→5→4→3 も、どちらも 2 を経由する同じ長さ（200 + 100 + 600 = 900m）。
    """
    result = choose_waypoints(
        spur_graph, 1, 3, [[candidate(4)], [candidate(5, "turnaround")]], alpha=2
    )

    assert result is not None
    assert {c.node for c in result.stops} == {4, 5}
    assert result.route.length_m == 900


def test_choose_waypoints_skips_detour_over_budget(spur_graph):
    """往復10km の寄り道は、予算（200m の2倍か、200m ＋ 3km の大きい方）を超えるので寄らないこと。

    担保すること: 練習のために、とんでもない遠回りをさせないこと。
    """
    assert choose_waypoints(spur_graph, 1, 3, [[candidate(6)]], alpha=2) is None


# ===========================================================================
# pick_candidates（候補地を交差点に対応づける）
# ===========================================================================


def nearby(spot_id: int, lat: float, lon: float) -> NearbySpot:
    return NearbySpot(spot_id=spot_id, name=f"店{spot_id}", lat=lat, lon=lon, area_m2=500.0)


def test_pick_candidates_dedupes_and_skips_far_spots(area_graph):
    """並び順を保ったまま、同じ交差点に寄る候補と、道路から遠い候補を除くこと。

    DB から寄り道が小さい順に読んだ、という想定で並べて渡す:
      店3 … 交差点 3 の 22m 北 → 残す（交差点 3）
      店1 … 十字路 2 の 11m 北 → 残す（交差点 2）
      店2 … 十字路 2 の 19m 西。店1 と同じ十字路 2 に寄ることになる → 除く
      店4 … どの交差点からも 1km 以上離れている → 除く
    """
    spots = [
        nearby(3, EAST[0] + 0.0002, EAST[1]),
        nearby(1, CENTER[0] + 0.0001, CENTER[1]),
        nearby(2, CENTER[0], CENTER[1] - 0.0002),
        nearby(4, CENTER[0] + 0.01, CENTER[1] + 0.01),
    ]

    found = pick_candidates(spots, NodeIndex(area_graph), "convenience")

    assert [c.name for c in found] == ["店3", "店1"]
    assert [c.node for c in found] == [3, 2]
    assert {c.kind for c in found} == {"convenience"}


def test_pick_candidates_stops_at_limit(area_graph):
    """limit 件そろったら、残りの候補地は見ないこと。"""
    spots = [nearby(3, *EAST), nearby(1, *CENTER)]

    found = pick_candidates(spots, NodeIndex(area_graph), "convenience", limit=1)

    assert [c.name for c in found] == ["店3"]


# ===========================================================================
# plan_stops（どのシーンにどう寄るか）
# ===========================================================================


def test_plan_stops_keeps_scene_that_fits(spur_graph):
    """両方のシーンには予算内で寄れないとき、寄れる方（交差点 4）だけに寄ること。

    方向転換の候補は 6（往復10km で予算を超える）、コンビニの候補は 4（往復100m）。
    担保すること: 片方が無理なせいで、もう片方まで諦めないこと。
    """
    groups = {"turnaround": [candidate(6, "turnaround")], "convenience": [candidate(4)]}

    result = plan_stops(spur_graph, 1, 3, groups, alpha=2)

    assert result.chosen is not None
    assert [c.node for c in result.chosen.stops] == [4]
    assert result.unavailable == ["turnaround"]


def test_plan_stops_reports_scenes_without_candidates_first(spur_graph):
    """候補がないシーンは、探索せずに「寄れない」とし、ほかのシーンには寄ること。"""
    groups = {"convenience": [candidate(4)], "turnaround": []}

    result = plan_stops(spur_graph, 1, 3, groups, alpha=2)

    assert result.chosen is not None
    assert [c.node for c in result.chosen.stops] == [4]
    assert result.unavailable == ["turnaround"]


def test_plan_stops_returns_none_when_no_scene_fits(spur_graph):
    """どのシーンにも寄れなければ、ルートは None で、全シーンが unavailable になること。"""
    groups = {"convenience": [candidate(6)], "turnaround": []}

    result = plan_stops(spur_graph, 1, 3, groups, alpha=2)

    assert result.chosen is None
    assert result.unavailable == ["turnaround", "convenience"]
