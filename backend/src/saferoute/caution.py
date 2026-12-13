"""ルート上の要注意ポイント（曲がり角・交差点）を抽出する（設計書 §4.3）。

ルート上の連続する 3 ノード A→B→C について、B での進行方向の変化（曲がる角度）と
B に集まる道路の種別から、初心者が注意すべき地点を判定する。
日本は左側通行なので、対向車線を横切る「右折」を特に重視する。

このファイルの構成:
  1. 角度の計算（純粋関数）
  2. 「大きな道路」の判定
  3. 判定ルール（純粋関数。テストしやすいようグラフに依存させない）
  4. ルート全体への適用
"""

from dataclasses import dataclass, field
from typing import Any

import networkx as nx
import osmnx as ox

from saferoute.geo import edge_coords
from saferoute.routing import Route
from saferoute.scoring.factors import ROAD_CLASS_LABEL, as_list, base_highway, read_lanes

# --- しきい値（仮説値） ---
TURN_MIN_DEG = 45  # これ未満の方向変化は「道なり」とみなし、曲がったと扱わない
SHARP_TURN_DEG = 120  # これ以上は鋭角の曲がり角
COMPLEX_JUNCTION_STREETS = 5  # 接続道路数がこれ以上なら五差路以上の複雑な交差点
# 事故のスコア（accident_risk.py で平滑化した 0〜1）がこれ以上なら「事故の多い交差点」。
# 県全域のデータでは、7年で3件以上の交差点がこれに当たる（約9,000か所。全体の4%）。
ACCIDENT_HOTSPOT_SCORE = 0.5

# ---------------------------------------------------------------------------
# 1. 角度の計算
# ---------------------------------------------------------------------------


def turn_angle(bearing_in: float, bearing_out: float) -> float:
    """進入方位と退出方位から、曲がる角度を -180〜+180 度で返す。

    方位（bearing）は北=0°から時計回りの角度なので、
    差がプラスなら右折、マイナスなら左折になる。
    例: 北向き(0°)で進入し東向き(90°)に出る → +90（右折）
        350° で進入し 10° に出る → +20（単純な差の -340 ではない）
    """
    # % は剰余。Python の % は Ruby と同じく「割る数の符号」に合わせた結果を返すので、
    # 負の数でも 0〜359 の範囲に収まる（-340 % 360 = 20）。
    # +540（=360+180）してから % 360 し、最後に 180 を引くことで -180〜+180 にそろえている。
    return (bearing_out - bearing_in + 540) % 360 - 180


def _bearing(p: tuple[float, float], q: tuple[float, float]) -> float:
    """点 p から点 q への方位（度）。点は (経度, 緯度)。"""
    # p[0] は経度、p[1] は緯度。OSMnx の関数は (緯度, 経度) の順で受け取るので入れ替えて渡す。
    # 戻り値は NumPy の数値型なので、float(...) で Python の float にそろえている。
    return float(ox.bearing.calculate_bearing(p[1], p[0], q[1], q[0]))


def approach_bearing(graph: nx.MultiDiGraph, u: int, v: int, key: int) -> float:
    """区間 u→v を通って v に入るときの進行方位（v の直前の線分から計算）。

    区間全体の始点→終点で計算すると、カーブした道で実際の向きとずれるため。
    """
    coords = edge_coords(graph, u, v, key)
    # 負の添字は「後ろから数える」（Ruby と同じ）。coords[-2] は最後から2番目、coords[-1] は最後。
    return _bearing(coords[-2], coords[-1])


def departure_bearing(graph: nx.MultiDiGraph, u: int, v: int, key: int) -> float:
    """区間 u→v で u を出るときの進行方位（u の直後の線分から計算）。"""
    coords = edge_coords(graph, u, v, key)
    return _bearing(coords[0], coords[1])


# ---------------------------------------------------------------------------
# 2. 「大きな道路」の判定
# ---------------------------------------------------------------------------
# 福岡市中央区の OSM では、明治通り（片側2〜4車線）や城南線（片側2車線）が
# tertiary に分類されている。道路種別だけでは「大きな道路」を判定できないため、
# 種別が secondary 以上、または片側2車線以上の道路を「大きな道路」とみなす。

# 道路種別の「格」の順位。生活道路などは 0。
ROAD_RANK: dict[str, int] = {
    "trunk": 4,
    "primary": 3,
    "secondary": 2,
    "tertiary": 1,
}
MAJOR_RANK = ROAD_RANK["secondary"]
MAJOR_LANES_PER_DIRECTION = 2

# 道路区間の属性辞書（OSMnx のエッジ属性）。型エイリアスで「道路」という意味の名前を付けている。
Road = dict[str, Any]


def road_rank(highway: Any) -> int:
    """道路種別のランク。リストなら最も高いもの。"""
    # max(ジェネレータ式, default=0) は「要素の最大値。要素が1つもなければ 0」。
    # Ruby で書くと as_list(highway).map { |hw| ROAD_RANK.fetch(base_highway(hw), 0) }.max || 0
    # （Python の max は空だとエラーになるので、default を指定している）。
    return max((ROAD_RANK.get(base_highway(hw), 0) for hw in as_list(highway)), default=0)


def lanes_per_direction(road: Road) -> int:
    """片側の車線数（不明なら 0）。"""
    lanes = read_lanes(road)
    # `if lanes` は「lanes が None でなければ」。dataclass のインスタンスは常に真になる。
    return lanes.per_direction if lanes else 0


def is_major(road: Road) -> bool:
    """大きな道路かどうか（secondary 以上、または片側2車線以上）。"""
    # 式を丸括弧で囲むと、途中で改行できる（Ruby は演算子で終われば次の行に続けられる）。
    return (
        road_rank(road.get("highway")) >= MAJOR_RANK
        or lanes_per_direction(road) >= MAJOR_LANES_PER_DIRECTION
    )


def road_size(road: Road) -> tuple[bool, int, int]:
    """道路の大きさを比べるためのキー（大きな道路か → 種別ランク → 片側車線数 の順）。

    タプル同士は先頭の要素から順に比較される（Ruby の配列の <=> と同じ）。
    そのため max(roads, key=road_size) で「まず大きな道路か、同じなら種別、さらに同じなら車線数」
    の優先順位で最大のものを選べる。bool は False < True として比較される。
    """
    return (is_major(road), road_rank(road.get("highway")), lanes_per_direction(road))


def describe_road(road: Road) -> str:
    """説明文用の道路名。

    例: '明治通り（片側3車線）'、名前が無ければ '主な市道（tertiary・片側2車線）'
    """
    details: list[str] = []
    name = as_list(road.get("name"))
    if name:  # 空リストでなければ（名前があれば）
        text = str(name[0])
    else:
        # max(リスト, key=関数, default=値)：Ruby の max_by に、空のときの値を加えたもの。
        top = max(as_list(road.get("highway")), key=road_rank, default="unknown")
        text = ROAD_CLASS_LABEL.get(base_highway(top), "その他の道路")
        details.append(top)

    lanes = lanes_per_direction(road)
    if lanes >= MAJOR_LANES_PER_DIRECTION:
        details.append(f"片側{lanes}車線")
    # '・'.join(details) は「details の要素を '・' でつなぐ」。
    # 【Ruby との違い】Ruby は details.join('・') と配列側のメソッドだが、
    # Python は区切り文字側のメソッド。
    return f"{text}（{'・'.join(details)}）" if details else text


# ---------------------------------------------------------------------------
# 3. 判定ルール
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


def is_merge(in_road: Road, out_road: Road) -> bool:
    """大きな道路への合流か。大きな道路どうしでも、種別の格が上がるなら合流とみなす。

    同じ道路で車線数だけ変わる場合は合流ではないので、車線数の増加は見ない。
    「このルートで練習できること」（practice.py）でも同じ条件で数える。
    """
    in_rank = road_rank(in_road.get("highway"))
    out_rank = road_rank(out_road.get("highway"))
    return is_major(out_road) and (not is_major(in_road) or out_rank > in_rank)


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
# 4. ルート全体への適用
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
            accident_count=graph.nodes[node].get("accident_count", 0),
            accident_score=graph.nodes[node].get("accident_score", 0.0),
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
