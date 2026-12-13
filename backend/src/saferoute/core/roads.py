"""道路（OSMnx のグラフのノード・エッジ）の属性の読み方と、道路の基本的な判定。

リスクスコア（scoring/）・要注意ポイント（caution.py）・練習できる動作（practice.py）・
GeoJSON（export.py）などが共通で使う「道路の基礎知識」をここにまとめる。
このファイルは saferoute の他のモジュールにほとんど依存しない（geo.py だけ）ので、
どこからでも使える。

このファイルの構成:
  1. グラフの属性名（このプロジェクトが書き込むもの）
  2. OSM タグの読み取り（文字列・リスト・欠損のゆれを吸収する）
  3. 角度の計算（純粋関数）
  4. 「大きな道路」の判定と、合流の判定
  5. 向きを区別しない道路区間の列挙（事故の割り当て・平滑化で使う）
"""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import networkx as nx
import osmnx as ox

from saferoute.core.geo import edge_coords

# ---------------------------------------------------------------------------
# 1. グラフの属性名
# ---------------------------------------------------------------------------
# リスクスコア・事故件数は、あるモジュールが書き込み、別のモジュールが読む。
# 属性名を文字列で直接書くと、1文字間違えても edge.get("risk_scor", 0) のように
# 「値がない」として黙って 0 になり、気づけない。そこで名前を定数にして共有する。
# 定数名を間違えれば、ruff（F821）やテストの実行時にすぐ分かる。
#
# OSM 由来の属性（length, highway, lanes, name, street_count など）は OSMnx の仕様なので、
# ここには含めず文字列のまま読む。
#
# クラスは「定数をまとめる名前空間」として使っている
# （Ruby の module EdgeAttr; RISK = "risk"; end）。


class EdgeAttr:
    """道路区間（エッジ）に、このプロジェクトが書き込む属性の名前。"""

    RISK = "risk"  # リスクスコア 0〜1（scoring/score.py が書く）
    REASONS = "reasons"  # リスクの理由文のリスト（同上）
    JUNCTION_PENALTY_M = "junction_penalty_m"  # 行き先の交差点の事故による負担 m（同上）
    ACCIDENT_COUNT = "accident_count"  # 区間の事故件数（accident_risk.py が書く）
    ACCIDENT_SCORE = "accident_score"  # 平滑化した事故のスコア 0〜1（同上）


class NodeAttr:
    """交差点（ノード）に、このプロジェクトが書き込む属性の名前。"""

    ACCIDENT_COUNT = "accident_count"  # 交差点の事故件数（accident_risk.py が書く）
    ACCIDENT_SCORE = "accident_score"  # 平滑化した事故のスコア 0〜1（同上）


class GraphAttr:
    """グラフ全体（graph.graph）に、このプロジェクトが書き込む属性の名前。"""

    ACCIDENT_PERIOD = "accident_period"  # 事故データの期間（例: "2019〜2025年"）


# ---------------------------------------------------------------------------
# 2. OSM タグの読み取り
# ---------------------------------------------------------------------------
# OSMnx のエッジ属性は、OSM の複数の way を1区間にまとめた場合に
# ['tertiary', 'residential'] のようなリストになる。また GraphML から
# 読み込むと数値も文字列（'2'）のまま入っている。
# 使う側（Factor・要注意ポイントなど）がこれを毎回気にしなくて済むよう、
# 読み取り関数をここにまとめる。


def as_list(value: Any) -> list[Any]:
    """タグ値を常にリストとして扱えるようにする（欠損なら空リスト）。

    例: None → [], 'tertiary' → ['tertiary'], ['a', 'b'] → ['a', 'b']
    Ruby の Array(value) とほぼ同じ役割（ただし Array(nil) と同じく None は [] になる）。
    """
    # None は Ruby の nil。None との比較は `== None` ではなく `is None` と書くのが慣習。
    if value is None:
        return []
    # isinstance(x, list) は Ruby の x.is_a?(Array)。
    if isinstance(value, list):
        return value
    return [value]


# `int | None` は「int か None のどちらか」という型（Ruby/RBS の Integer?）。
def parse_lanes(value: Any) -> int | None:
    """lanes タグを整数にする。複数値なら最大値（＝安全側に倒す）を採用する。

    例: '4' → 4, ['3', '4'] → 4, '2;3' → None（解釈できない）, None → None
    """
    numbers = []
    for item in as_list(value):
        # try / except は Ruby の begin / rescue。
        # int('2.0') はエラーになるので、一度 float にしてから int にしている。
        try:
            numbers.append(int(float(item)))
        except (TypeError, ValueError):
            continue  # '2;3' のような解釈できない値は無視する（Ruby の next）
    # `A if 条件 else B` は Python の三項演算子（Ruby の `条件 ? A : B`）。
    # 【Ruby との違いに注意】Python では空リスト [] は「偽」として扱われる（Ruby では [] も真）。
    # なので `if numbers` は「numbers が空でなければ」という意味になる（Ruby の numbers.any?）。
    return max(numbers) if numbers else None


# dict[str, Any] は「キーが文字列、値は何でもよい辞書」。辞書（dict）は Ruby の Hash。
def is_oneway(edge: dict[str, Any]) -> bool:
    """一方通行かどうか。GraphML 読み込み後は bool だが、念のため文字列も受け付ける。"""
    # edge.get("oneway", False) は「キーがあればその値、なければ False」。
    # Ruby の edge.fetch("oneway", false) に相当（edge["oneway"] だとキーがないとき例外になる）。
    value = edge.get("oneway", False)
    if isinstance(value, str):
        # `x in (a, b, c)` は Ruby の [a, b, c].include?(x)。
        return value.lower() in ("true", "yes", "1")
    # bool(x) は真偽値への変換（Ruby の !!x に近いが、上の「空は偽」のルールに従う）。
    return bool(value)


def base_highway(highway: str) -> str:
    """'trunk_link' のような接続路（ランプ）を本線と同じ種別として扱う。

    removesuffix は末尾が一致したときだけ取り除く（Ruby の delete_suffix）。
    例: 'trunk_link' → 'trunk', 'tertiary' → 'tertiary'
    """
    return highway.removesuffix("_link")


# 車線数が欠損しているときに使う、道路種別ごとの「典型的な片側車線数」。
# 福岡市中央区の実データ（対面通行で lanes が入っている区間）の傾向から決めた仮説値:
#   trunk/primary は合計4車線、secondary/tertiary は合計2車線が大半だった。
# 「合計」ではなく「片側」で持つのは、上下線が分かれた幹線道路（一方通行2本で表現される）
# にも同じ表を使えるようにするため。
# 生活道路は 1 車線か 2 車線かを種別だけでは判断できないため推定しない。
TYPICAL_LANES_PER_DIRECTION: dict[str, int] = {
    "trunk": 2,
    "primary": 2,
    "secondary": 1,
    "tertiary": 1,
}


@dataclass(frozen=True)
class LaneInfo:
    """車線数の情報。

    total:         道路全体の車線数（対面通行なら両方向の合計）
    per_direction: 進行方向側の車線数
    estimated:     タグではなく道路種別から推定した値かどうか
    """

    total: int
    per_direction: int
    estimated: bool


def read_lanes(edge: dict[str, Any]) -> LaneInfo | None:
    """エッジの車線数を返す。タグが無ければ道路種別から推定し、推定不能なら None。

    OSM の lanes は「対面通行なら両方向の合計、一方通行ならその方向の数」を表す。
    """
    oneway = is_oneway(edge)

    lanes = parse_lanes(edge.get("lanes"))
    if lanes is not None:
        # `//` は「切り捨ての割り算」（Ruby の整数同士の / と同じ）。
        # Python の `/` は整数同士でも小数を返す（4 / 2 = 2.0）ので、整数が欲しいときは // を使う。
        per_direction = lanes if oneway else lanes // 2
        return LaneInfo(total=lanes, per_direction=per_direction, estimated=False)

    # ↓ これは「リスト内包表記」。[式 for 変数 in 元のリスト if 条件] の形で、
    #   Ruby で書くと次と同じ:
    #     as_list(edge["highway"])
    #       .select { |hw| TYPICAL_LANES_PER_DIRECTION.key?(base_highway(hw)) }
    #       .map    { |hw| TYPICAL_LANES_PER_DIRECTION[base_highway(hw)] }
    #   `キー in 辞書` は Ruby の hash.key?(キー)。
    estimates = [
        TYPICAL_LANES_PER_DIRECTION[base_highway(hw)]
        for hw in as_list(edge.get("highway"))
        if base_highway(hw) in TYPICAL_LANES_PER_DIRECTION
    ]
    # `not estimates` は「estimates が空なら」（空リストは偽。Ruby の estimates.empty?）。
    if not estimates:
        return None
    per_direction = max(estimates)
    total = per_direction if oneway else per_direction * 2
    return LaneInfo(total=total, per_direction=per_direction, estimated=True)


# 理由文に出す日本語名（日本の OSM での一般的な対応）。
ROAD_CLASS_LABEL: dict[str, str] = {
    "trunk": "国道などの幹線道路",
    "primary": "主要地方道",
    "secondary": "県道",
    "tertiary": "主な市道",
    "residential": "生活道路",
    "unclassified": "その他の市道",
    "living_street": "生活道路",
}


# ---------------------------------------------------------------------------
# 3. 角度の計算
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
# 4. 「大きな道路」の判定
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


def is_merge(in_road: Road, out_road: Road) -> bool:
    """大きな道路への合流か。大きな道路どうしでも、種別の格が上がるなら合流とみなす。

    同じ道路で車線数だけ変わる場合は合流ではないので、車線数の増加は見ない。
    「このルートで練習できること」（practice.py）でも同じ条件で数える。
    """
    in_rank = road_rank(in_road.get("highway"))
    out_rank = road_rank(out_road.get("highway"))
    return is_major(out_road) and (not is_major(in_road) or out_rank > in_rank)


# ---------------------------------------------------------------------------
# 5. 向きを区別しない道路区間
# ---------------------------------------------------------------------------


def undirected_edges(graph: nx.MultiDiGraph) -> Iterator[tuple[int, int, int, dict[str, Any]]]:
    """向きを区別しない道路区間を1本ずつ返す。

    対面通行の道路は u→v と v→u の2本の有向エッジなので、u < v の向きだけを残す。
    逆向きのない一方通行は、そのままの向きで残す。
    DB への写し（road_store.py）と事故の平滑化（accident_risk.py）で、
    同じまとめ方にするために共有する。
    yield で1本ずつ返す（Ruby の Enumerator と同じく、呼ぶ側が for で順に受け取る）。
    """
    for u, v, key, data in graph.edges(keys=True, data=True):
        # 「u > v で、逆向き（同じ key）がある」ものは、もう一方（u < v）で数えるので飛ばす
        if u > v and graph.has_edge(v, u, key):
            continue
        yield u, v, key, data
