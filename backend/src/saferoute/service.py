"""出発地・到着地の緯度経度から、画面に返すルート一式を作る。

API（api.py）とコマンド（scripts/run_route.py）の両方から使う「処理の流れ」をここにまとめる。
個々の計算（経路探索・要注意ポイント・GeoJSON 変換）は各モジュールに任せ、
このファイルでは「入力のチェック」と「呼び出す順番」だけを担当する。

    緯度経度 ─▶ 入力チェック ─▶ 最寄りの交差点 ─▶ ルート探索（α と α=0）
            ─▶（練習シーンがあれば）経由地を選んでルートを作り直す
            ─▶ 要注意ポイント・練習できる動作 ─▶ GeoJSON 4種類
"""

from collections.abc import Sequence
from dataclasses import dataclass, field

import networkx as nx

from saferoute.caution import Caution, find_cautions
from saferoute.export import GeoJSON, cautions_to_geojson, route_to_geojson, waypoints_to_geojson
from saferoute.network import RoadNetwork
from saferoute.practice import SkillCount, count_skills
from saferoute.routing import Route, find_route
from saferoute.waypoints import SCENES, Candidate, CandidateFinder, LatLon, plan_stops

# LatLon は (緯度, 経度) のタプルの別名（型エイリアス）。
# CandidateFinder は練習シーンの候補を集めるものの型。API では DB 版
# （spot_store.DbCandidateFinder）を渡し、テストでは手で作った候補を返す偽物を渡す。
# こうしておくと、service は DB を知らずに済む（依存性の注入）。

# α の上限。設計書の分析で、α が 3.64 を超えるとルートが変わらなくなったので、余裕を持たせて 10。
MAX_ALPHA = 10.0

# 地点から最寄りの交差点までの距離の上限（メートル）。
# 県の境界は海の上まで含むので、海をクリックすると「いちばん近い岸の交差点」が選ばれてしまう。
# 遠すぎる場合は、ルートの出発点が利用者の意図と違う場所になるのでエラーにする。
# 山道では交差点の間が長いこともあるので、ゆとりを持たせて 1km にしている。
MAX_SNAP_DISTANCE_M = 1000.0


# 利用者の入力が原因で計算できないときの例外。
# `class X(ValueError)` は ValueError を継承する（Ruby の class X < ArgumentError に近い）。
# API はこの例外を 400 エラー（リクエストの誤り）に変換し、メッセージをそのまま画面に返す。
class RouteRequestError(ValueError):
    """入力（地点・α）が原因でルートを作れないことを表す。メッセージは利用者向けの日本語。"""


@dataclass(frozen=True)
class RoutePlan:
    """1回のリクエストで作るもの一式。"""

    route: Route  # リスクを考慮したルート（練習シーンがあれば経由地を通る）
    baseline: Route  # 比較用の最短経路（α=0、経由地なし）
    cautions: list[Caution]  # ルート上の要注意ポイント
    skills: list[SkillCount]  # このルートで練習できる動作（回数 0 のものは入らない）
    baseline_skills: list[SkillCount]  # 比較用の最短経路で練習できる動作
    stops: list[Candidate] = field(default_factory=list)  # 立ち寄る順の経由地
    unavailable: list[str] = field(default_factory=list)  # 寄れなかった練習シーン


def parse_latlon(text: str) -> LatLon:
    """'33.5806,130.3776' のような文字列を (緯度, 経度) の数値にする。

    形式が違うときは RouteRequestError にする（API で 400 エラーとして返すため）。
    """
    # text.split(",") は Ruby と同じ文字列の分割。要素数が2でなければ形式の誤り。
    parts = text.split(",")
    if len(parts) != 2:
        raise RouteRequestError(f"'緯度,経度' の形式で指定してください: {text}")
    try:
        # float() は数値に変換できない文字列だと ValueError を投げる
        # （Ruby の Float("abc") と同じ）。
        # (float(p) for p in parts) で各部分を数値にし、左辺の2変数に分解して代入する。
        lat, lon = (float(p) for p in parts)
    except ValueError:
        # `from None` は「元の例外（ValueError）を表示しない」指定。
        # 利用者向けのメッセージだけを残し、内部の詳細を出さない。
        raise RouteRequestError(f"緯度・経度は数値で指定してください: {text}") from None
    return lat, lon


def plan_route(
    network: RoadNetwork,
    origin: LatLon,
    destination: LatLon,
    alpha: float,
    scenes: Sequence[str] = (),
    finder: CandidateFinder | None = None,
) -> RoutePlan:
    """出発地 → 到着地のルート・比較用の最短経路・要注意ポイントを作る。

    次の場合は RouteRequestError を投げる（どれも利用者の入力が原因）:
      - α が 0〜MAX_ALPHA の範囲外
      - 地点が対象エリアの外（道路データがないので、近くの交差点も正しく選べない）
      - 地点の近く（MAX_SNAP_DISTANCE_M 以内）に交差点がない（海の上など）
      - 2地点の最寄りの交差点が同じ（ルートの長さが 0 になる）
      - 2地点がつながっていない（一方通行の関係で行き止まりになるなど）
      - 知らない練習シーンを指定した

    練習シーン（scenes）を指定したときは、finder で候補を集め、経由地を通るルートにする。
    どのシーンにどう寄るか（全部には寄れないときに1つだけ寄る、など）は
    waypoints.plan_stops が決める。
    寄れなかったシーンは unavailable に入れて返す（ルート自体は作れるので、エラーにはしない）。
    """
    # 1. 入力のチェック
    _check_options(alpha, scenes)
    origin_node, destination_node = _nearest_nodes(network, origin, destination)
    graph = network.graph

    # 2. ルート探索（リスクを考慮したルートと、比較用の最短経路）
    try:
        route = find_route(graph, origin_node, destination_node, alpha)
        baseline = find_route(graph, origin_node, destination_node, alpha=0)
    except nx.NetworkXNoPath:
        # NetworkX は経路がないとき NetworkXNoPath を投げる。利用者向けの例外に置き換える。
        raise RouteRequestError("出発地から到着地へ車で行けるルートが見つかりません") from None

    # 3. 練習シーンがあれば、候補を集め（DB）、寄り方を決めて（計算）、ルートを差し替える
    stops: list[Candidate] = []
    unavailable: list[str] = []
    if scenes:
        if finder is None:
            raise ValueError("練習シーンを指定するときは finder が必要です")
        # dict.fromkeys で重複を除きつつ順番を保つ（Ruby の scenes.uniq）
        groups = {s: finder.find(s, origin, destination) for s in dict.fromkeys(scenes)}
        stop_plan = plan_stops(graph, origin_node, destination_node, groups, alpha)
        unavailable = stop_plan.unavailable
        if stop_plan.chosen is not None:
            route, stops = stop_plan.chosen.route, stop_plan.chosen.stops

    # 4. ルート上の要注意ポイントと、練習できる動作
    return RoutePlan(
        route=route,
        baseline=baseline,
        cautions=find_cautions(graph, route),
        skills=count_skills(graph, route),
        baseline_skills=count_skills(graph, baseline),
        stops=stops,
        unavailable=unavailable,
    )


def _check_options(alpha: float, scenes: Sequence[str]) -> None:
    """α と練習シーンの指定を確かめる。誤りがあれば RouteRequestError。"""
    unknown = [s for s in scenes if s not in SCENES]
    if unknown:
        raise RouteRequestError(f"練習シーンの指定が正しくありません: {', '.join(unknown)}")
    if not 0 <= alpha <= MAX_ALPHA:
        raise RouteRequestError(f"α は 0〜{MAX_ALPHA:g} の範囲で指定してください: {alpha}")


def _nearest_nodes(network: RoadNetwork, origin: LatLon, destination: LatLon) -> tuple[int, int]:
    """出発地・到着地の最寄りの交差点を返す。ルートを作れない地点なら RouteRequestError。"""
    nodes: list[int] = []
    # 辞書の .items() と同じように、(ラベル, 値) の組を順に調べる。
    for label, (lat, lon) in [("出発地", origin), ("到着地", destination)]:
        if not network.area.contains(lat, lon):
            raise RouteRequestError(f"{label}が対象エリア（福岡県）の外です: {lat}, {lon}")
        nearest = network.index.nearest(lat, lon)
        if nearest.distance_m > MAX_SNAP_DISTANCE_M:
            raise RouteRequestError(
                f"{label}の近くに車で通れる道路がありません"
                f"（最寄りの交差点まで約{nearest.distance_m / 1000:.1f}km）"
            )
        nodes.append(nearest.node)

    # リストの分解代入（Ruby の a, b = [1, 2]）。
    origin_node, destination_node = nodes
    if origin_node == destination_node:
        raise RouteRequestError("出発地と到着地が近すぎます（同じ交差点になります）")
    return origin_node, destination_node


def plan_to_geojson(graph: nx.MultiDiGraph, plan: RoutePlan) -> dict[str, GeoJSON]:
    """RoutePlan を、frontend が読む4つの GeoJSON にする。

    route / baseline / cautions の形はステップ1・2で出力していたファイルと同じ。
    waypoints（経由地）はステップ3c で追加した。練習シーンを指定しなければ空。
    ここでは計算をせず、plan_route で求めた結果を GeoJSON の形に写すだけにする。
    """
    return {
        "route": route_to_geojson(graph, plan.route, plan.skills),
        "baseline": route_to_geojson(graph, plan.baseline, plan.baseline_skills),
        "cautions": cautions_to_geojson(plan.cautions),
        "waypoints": waypoints_to_geojson(plan.stops, plan.unavailable),
    }
