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

from saferoute.routing import Route
from saferoute.scoring.factors import ROAD_CLASS_LABEL, as_list, base_highway, read_lanes

# --- しきい値（仮説値） ---
TURN_MIN_DEG = 45  # これ未満の方向変化は「道なり」とみなし、曲がったと扱わない
SHARP_TURN_DEG = 120  # これ以上は鋭角の曲がり角
COMPLEX_JUNCTION_STREETS = 5  # 接続道路数がこれ以上なら五差路以上の複雑な交差点

# ---------------------------------------------------------------------------
# 1. 角度の計算
# ---------------------------------------------------------------------------


def turn_angle(bearing_in: float, bearing_out: float) -> float:
    """進入方位と退出方位から、曲がる角度を -180〜+180 度で返す。

    方位（bearing）は北=0°から時計回りの角度なので、
    差がプラスなら右折、マイナスなら左折になる。
    例: 北向き(0°)で進入し東向き(90°)に出る → +90（右折）
    """
    return (bearing_out - bearing_in + 540) % 360 - 180


def _edge_coords(graph: nx.MultiDiGraph, u: int, v: int, key: int) -> list[tuple[float, float]]:
    """道路区間の形状を (経度, 緯度) の列で返す。

    OSMnx の geometry は u 側から v 側の向きで格納されている（実データで全件確認済み）。
    直線の区間には geometry が無いので、両端ノードの座標を使う。
    """
    edge = graph.edges[u, v, key]
    if "geometry" in edge:
        return list(edge["geometry"].coords)
    return [(graph.nodes[u]["x"], graph.nodes[u]["y"]), (graph.nodes[v]["x"], graph.nodes[v]["y"])]


def _bearing(p: tuple[float, float], q: tuple[float, float]) -> float:
    """点 p から点 q への方位（度）。点は (経度, 緯度)。"""
    return float(ox.bearing.calculate_bearing(p[1], p[0], q[1], q[0]))


def approach_bearing(graph: nx.MultiDiGraph, u: int, v: int, key: int) -> float:
    """区間 u→v を通って v に入るときの進行方位（v の直前の線分から計算）。

    区間全体の始点→終点で計算すると、カーブした道で実際の向きとずれるため。
    """
    coords = _edge_coords(graph, u, v, key)
    return _bearing(coords[-2], coords[-1])


def departure_bearing(graph: nx.MultiDiGraph, u: int, v: int, key: int) -> float:
    """区間 u→v で u を出るときの進行方位（u の直後の線分から計算）。"""
    coords = _edge_coords(graph, u, v, key)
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

# 道路区間の属性辞書（OSMnx のエッジ属性）。
Road = dict[str, Any]


def road_rank(highway: Any) -> int:
    """道路種別のランク。リストなら最も高いもの。"""
    return max((ROAD_RANK.get(base_highway(hw), 0) for hw in as_list(highway)), default=0)


def lanes_per_direction(road: Road) -> int:
    """片側の車線数（不明なら 0）。"""
    lanes = read_lanes(road)
    return lanes.per_direction if lanes else 0


def is_major(road: Road) -> bool:
    """大きな道路かどうか（secondary 以上、または片側2車線以上）。"""
    return (
        road_rank(road.get("highway")) >= MAJOR_RANK
        or lanes_per_direction(road) >= MAJOR_LANES_PER_DIRECTION
    )


def road_size(road: Road) -> tuple[bool, int, int]:
    """道路の大きさを比べるためのキー（大きな道路か → 種別ランク → 片側車線数 の順）。"""
    return (is_major(road), road_rank(road.get("highway")), lanes_per_direction(road))


def describe_road(road: Road) -> str:
    """説明文用の道路名。

    例: '明治通り（片側3車線）'、名前が無ければ '主な市道（tertiary・片側2車線）'
    """
    details: list[str] = []
    name = as_list(road.get("name"))
    if name:
        text = str(name[0])
    else:
        top = max(as_list(road.get("highway")), key=road_rank, default="unknown")
        text = ROAD_CLASS_LABEL.get(base_highway(top), "その他の道路")
        details.append(top)

    lanes = lanes_per_direction(road)
    if lanes >= MAJOR_LANES_PER_DIRECTION:
        details.append(f"片側{lanes}車線")
    return f"{text}（{'・'.join(details)}）" if details else text


# ---------------------------------------------------------------------------
# 3. 判定ルール
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class JunctionContext:
    """1つの地点で判定に必要な情報をまとめたもの。"""

    angle: float  # 曲がる角度（+ が右折）
    in_road: Road  # 進入する道路
    out_road: Road  # 退出する道路
    major_road: Road  # その交差点に接続する道路のうち最も大きいもの
    street_count: int  # 交差点に接続する道路の数


def judge(ctx: JunctionContext) -> list[tuple[str, str]]:
    """地点の情報から、当てはまる要注意種別と説明文のリストを返す。"""
    found: list[tuple[str, str]] = []
    is_junction = ctx.street_count >= 3  # 2 以下は分岐の無いカーブ

    if abs(ctx.angle) >= SHARP_TURN_DEG:
        found.append(("sharp_turn", f"鋭角の曲がり角（{abs(ctx.angle):.0f}°）"))

    if is_junction and ctx.angle >= TURN_MIN_DEG and is_major(ctx.major_road):
        found.append(("right_turn_major", f"右折：{describe_road(ctx.major_road)}の交差点"))

    # 大きな道路への進入。大きな道路どうしでも、種別の格が上がるなら合流とみなす。
    # （同じ道路で車線数だけ変わる場合は合流ではないので、車線数の増加は見ない）
    in_rank = road_rank(ctx.in_road.get("highway"))
    out_rank = road_rank(ctx.out_road.get("highway"))
    if is_major(ctx.out_road) and (not is_major(ctx.in_road) or out_rank > in_rank):
        found.append(("merge_to_major", f"合流：{describe_road(ctx.out_road)}に入ります"))

    if ctx.street_count >= COMPLEX_JUNCTION_STREETS:
        found.append(("complex_junction", f"{ctx.street_count}方向に分かれる交差点"))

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
    kinds: list[str] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)


def _major_road_at(graph: nx.MultiDiGraph, node: int) -> Road:
    """その交差点に接続する全道路（入る方向・出る方向とも）のうち、最も大きいもの。"""
    roads = [edge for *_, edge in graph.in_edges(node, data=True)]
    roads += [edge for *_, edge in graph.out_edges(node, data=True)]
    return max(roads, key=road_size)


def find_cautions(graph: nx.MultiDiGraph, route: Route) -> list[Caution]:
    """ルート上の中間ノードを順に調べ、要注意ポイントを返す（出発地・目的地は除く）。"""
    cautions: list[Caution] = []
    for edge_in, edge_out in zip(route.edges[:-1], route.edges[1:], strict=True):
        node = edge_in[1]  # = edge_out[0]
        bearing_in = approach_bearing(graph, *edge_in)
        bearing_out = departure_bearing(graph, *edge_out)
        ctx = JunctionContext(
            angle=turn_angle(bearing_in, bearing_out),
            in_road=graph.edges[edge_in],
            out_road=graph.edges[edge_out],
            major_road=_major_road_at(graph, node),
            street_count=graph.nodes[node].get("street_count", 0),
        )
        found = judge(ctx)
        if not found:
            continue
        cautions.append(
            Caution(
                node=node,
                lat=graph.nodes[node]["y"],
                lon=graph.nodes[node]["x"],
                turn_angle_deg=round(ctx.angle),
                kinds=[kind for kind, _ in found],
                messages=[message for _, message in found],
            )
        )
    return cautions
