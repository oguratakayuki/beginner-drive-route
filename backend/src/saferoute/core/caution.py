"""ルート上の要注意ポイント（曲がり角・交差点）を抽出する（設計書 §4.3）。

ルート上の連続する 3 ノード A→B→C について、B での進行方向の変化（曲がる角度）と
B に集まる道路の種別から、初心者が注意すべき地点を判定する。
日本は左側通行なので、対向車線を横切る「右折」を特に重視する。

角度の計算・「大きな道路」や合流の判定は、練習できる動作（practice.py）とも共通なので
roads.py にある。

このファイルの構成:
  1. 判定ルール（純粋関数。テストしやすいようグラフに依存させない）
  2. ルート全体への適用
"""

from dataclasses import dataclass, field

import networkx as nx

from saferoute.core.roads import (
    NodeAttr,
    Road,
    approach_bearing,
    departure_bearing,
    describe_road,
    is_major,
    is_merge,
    road_size,
    turn_angle,
)
from saferoute.core.routing import Route

# --- しきい値（仮説値） ---
TURN_MIN_DEG = 45  # これ未満の方向変化は「道なり」とみなし、曲がったと扱わない
SHARP_TURN_DEG = 120  # これ以上は鋭角の曲がり角
COMPLEX_JUNCTION_STREETS = 5  # 接続道路数がこれ以上なら五差路以上の複雑な交差点
# 事故のスコア（accident_risk.py で平滑化した 0〜1）がこれ以上なら「事故の多い交差点」。
# 県全域のデータでは、7年で3件以上の交差点がこれに当たる（約9,000か所。全体の4%）。
ACCIDENT_HOTSPOT_SCORE = 0.5

# ---------------------------------------------------------------------------
# 1. 判定ルール
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class JunctionContext:
    """1つの地点で判定に必要な情報をまとめたもの。

    judge() に必要な情報をこの1つにまとめて渡すことで、judge() はグラフを知らなくて済む。
    テストではグラフを作らず、この値を直接組み立てて判定ルールだけを確かめられる。
    """

    angle: float  # 曲がる角度（+ が右折）
    in_road: Road  # 進入する道路
    out_road: Road  # 退出する道路
    major_road: Road  # その交差点に接続する道路のうち最も大きいもの
    street_count: int  # 交差点に接続する道路の数
    # 事故データ（読み込んでいなければ 0）。既定値があるので、テストでは省略できる
    accident_count: int = 0
    accident_score: float = 0.0


def judge(ctx: JunctionContext) -> list[tuple[str, str]]:
    """地点の情報から、当てはまる要注意種別と説明文のリストを返す。

    戻り値の例: [("right_turn_major", "右折：明治通り（片側2車線）の交差点")]
    """
    found: list[tuple[str, str]] = []
    is_junction = ctx.street_count >= 3  # 2 以下は分岐の無いカーブ

    # abs は絶対値（Ruby の x.abs）。{値:.0f} は「小数点以下0桁で表示」という書式指定
    # （Ruby の format("%.0f", 値) に相当）。
    if abs(ctx.angle) >= SHARP_TURN_DEG:
        found.append(("sharp_turn", f"鋭角の曲がり角（{abs(ctx.angle):.0f}°）"))

    if is_junction and ctx.angle >= TURN_MIN_DEG and is_major(ctx.major_road):
        found.append(("right_turn_major", f"右折：{describe_road(ctx.major_road)}の交差点"))

    if is_merge(ctx.in_road, ctx.out_road):
        found.append(("merge_to_major", f"合流：{describe_road(ctx.out_road)}に入ります"))

    if ctx.street_count >= COMPLEX_JUNCTION_STREETS:
        found.append(("complex_junction", f"{ctx.street_count}方向に分かれる交差点"))

    # 曲がらずに直進する交差点でも、事故が多ければ知らせる
    if ctx.accident_score >= ACCIDENT_HOTSPOT_SCORE:
        found.append(("accident_hotspot", f"事故の多い交差点（{ctx.accident_count}件）"))

    return found


# ---------------------------------------------------------------------------
# 2. ルート全体への適用
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Caution:
    """要注意ポイント1地点。同じ地点に複数の種別が当てはまることがある。"""

    node: int
    lat: float
    lon: float
    turn_angle_deg: float
    # リストのような「変更できるもの」をデフォルト値にするときは、`= []` ではなく
    # field(default_factory=list) と書く。インスタンスを作るたびに新しい空リストを作ってくれる
    # （`= []` だと全インスタンスで同じリストを共有してしまうため、dataclass では禁止されている）。
    kinds: list[str] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)
    accident_count: int = 0  # この交差点で記録された事故の件数


def _major_road_at(graph: nx.MultiDiGraph, node: int) -> Road:
    """その交差点に接続する全道路（入る方向・出る方向とも）のうち、最も大きいもの。"""
    # in_edges(node, data=True) は (始点, 終点, 属性辞書) の3つ組を返す。
    # `*_, edge` は「最後の要素だけ edge に入れ、残りは捨てる」という分解代入
    # （Ruby の `*_, edge = [u, v, edge]` と同じ）。
    roads = [edge for *_, edge in graph.in_edges(node, data=True)]
    # += でリストを連結する（Ruby の roads.concat(...) / roads += ...）。
    roads += [edge for *_, edge in graph.out_edges(node, data=True)]
    return max(roads, key=road_size)


def find_cautions(graph: nx.MultiDiGraph, route: Route) -> list[Caution]:
    """ルート上の中間ノードを順に調べ、要注意ポイントを返す（出発地・目的地は除く）。"""
    cautions: list[Caution] = []
    # 隣り合う2区間（進入区間, 退出区間）を順に取り出す。Ruby の route.edges.each_cons(2)。
    # 2つの区間がつながっている交差点 = 進入区間の終点 = 退出区間の始点。
    for edge_in, edge_out in zip(route.edges[:-1], route.edges[1:], strict=True):
        node = edge_in[1]  # = edge_out[0]
        # *edge_in はタプル (u, v, key) を3つの引数に展開して渡す（Ruby の splat *edge_in と同じ）。
        bearing_in = approach_bearing(graph, *edge_in)
        bearing_out = departure_bearing(graph, *edge_out)
        ctx = JunctionContext(
            angle=turn_angle(bearing_in, bearing_out),
            # graph.edges[(u, v, key)] で、その区間の属性辞書を取り出せる。
            in_road=graph.edges[edge_in],
            out_road=graph.edges[edge_out],
            major_road=_major_road_at(graph, node),
            street_count=graph.nodes[node].get("street_count", 0),
            accident_count=graph.nodes[node].get(NodeAttr.ACCIDENT_COUNT, 0),
            accident_score=graph.nodes[node].get(NodeAttr.ACCIDENT_SCORE, 0.0),
        )
        found = judge(ctx)
        if not found:  # 当てはまる種別がなければ（空リストは偽）、この地点は飛ばす
            continue
        cautions.append(
            Caution(
                node=node,
                lat=graph.nodes[node]["y"],
                lon=graph.nodes[node]["x"],
                # round(x) は整数に丸める。【注意】Python の round は「偶数丸め」で、
                # round(90.5) は 90、round(91.5) は 92 になる（Ruby の round は 91 / 92）。
                # 角度の表示用なので、この差は問題にならない。
                turn_angle_deg=round(ctx.angle),
                # found は [(種別, 説明文), ...]。タプルを分解して片方だけ集めている。
                # Ruby の found.map { |kind, _| kind } / found.map { |_, message| message }。
                kinds=[kind for kind, _ in found],
                messages=[message for _, message in found],
                accident_count=ctx.accident_count,
            )
        )
    return cautions
