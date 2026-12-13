"""roads（道路の属性の読み方と、道路の基本的な判定）のテスト。

[このファイルが担保すること]
1. タグ読み取り：OSM のタグは「文字列」「リスト」「欠損」のどれにもなりうる。そのゆれを吸収して、
   車線数を正しく読み取り、タグがなければ道路種別から推定すること
2. 角度計算：方位の差から「何度、右/左に曲がるか」を正しく求めること（0° をまたぐ場合も含む）
3. 大きな道路の判定：OSM の種別だけでなく車線数も見て判定すること
   （福岡では明治通り・城南線が tertiary に分類されているため）。合流の判定
4. 属性名の定数：書く側と読む側で同じ名前を使うこと

ここにある関数は、リスクスコア・要注意ポイント・練習できる動作が共通で使う。
ここが崩れると、スコア・要注意ポイント・練習できる動作の結果がまとめてずれる。
"""

import networkx as nx
import pytest

# Shapely の LineString は「折れ線」を表す図形オブジェクト（OSMnx の geometry と同じ型）。
from shapely.geometry import LineString

from saferoute.core.roads import (
    EdgeAttr,
    approach_bearing,
    describe_road,
    is_major,
    is_merge,
    parse_lanes,
    read_lanes,
    road_rank,
    turn_angle,
)
from saferoute.core.scoring import score_graph

# ===========================================================================
# 1. タグ読み取り（parse_lanes / read_lanes）
# ===========================================================================


# parametrize：下の表の1行ごとに test_parse_lanes が1回ずつ実行される（この関数だけで4件のテスト）。
# RSpec で書くと次のようなイメージ:
#   [["2", 2], [["3", "4"], 4], ...].each do |value, expected|
#     it { expect(parse_lanes(value)).to eq(expected) }
#   end
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2", 2),  # 基本形：GraphML から読むと数値も文字列で入っている
        (["3", "4"], 4),  # 複数の way をまとめた区間：最大値を採用（リスクを低く見積もらない）
        (None, None),  # タグなし（実データの66%）：None のまま返し、推定は read_lanes に任せる
        ("2;3", None),  # OSM で時々ある解釈できない書き方：例外にせず欠損扱いにする
    ],
)
def test_parse_lanes(value, expected):
    """lanes タグの値を、どんな形で来ても整数か None に正規化できること。

    担保すること: 想定外の値（'2;3' など）が来てもプログラムが止まらないこと。
    """
    assert parse_lanes(value) == expected


def test_read_lanes_uses_tag_when_present():
    """タグがあれば推定せずにタグの値を使い、対面通行なら 2 で割って片側の車線数にすること。

    OSM の lanes は対面通行だと「両方向の合計」なので、合計4車線 → 片側2車線。
    estimated=False（推定ではない）であることも確かめ、理由文に「（推定）」が付かないことを担保する。
    """
    lanes = read_lanes({"highway": "primary", "lanes": "4", "oneway": False})
    # タプルにまとめて比較すると、3つの値を1行で確かめられる
    # （Ruby の expect([a, b, c]).to eq([4, 2, false]) と同じ）。
    assert (lanes.total, lanes.per_direction, lanes.estimated) == (4, 2, False)


def test_read_lanes_oneway_tag_is_per_direction():
    """一方通行では lanes がそのまま片側の車線数になること（2 で割らない）。

    OSM の仕様で、一方通行の lanes は「その方向の車線数」を表すため。
    """
    lanes = read_lanes({"highway": "primary", "lanes": "3", "oneway": True})
    assert (lanes.total, lanes.per_direction) == (3, 3)


def test_read_lanes_estimates_from_highway():
    """タグがないとき、道路種別から推定し、推定であることを記録すること。

    primary は実データで合計4車線が大半 → 片側2車線と推定する。
    estimated=True によって、画面の理由文に「（推定）」が付く（根拠の透明性）。
    """
    lanes = read_lanes({"highway": "primary", "oneway": False})
    assert (lanes.total, lanes.per_direction, lanes.estimated) == (4, 2, True)


def test_read_lanes_estimate_for_divided_road():
    """上下線が分かれた幹線道路（一方通行2本で表現される）でも、正しく推定できること。

    【回帰テスト】最初の実装では推定表を「合計車線数」で持っていたため、
    一方通行の trunk が「片側4車線（推定）」と過大に判定されるバグがあった。
    推定表を「片側の車線数」に直したことで、片側2車線と判定されることを担保する。
    """
    lanes = read_lanes({"highway": "trunk", "oneway": True})
    assert (lanes.total, lanes.per_direction) == (2, 2)


def test_read_lanes_does_not_guess_residential():
    """生活道路は、タグがなければ推定しない（None を返す）こと。

    生活道路が1車線か2車線かは種別だけでは判断できないため。
    ここで推定してしまうと、NarrowRoadFactor（狭い道）が根拠なく発動してしまう。
    """
    # `is None` で「None そのものか」を確かめている（Ruby の be_nil）。
    assert read_lanes({"highway": "residential"}) is None


# ===========================================================================
# 2. 角度計算
# ===========================================================================


@pytest.mark.parametrize(
    ("bearing_in", "bearing_out", "expected"),
    [
        (0, 90, 90),  # 北向きで入り東向きに出る → 右へ90°（右折）
        (0, 270, -90),  # 北向きで入り西向きに出る → 左へ90°（左折）
        (350, 10, 20),  # 0° をまたぐ：単純な差は -340 だが、正しくは右へ20°
        (90, 90, 0),  # 同じ向き → 直進
        (0, 150, 150),  # 右へ150°（鋭角の右折）
    ],
)
def test_turn_angle(bearing_in, bearing_out, expected):
    """方位の差を -180〜+180 に正規化し、プラス=右折・マイナス=左折になること。

    担保すること: 角度が循環する量（359° の次が 0°）でも、曲がる向きと大きさを取り違えないこと。
    ここを間違えると、右折と左折が逆に判定される。
    """
    assert turn_angle(bearing_in, bearing_out) == pytest.approx(expected)


def test_approach_bearing_uses_last_segment_of_curved_road():
    """カーブした道では、交差点に入る直前の線分から進入方位を求めること。

    テスト用の道（ノード1 → ノード2）:

          ● 2 (130.001, 33.001)
          ▲
          │ ← 最後の線分は北向き
      1 ──┘
      (130.000, 33.000) → (130.001, 33.000) と東へ進み、最後に北へ曲がる

    始点と終点を直線で結ぶと「北東（約40°）」になるが、
    実際に交差点へ入る向きは「北（0°）」。0° 付近になることを確かめる。
    """
    g = nx.MultiDiGraph()
    g.add_node(1, x=130.000, y=33.000)
    g.add_node(2, x=130.001, y=33.001)
    g.add_edge(1, 2, geometry=LineString([(130.000, 33.000), (130.001, 33.000), (130.001, 33.001)]))
    # approx(0, abs=1) は「0 との差が 1 以内なら一致」（球面上の計算なので厳密に 0 にはならない）。
    assert approach_bearing(g, 1, 2, 0) == pytest.approx(0, abs=1)


@pytest.mark.parametrize(
    ("highway", "expected"),
    [
        ("trunk", 4),
        ("primary_link", 3),  # ランプは本線と同じランク
        ("residential", 0),  # 表にない種別は 0
        (["tertiary", "secondary"], 2),  # リストなら高い方
    ],
)
def test_road_rank(highway, expected):
    """道路種別の「格」の順位が正しく、リストやランプにも対応していること。

    合流の判定（格が上がる方向への進入）で使う。
    """
    assert road_rank(highway) == expected


# ===========================================================================
# 3. 大きな道路の判定
# ===========================================================================


@pytest.mark.parametrize(
    ("road", "expected"),
    [
        ({"highway": "secondary", "oneway": False}, True),  # 種別が secondary 以上 → 大きい
        ({"highway": "tertiary", "lanes": "4", "oneway": False}, True),  # 城南線・明治通りの形
        ({"highway": "tertiary", "lanes": "2", "oneway": False}, False),  # 普通の市道
        ({"highway": "residential", "oneway": False}, False),  # 生活道路
    ],
)
def test_is_major(road, expected):
    """「secondary 以上、または片側2車線以上」を大きな道路と判定すること。

    【回帰テスト】最初は種別（secondary 以上）だけで判定していたため、
    明治通り（tertiary・片側2〜4車線）での右折が1件も検出されなかった。
    2行目のケースが、その修正（車線数も見る）を担保している。
    """
    # `is True` / `is False` で、真偽値そのものであることまで確かめている。
    assert is_major(road) is expected


@pytest.mark.parametrize(
    ("road", "expected"),
    [
        # 名前があれば名前を使い、片側2車線以上なら車線数を添える
        (
            {"highway": "tertiary", "lanes": "6", "oneway": False, "name": "明治通り"},
            "明治通り（片側3車線）",
        ),
        # 名前がなければ日本語の種別名と OSM の種別。片側1車線なら車線数は書かない
        ({"highway": "secondary", "lanes": "2", "oneway": False}, "県道（secondary）"),
        # 名前がなく、片側2車線以上なら、種別と車線数を「・」でつなぐ
        ({"highway": "tertiary", "lanes": "4", "oneway": False}, "主な市道（tertiary・片側2車線）"),
    ],
)
def test_describe_road(road, expected):
    """画面に出す説明文の道路名が、名前・種別・車線数から組み立てられること。

    担保すること: 利用者が「どの道のことか」を読み取れる表記になっていること。
    """
    assert describe_road(road) == expected


# ===========================================================================
# 3. 合流の判定（is_merge）
# ===========================================================================


@pytest.mark.parametrize(
    ("in_road", "out_road", "expected"),
    [
        ({"highway": "residential"}, {"highway": "primary"}, True),  # 生活道路 → 幹線道路
        ({"highway": "secondary"}, {"highway": "primary"}, True),  # 大きな道路でも格が上がる
        ({"highway": "primary"}, {"highway": "primary", "lanes": "6"}, False),  # 車線が増えるだけ
        ({"highway": "residential"}, {"highway": "tertiary"}, False),  # 行き先が大きな道路でない
    ],
)
def test_is_merge(in_road, out_road, expected):
    """合流は「行き先が大きな道路で、格が上がる（または小さな道路から入る）」ときだけ。"""
    assert is_merge(in_road, out_road) is expected


# ===========================================================================
# 4. 属性名の定数
# ===========================================================================


def test_edge_attr_names_match_graph_keys(area_graph):
    """スコアを付けたグラフの区間に、EdgeAttr の名前で値が入っていること。

    定数の値（文字列）を書き換えると、frontend が読む GeoJSON のキーや、
    キャッシュ済みのデータとの対応が崩れる。その変更に気づけるようにする。
    """
    score_graph(area_graph)
    edge = next(iter(area_graph.edges(data=True)))[2]

    assert {EdgeAttr.RISK, EdgeAttr.REASONS, EdgeAttr.JUNCTION_PENALTY_M} <= edge.keys()
    assert EdgeAttr.RISK == "risk"
