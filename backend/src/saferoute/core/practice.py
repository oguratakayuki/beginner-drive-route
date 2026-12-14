"""ルートの中で練習できる動作（右折・合流・車線変更など）を数える（設計書 step3 §6.4）。

「コンビニに駐車」のような地点型のシーンは、経由地としてルートに組み込む（waypoints.py）。
「右折」「合流」のような動作型のシーンは、まずルートに含まれる回数を数えて表示する。
画面では「このルートで練習できること：信号のある交差点で右折 ×2、合流 ×1」のように出し、
最短経路と並べて比べられるようにする。

曲がる角度・大きな道路・合流の判定は、要注意ポイント（caution.py）と同じ関数を使う。
"""

from dataclasses import dataclass

import networkx as nx

from saferoute.core.roads import (
    approach_bearing,
    departure_bearing,
    is_merge,
    lanes_per_direction,
    turn_angle,
)
from saferoute.core.routing import Route

# 曲がったとみなす角度（caution.py の TURN_MIN_DEG と同じ考え方）
TURN_MIN_DEG = 45
# これ以上は「転回（Uターン）」。経由地に寄って戻るときに出るが、右左折の練習には数えない
U_TURN_DEG = 150
# 交差点とみなす接続道路の数（2 以下は分岐のないカーブ）
JUNCTION_STREETS = 3
# 車線変更を練習できる区間：片側2車線以上の道路が、続けてこの長さ（m）以上
LANE_CHANGE_MIN_LENGTH_M = 300.0

# 数える動作と、画面に出す名前。この順番で表示する
SKILLS = {
    "right_turn_signal": "信号のある交差点で右折",
    "right_turn": "信号のない交差点で右折",
    "left_turn": "交差点で左折",
    "merge": "大きな道路への合流",
    "lane_change": "車線変更ができる区間",  # 片側2車線以上が 300m 以上続く区間
}


@dataclass(frozen=True)
class SkillCount:
    """練習できる動作1種類と、ルートの中での回数。"""

    kind: str
    label: str
    count: int


def has_traffic_signal(node_data: dict) -> bool:
    """交差点に信号があるか。OSM のノードのタグ highway=traffic_signals（道路グラフに 4,465か所）。

    案内リスト（guidance.py）でも同じ判定を使う。
    """
    return node_data.get("highway") == "traffic_signals"


def classify_turn(angle: float, street_count: int, has_signal: bool) -> str | None:
    """1つの交差点での動きを、右折・左折のどれかに分ける（当てはまらなければ None）。

    純粋関数なので、グラフなしでテストできる。angle は + が右折（caution.turn_angle と同じ）。
    """
    if street_count < JUNCTION_STREETS or abs(angle) >= U_TURN_DEG:
        return None
    if angle >= TURN_MIN_DEG:
        return "right_turn_signal" if has_signal else "right_turn"
    if angle <= -TURN_MIN_DEG:
        return "left_turn"
    return None


def count_lane_change_stretches(stretches: list[tuple[int, float]]) -> int:
    """(片側の車線数, 長さ) の列から、「片側2車線以上が 300m 以上続く」回数を数える。

    例: [(2, 200), (2, 150), (1, 50), (3, 400)] → 2本目までで 350m（1回）、最後に 400m（1回）= 2
    """
    count = 0
    run = 0.0  # 今続いている、片側2車線以上の長さ
    # 最後に (0, 0) を足して、続いている区間を最後に締めくくる（番兵）
    for lanes, length in [*stretches, (0, 0.0)]:
        if lanes >= 2:
            run += length
            continue
        if run >= LANE_CHANGE_MIN_LENGTH_M:
            count += 1
        run = 0.0
    return count


def count_skills(graph: nx.MultiDiGraph, route: Route) -> list[SkillCount]:
    """ルートの中で練習できる動作を数える。回数が 0 のものは入れない。"""
    # Counter のような辞書：{"right_turn": 2, ...}。dict.fromkeys で全部 0 から始める
    counts = dict.fromkeys(SKILLS, 0)

    # 隣り合う2区間（進入, 退出）ごとに、つなぎ目の交差点での動きを調べる（caution.py と同じ）
    for edge_in, edge_out in zip(route.edges[:-1], route.edges[1:], strict=True):
        node = edge_in[1]
        angle = turn_angle(approach_bearing(graph, *edge_in), departure_bearing(graph, *edge_out))
        data = graph.nodes[node]
        turn = classify_turn(
            angle,
            data.get("street_count", 0),
            has_traffic_signal(data),
        )
        if turn:
            counts[turn] += 1
        if is_merge(graph.edges[edge_in], graph.edges[edge_out]):
            counts["merge"] += 1

    counts["lane_change"] = count_lane_change_stretches(
        [(lanes_per_direction(graph.edges[e]), graph.edges[e]["length"]) for e in route.edges]
    )
    return [SkillCount(kind, SKILLS[kind], n) for kind, n in counts.items() if n > 0]
