"""caution（要注意ポイント）のテスト。

[このファイルが担保すること]
1. 角度計算：方位の差から「何度、右/左に曲がるか」を正しく求めること（0° をまたぐ場合も含む）
2. 大きな道路の判定：OSM の種別だけでなく車線数も見て判定すること
   （福岡では明治通り・城南線が tertiary に分類されているため）
3. 判定ルール：4種類（右折・合流・鋭角カーブ・複雑な交差点）が、当てはまるときだけ出ること
4. 全体の流れ：グラフ上のルートから、正しい地点・角度・種別が取り出されること

[テストの組み立て方]
1〜3 はグラフを使わない純粋関数なので、値を直接渡して確かめる。
4 だけは小さな十字路のグラフを手で作って確かめる。
"""

import networkx as nx
import pytest

# Shapely の LineString は「折れ線」を表す図形オブジェクト（OSMnx の geometry と同じ型）。
from shapely.geometry import LineString

from saferoute.caution import (
    JunctionContext,
    approach_bearing,
    describe_road,
    find_cautions,
    is_major,
    judge,
    road_rank,
    turn_angle,
)
from saferoute.routing import find_route

# ===========================================================================
# 1. 角度計算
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
# 2. 大きな道路の判定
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
# 3. 判定ルール（judge）
# ===========================================================================

# 判定ルールのテストで使う道路の見本（OSMnx の属性辞書の形）。
RESIDENTIAL = {"highway": "residential", "oneway": False}
PRIMARY = {"highway": "primary", "oneway": False}  # lanes なし → 片側2車線と推定される
WIDE_TERTIARY = {"highway": "tertiary", "lanes": "4", "oneway": False}  # 城南線の形


def ctx(**overrides) -> JunctionContext:
    """判定の入力を作るヘルパー。「生活道路どうしの十字路を直進」を基本形とし、一部だけ変えて使う。

    [Python メモ]
    - `**overrides` は「名前付きで渡された引数を、まとめて辞書で受け取る」（Ruby の **opts）。
      ctx(angle=90) と呼ぶと overrides は {"angle": 90} になる。
    - dict(angle=0, ...) はキーワード引数から辞書を作る書き方（{"angle": 0, ...} と同じ）。
    - base | overrides は辞書のマージ。右側が優先される（Ruby の base.merge(overrides)）。
    - JunctionContext(**辞書) は、辞書を名前付き引数に展開して渡す（Ruby の **hash）。

    基本形から1項目だけ変えたテストを並べることで、「その項目が結果を変えた」ことがはっきりする。
    """
    base = dict(
        angle=0,
        in_road=RESIDENTIAL,
        out_road=RESIDENTIAL,
        major_road=RESIDENTIAL,
        street_count=4,
    )
    return JunctionContext(**(base | overrides))


def kinds(context: JunctionContext) -> list[str]:
    """判定結果から種別だけを取り出す（説明文は test_describe_road で確かめているので見ない）。"""
    return [kind for kind, _ in judge(context)]


def test_straight_on_residential_is_not_caution():
    """基本形（生活道路の十字路を直進）では、何も検出されないこと。

    担保すること: 何でもない地点で要注意ポイントが出ない（誤検出しない）こと。
    以降のテストは、この基本形から1項目ずつ変えて「何が判定を変えるか」を確かめる。
    """
    assert kinds(ctx()) == []


def test_right_turn_at_major_junction():
    """大きな道路（primary）がある交差点で右折すると、right_turn_major になること。"""
    assert kinds(ctx(angle=90, major_road=PRIMARY)) == ["right_turn_major"]


def test_right_turn_at_wide_tertiary_junction():
    """種別が tertiary でも、片側2車線以上の道路がある交差点での右折は検出すること。

    担保すること: 明治通り・城南線のような「分類は市道だが実際は大きな道路」での右折を
    見逃さないこと。
    """
    assert kinds(ctx(angle=90, major_road=WIDE_TERTIARY)) == ["right_turn_major"]


def test_left_turn_at_major_junction_is_not_caution():
    """大きな道路の交差点でも、左折（マイナスの角度）は right_turn_major にならないこと。

    日本は左側通行なので、左折は対向車線を横切らない。右折と左折を取り違えていないことを確かめる。
    """
    assert kinds(ctx(angle=-90, major_road=PRIMARY)) == []


def test_right_turn_on_curve_without_junction_is_not_caution():
    """接続道路が2本以下（分岐のないカーブ）では、右に曲がっても右折扱いしないこと。

    担保すること: ただの右カーブを「右折」と誤検出しないこと。
    """
    assert kinds(ctx(angle=90, major_road=PRIMARY, street_count=2)) == []


def test_sharp_turn():
    """120°以上曲がる地点は、左右どちらでも sharp_turn になること（ここでは左へ130°）。"""
    assert kinds(ctx(angle=-130)) == ["sharp_turn"]


def test_merge_to_major():
    """生活道路から大きな道路（primary）へ入ると、merge_to_major になること。"""
    assert kinds(ctx(out_road=PRIMARY, major_road=PRIMARY)) == ["merge_to_major"]


def test_merge_to_narrow_tertiary_is_not_major():
    """片側1車線の tertiary へ入るのは、合流扱いしないこと。

    担保すること: 普通の市道へ入るたびに「合流」が出て、要注意ポイントが多すぎにならないこと。
    """
    road = {"highway": "tertiary", "lanes": "2", "oneway": False}
    assert kinds(ctx(out_road=road, major_road=road)) == []


def test_lane_change_on_same_major_road_is_not_merge():
    """同じ大きな道路で車線数が増えるだけ（片側2→3車線）なら、合流扱いしないこと。

    【回帰防止】明治通りは区間によって片側2〜4車線と変わる。車線数の増加を合流とみなすと、
    明治通りを直進しているだけで何度も「合流」が出てしまう。それを防ぐ条件を担保する。
    """
    wider = {"highway": "tertiary", "lanes": "6", "oneway": False}
    assert kinds(ctx(in_road=WIDE_TERTIARY, out_road=wider, major_road=wider)) == []


def test_complex_junction():
    """接続道路が5本以上（五差路以上）の交差点は、直進でも complex_junction になること。"""
    assert kinds(ctx(street_count=5)) == ["complex_junction"]


def test_multiple_kinds_at_one_point():
    """1つの地点で複数の種別が当てはまるとき、すべてを決まった順番で返すこと。

    生活道路から primary へ右折して入る → 「右折」かつ「合流」。
    担保すること: 種別を1つに絞らず、両方の注意点を利用者に伝えられること
    （GeoJSON の kinds / messages がリストである理由）。
    """
    result = kinds(ctx(angle=90, out_road=PRIMARY, major_road=PRIMARY))
    assert result == ["right_turn_major", "merge_to_major"]


# ===========================================================================
# 4. ルート全体（find_cautions）
# ===========================================================================


def test_find_cautions_on_crossroad():
    """生活道路を北上し、十字路で東西の primary に右折するルートから、要注意ポイントを取り出すこと。

          4
          │
    5 ── 2 ── 3     (2-3, 2-5 は primary、1-2, 2-4 は生活道路)
          │
          1

    ルート: 1 → 2 → 3（北向きに進み、2 で東へ右折）

    担保すること（部品をつないだときの動作）:
    - 出発地(1)と到着地(3)は対象外で、中間の交差点(2)だけが調べられること
    - グラフの座標から右へ90°と計算されること
    - 交差点につながる道路から primary を見つけ、「右折」と「合流」の両方を検出すること
    """
    g = nx.MultiDiGraph()
    # ノード番号 → (経度, 緯度) の辞書。2 を中心に、上下左右へ少しずらして配置する。
    coords = {1: (130.000, 32.999), 2: (130.000, 33.000), 3: (130.001, 33.000)}
    # 辞書の |= は「マージして代入」（Ruby の coords.merge!(...)）。
    coords |= {4: (130.000, 33.001), 5: (129.999, 33.000)}
    # .items() は (キー, 値) の組を順に返す（Ruby の each_pair）。
    # 値のタプルも (x, y) に分解して受け取っている。
    for n, (x, y) in coords.items():
        # 中心の 2 は十字路（接続道路4本）、端のノードは行き止まり（1本）。
        g.add_node(n, x=x, y=y, street_count=4 if n == 2 else 1)
    for a, b, hw in [
        (1, 2, "residential"),
        (2, 4, "residential"),
        (2, 3, "primary"),
        (2, 5, "primary"),
    ]:
        # 対面通行なので往復2本のエッジを追加する（OSMnx のグラフと同じ表現）。
        g.add_edge(a, b, highway=hw, length=100.0, risk=0.3)
        g.add_edge(b, a, highway=hw, length=100.0, risk=0.3)

    route = find_route(g, 1, 3, alpha=0)
    cautions = find_cautions(g, route)

    assert len(cautions) == 1  # 中間の交差点は 2 だけ
    assert cautions[0].node == 2
    assert cautions[0].turn_angle_deg == 90  # 北 → 東 で右へ90°
    assert cautions[0].kinds == ["right_turn_major", "merge_to_major"]


def test_accident_hotspot_even_when_going_straight():
    """直進でも、事故のスコアが 0.5 以上の交差点は accident_hotspot になること。

    担保すること: 曲がらない交差点でも、事故の多い場所を見逃さないこと。
    """
    found = judge(ctx(accident_count=7, accident_score=0.8))

    assert found == [("accident_hotspot", "事故の多い交差点（7件）")]


def test_few_accidents_are_not_hotspot():
    """事故があってもスコアが低い（7年で1〜2件）交差点は、要注意ポイントにしないこと。"""
    assert kinds(ctx(accident_count=2, accident_score=0.45)) == []
