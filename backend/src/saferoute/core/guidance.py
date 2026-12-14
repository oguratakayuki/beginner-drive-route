"""ルートの案内リスト（カーナビのような順番の手順）を作る。

設計は docs/features/17-route-steps.md（Issue #27）。

ルートの交差点を順に調べ、「曲がる・合流する・立ち寄る・要注意」の交差点だけを手順にする。
ただ直進するだけの交差点は手順にせず、次の手順までの距離（distance_m）にまとめる。

    出発 ─(17m)─▶ 左折 ─(66m)─▶ 左折 → 国道202号 ⚠ ─(120m)─▶ 【コンビニに駐車】 … ─▶ 到着

曲がりの判定（practice.classify_turn）と合流の判定（roads.is_merge）は、
「このルートで練習できること」と同じ関数を使う（同じ交差点で、表示が食い違わないように）。
"""

from dataclasses import dataclass

import networkx as nx

from saferoute.core.caution import Caution
from saferoute.core.practice import SKILLS, TURN_MIN_DEG, classify_turn, has_traffic_signal
from saferoute.core.roads import (
    approach_bearing,
    as_list,
    departure_bearing,
    is_merge,
    turn_angle,
)
from saferoute.core.routing import Route
from saferoute.core.waypoints import SCENES, Candidate

# 手順の種類と、画面に出す日本語。右折・左折は「練習できること」と同じ言葉にする
STEP_LABELS = {
    "start": "出発",
    "right_turn_signal": SKILLS["right_turn_signal"],  # 信号のある交差点で右折
    "right_turn": SKILLS["right_turn"],  # 信号のない交差点で右折
    "left_turn": SKILLS["left_turn"],  # 交差点で左折
    "merge": "大きな道路に合流",
    "curve": "カーブ",
    "straight": "直進",
    "stop": "立ち寄る",  # 実際の表示は「コンビニに駐車：店名」（_stop_label）
    "arrive": "到着",
}


@dataclass(frozen=True)
class Step:
    """案内の手順1つ。"""

    kind: str  # STEP_LABELS のキー
    label: str  # 画面に出す日本語
    distance_m: float  # ひとつ前の手順から、この手順までの距離（直進の部分をまとめたもの）
    lat: float
    lon: float
    road: str | None = None  # 曲がった先の道路の名前（OSM に名前がない道は None）
    caution_index: int | None = None  # 要注意ポイントの一覧の何番目か（要注意でなければ None）
    stop_order: int | None = None  # 立ち寄る場所の何番目か（1 から。立ち寄りでなければ None）


def build_steps(
    graph: nx.MultiDiGraph,
    route: Route,
    cautions: list[Caution],
    stops: list[Candidate],
) -> list[Step]:
    """ルートを、出発から到着までの案内の手順にする。

    cautions は find_cautions の結果（その順番が caution_index になる）、
    stops は立ち寄る順の経由地（その順番が stop_order になる）。
    """
    # 交差点 → 何番目か、の辞書。
    # enumerate(リスト) は (番号, 要素) を順に返す（Ruby の each_with_index）
    caution_index = {c.node: i for i, c in enumerate(cautions)}
    stop_order = {c.node: order for order, c in enumerate(stops, 1)}

    steps = [_step(graph, route.nodes[0], "start", STEP_LABELS["start"], 0.0)]
    distance = 0.0  # 前の手順から、今の交差点までの距離
    # 隣り合う2区間（進入, 退出）ごとに、つなぎ目の交差点を調べる（caution.py・practice.py と同じ）
    for edge_in, edge_out in zip(route.edges[:-1], route.edges[1:], strict=True):
        distance += graph.edges[edge_in]["length"]
        node = edge_in[1]
        kind = _step_kind(graph, edge_in, edge_out, node in caution_index, node in stop_order)
        if kind is None:  # ただの直進：手順にせず、距離だけ次に持ち越す
            continue
        label = _stop_label(stops[stop_order[node] - 1]) if kind == "stop" else STEP_LABELS[kind]
        names = as_list(graph.edges[edge_out].get("name"))
        steps.append(
            _step(
                graph,
                node,
                kind,
                label,
                distance,
                road=str(names[0]) if names else None,
                # 辞書の .get(キー) は、キーがなければ None を返す（Ruby の hash[key]）
                caution_index=caution_index.get(node),
                stop_order=stop_order.get(node),
            )
        )
        distance = 0.0

    if route.edges:  # 最後の区間の長さを足して到着
        distance += graph.edges[route.edges[-1]]["length"]
    steps.append(_step(graph, route.nodes[-1], "arrive", STEP_LABELS["arrive"], distance))
    return steps


def _step_kind(
    graph: nx.MultiDiGraph,
    edge_in: tuple[int, int, int],
    edge_out: tuple[int, int, int],
    is_caution: bool,
    is_stop: bool,
) -> str | None:
    """1つの交差点の手順の種類。手順にしない（ただの直進）なら None。

    優先：立ち寄る場所 → 右折・左折 → 合流 → 要注意（カーブ・直進）
    """
    if is_stop:  # 経由地で U ターンする交差点も、ここで「立ち寄る」になる
        return "stop"
    node = edge_in[1]
    angle = turn_angle(approach_bearing(graph, *edge_in), departure_bearing(graph, *edge_out))
    data = graph.nodes[node]
    turn = classify_turn(angle, data.get("street_count", 0), has_traffic_signal(data))
    if turn:
        return turn
    if is_merge(graph.edges[edge_in], graph.edges[edge_out]):
        return "merge"
    if is_caution:
        # 交差点ではない曲がり角（鋭角のカーブなど）は「カーブ」、それ以外は「直進」
        return "curve" if abs(angle) >= TURN_MIN_DEG else "straight"
    return None


def _stop_label(stop: Candidate) -> str:
    """立ち寄る場所の表示。例: 'コンビニに駐車：ファミリーマート'（名前がなければシーン名だけ）"""
    scene = SCENES.get(stop.kind, stop.kind)
    return f"{scene}：{stop.name}" if stop.name else scene


# `*,` より後ろの引数は、名前を付けて渡す必要がある（キーワード専用引数。Ruby の road: nil に近い）
def _step(
    graph: nx.MultiDiGraph,
    node: int,
    kind: str,
    label: str,
    distance: float,
    *,
    road: str | None = None,
    caution_index: int | None = None,
    stop_order: int | None = None,
) -> Step:
    data = graph.nodes[node]
    return Step(
        kind=kind,
        label=label,
        distance_m=distance,
        lat=data["y"],
        lon=data["x"],
        road=road,
        caution_index=caution_index,
        stop_order=stop_order,
    )
