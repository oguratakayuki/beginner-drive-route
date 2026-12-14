"""service（緯度経度 → ルート一式）のテスト。

[このファイルが担保すること]
- 緯度経度の文字列を正しく読み、形式の誤りを利用者向けのエラー（RouteRequestError）にすること
- 正しい入力から、ルート・比較用の最短経路・要注意ポイント・練習できる動作がそろって作られること
- 計算できない入力（エリア外・道路から遠い・同じ地点・到着できない・α の範囲外）を、
  プログラムの異常終了ではなく RouteRequestError として知らせること

API はこの例外を 400 エラーに変換するだけなので、「どんな入力をエラーにするか」はここで確かめる。
グラフは tests/conftest.py の network（対象エリア内の小さな十字路）を使う。
"""

import pytest

from saferoute.app.service import RouteRequestError, parse_latlon, plan_route
from saferoute.core.waypoints import Candidate
from saferoute.web.export import plan_to_geojson

from conftest import CENTER, EAST, FAR_FROM_ROADS, ISOLATED, SOUTH

# ===========================================================================
# parse_latlon（文字列 → 緯度経度）
# ===========================================================================


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("33.5806,130.3776", (33.5806, 130.3776)),
        (" 33.5806 , 130.3776 ", (33.5806, 130.3776)),  # float() は前後の空白を無視する
    ],
)
def test_parse_latlon(text, expected):
    """'緯度,経度' の文字列を、(緯度, 経度) の数値のタプルにすること。"""
    assert parse_latlon(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "33.5806",  # 経度がない
        "33.5806,130.3776,0",  # 値が3つある
        "abc,130.3776",  # 数値ではない
        "",  # 空文字
    ],
)
def test_parse_latlon_rejects_bad_format(text):
    """形式の誤りは RouteRequestError になること（ValueError のまま外に漏らさない）。

    pytest.raises(例外の型) は「このブロックの中でその例外が起きること」を確かめる
    （RSpec の expect { ... }.to raise_error(RouteRequestError)）。
    """
    with pytest.raises(RouteRequestError):
        parse_latlon(text)


# ===========================================================================
# plan_route（正常系）
# ===========================================================================


def test_plan_route_builds_route_baseline_and_cautions(network):
    """1 の近くから 3 の近くへのルートで、3つの結果がすべて作られること。

    地点は交差点の座標から少しずらしている。最寄りの交差点（1 と 3）が選ばれることも確かめる。
    1 → 2 → 3 は「生活道路から primary へ右折」なので、2 に要注意ポイントが出る。
    """
    origin = (SOUTH[0] - 0.0001, SOUTH[1])  # ノード1のすぐ南
    destination = (EAST[0], EAST[1] + 0.0001)  # ノード3のすぐ東

    plan = plan_route(network, origin, destination, alpha=2)

    assert plan.route.nodes == [1, 2, 3]
    assert plan.route.alpha == 2
    assert plan.baseline.alpha == 0  # 比較用は必ず α=0
    assert [c.node for c in plan.cautions] == [2]


def test_plan_route_counts_skills_for_route_and_baseline(network):
    """練習できる動作を、ルートと比較用の最短経路の両方について数えること。

    計算は plan_route で済ませ、GeoJSON への変換（plan_to_geojson）は結果を写すだけにしている。
    1 → 2 → 3 は「十字路 2 で primary へ右折」なので、どちらも右折1回・合流1回。
    """
    plan = plan_route(network, SOUTH, EAST, alpha=2)

    assert {s.kind: s.count for s in plan.skills} == {"right_turn": 1, "merge": 1}
    assert {s.kind: s.count for s in plan.baseline_skills} == {"right_turn": 1, "merge": 1}


def test_plan_to_geojson_has_four_layers_and_steps(network):
    """frontend が読む4つの GeoJSON（route / baseline / cautions / waypoints）と、
    案内リスト（steps）がそろうこと。

    キーの名前は frontend の data.ts が前提にしているので、変えると画面が壊れる。
    """
    plan = plan_route(network, SOUTH, EAST, alpha=2)
    data = plan_to_geojson(network.graph, plan)

    # 辞書のキーを set（集合）にして比べると、順番に関係なく
    # 「キーの過不足がないこと」を確かめられる。
    assert set(data) == {"route", "baseline", "cautions", "waypoints", "steps"}
    assert data["route"]["metadata"]["alpha"] == 2
    assert data["cautions"]["features"][0]["properties"]["layer"] == "caution.turn"


# ===========================================================================
# plan_route（エラーになる入力）
# ===========================================================================


@pytest.mark.parametrize(
    ("origin", "destination", "message"),
    [
        # 対象エリアの北端は 33.598。それより北は道路データがない
        ((33.600, 130.385), EAST, "出発地が対象エリア"),
        (SOUTH, (33.585, 130.500), "到着地が対象エリア"),
        # エリアの中だが、最寄りの交差点まで約2km（本番では海の上をクリックした場合）
        (FAR_FROM_ROADS, EAST, "出発地の近くに車で通れる道路がありません"),
        # どちらもノード2の近く → 同じ交差点になり、ルートの長さが 0 になる
        (CENTER, (CENTER[0] + 0.0001, CENTER[1]), "近すぎます"),
        # ノード6には入る道がない（一方通行で出ていくだけ）
        (SOUTH, ISOLATED, "ルートが見つかりません"),
    ],
)
def test_plan_route_rejects_unroutable_input(network, origin, destination, message):
    """ルートを作れない入力は、理由のわかるメッセージ付きの RouteRequestError になること。

    pytest.raises(..., match="文字列") で、メッセージにその文字列が含まれることも確かめる。
    担保すること: 画面に「なぜルートが出ないのか」を表示できること。
    """
    with pytest.raises(RouteRequestError, match=message):
        plan_route(network, origin, destination, alpha=2)


@pytest.mark.parametrize("alpha", [-0.1, 10.1])
def test_plan_route_rejects_alpha_out_of_range(network, alpha):
    """α が 0〜10 の範囲外なら RouteRequestError になること。

    α がマイナスだと「リスクが高いほど安い」になり、危ない道をわざと選んでしまうため。
    """
    with pytest.raises(RouteRequestError, match="α"):
        plan_route(network, SOUTH, EAST, alpha=alpha)


# ===========================================================================
# 練習シーン
# ===========================================================================


class FakeFinder:
    """シーンごとに決まった候補を返す、候補を集めるものの偽物（DB の代わり）。

    waypoints.CandidateFinder と同じ find メソッドを持つので、本物の代わりに渡せる。
    """

    def __init__(self, candidates_by_scene):
        self.candidates_by_scene = candidates_by_scene

    def find(self, kind, origin, destination):
        return self.candidates_by_scene.get(kind, [])


def test_plan_route_with_scene_goes_through_waypoint(network):
    """練習シーンの候補（交差点 4）を通るルートになること。

    比較用の最短経路は、経由地なしのままであること（寄り道の分を比べられるように）。
    """
    shop = Candidate(1, "convenience", "テストマート", 33.586, 130.385, 400.0, node=4)

    plan = plan_route(
        network, SOUTH, EAST, alpha=2,
        scenes=["convenience"], finder=FakeFinder({"convenience": [shop]}),
    )  # fmt: skip

    assert plan.route.nodes == [1, 2, 4, 2, 3]
    assert plan.baseline.nodes == [1, 2, 3]
    assert plan.stops == [shop]
    assert plan.unavailable == []


def test_plan_route_reports_scene_without_candidates(network):
    """候補がないシーンはエラーにせず、unavailable に入れて経由地なしのルートを返すこと。

    担保すること: 郊外などで候補がなくても、ルート自体は表示できること。
    """
    plan = plan_route(
        network, SOUTH, EAST, alpha=2,
        scenes=["turnaround"], finder=FakeFinder({}),
    )  # fmt: skip

    assert plan.route.nodes == [1, 2, 3]
    assert plan.stops == []
    assert plan.unavailable == ["turnaround"]


def test_plan_route_rejects_unknown_scene(network):
    """知らない練習シーンは RouteRequestError になること。"""
    with pytest.raises(RouteRequestError, match="練習シーンの指定"):
        plan_route(network, SOUTH, EAST, alpha=2, scenes=["drift"], finder=FakeFinder({}))


def test_plan_route_keeps_scene_that_fits_when_both_do_not(network):
    """2つのシーンの両方には寄れないとき、寄れる方だけに寄ること。

    方向転換の候補は交差点 6（出ていく一方通行しかないので、入れない）、
    コンビニの候補は交差点 4。両方に寄るルートはないが、コンビニだけなら寄れる。
    担保すること: 片方が無理なせいで、もう片方まで諦めないこと。
    """
    shop = Candidate(1, "convenience", "テストマート", 33.586, 130.385, 400.0, node=4)
    lot = Candidate(2, "turnaround", None, 33.590, 130.390, 2000.0, node=6)

    plan = plan_route(
        network, SOUTH, EAST, alpha=2,
        scenes=["convenience", "turnaround"],
        finder=FakeFinder({"convenience": [shop], "turnaround": [lot]}),
    )  # fmt: skip

    assert plan.stops == [shop]
    assert plan.unavailable == ["turnaround"]
