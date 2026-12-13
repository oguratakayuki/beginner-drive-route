"""practice（ルートの中で練習できる動作を数える）のテスト。

[このファイルが担保すること]
- 交差点での動きを、信号のある右折・信号のない右折・左折に正しく分けること
- 交差点ではないカーブや、経由地で折り返す転回（Uターン）を、右左折に数えないこと
- 片側2車線以上が 300m 以上続く区間を、車線変更の練習区間として1回に数えること
- 実際のルートで、右折・合流を数え、回数 0 の動作は入れないこと
"""

import pytest

from saferoute.core.practice import classify_turn, count_lane_change_stretches, count_skills
from saferoute.core.routing import find_route


@pytest.mark.parametrize(
    ("angle", "street_count", "has_signal", "expected"),
    [
        (90, 4, True, "right_turn_signal"),  # 信号のある十字路で右折
        (90, 4, False, "right_turn"),  # 信号のない十字路で右折
        (-90, 3, True, "left_turn"),  # 左折は信号の有無で分けない
        (10, 4, True, None),  # 直進
        (90, 2, False, None),  # 分岐のないカーブ（交差点ではない）
        (180, 4, False, None),  # 転回（経由地に寄って戻るときなど）
        (-160, 3, False, None),  # 左回りの転回
    ],
)
def test_classify_turn(angle, street_count, has_signal, expected):
    """角度・交差点の大きさ・信号の有無から、右折・左折を判定すること。"""
    assert classify_turn(angle, street_count, has_signal) == expected


@pytest.mark.parametrize(
    ("stretches", "expected"),
    [
        ([(2, 200), (2, 150), (1, 50), (3, 400)], 2),  # 350m と 400m の2か所
        ([(2, 200), (1, 50), (2, 200)], 0),  # 途中で途切れて、どちらも 300m 未満
        ([(1, 1000)], 0),  # 片側1車線だけ
        ([(2, 300)], 1),  # ちょうど 300m（最後の区間で終わっても数える）
        ([], 0),
    ],
)
def test_count_lane_change_stretches(stretches, expected):
    """片側2車線以上が続く長さを足し、300m 以上なら1回と数えること。"""
    assert count_lane_change_stretches(stretches) == expected


def test_count_skills_on_crossroad(area_graph):
    """area_graph の 1 → 3（生活道路を北上し、十字路 2 で primary へ右折）を数えること。

    十字路 2 には信号がないので「信号のない交差点で右折」1回、primary に入るので「合流」1回。
    左折・車線変更は 0 回なので、結果に入らない。
    """
    route = find_route(area_graph, 1, 3, alpha=0)

    skills = {s.kind: s.count for s in count_skills(area_graph, route)}

    assert skills == {"right_turn": 1, "merge": 1}


def test_count_skills_with_signal(area_graph):
    """十字路 2 に信号があれば、「信号のある交差点で右折」として数えること。"""
    area_graph.nodes[2]["highway"] = "traffic_signals"  # OSM のノードのタグ
    route = find_route(area_graph, 1, 3, alpha=0)

    skills = {s.kind: s.count for s in count_skills(area_graph, route)}

    assert skills == {"right_turn_signal": 1, "merge": 1}
