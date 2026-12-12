"""service（緯度経度 → ルート一式）のテスト。

[このファイルが担保すること]
- 緯度経度の文字列を正しく読み、形式の誤りを利用者向けのエラー（RouteRequestError）にすること
- 正しい入力から、ルート・比較用の最短経路・要注意ポイントがそろって作られること
- 計算できない入力（エリア外・道路から遠い・同じ地点・到着できない・α の範囲外）を、
  プログラムの異常終了ではなく RouteRequestError として知らせること

API はこの例外を 400 エラーに変換するだけなので、「どんな入力をエラーにするか」はここで確かめる。
グラフは tests/conftest.py の network（対象エリア内の小さな十字路）を使う。
"""

import pytest

from saferoute.service import RouteRequestError, parse_latlon, plan_route, plan_to_geojson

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


def test_plan_to_geojson_has_three_layers(network):
    """frontend が読む3つの GeoJSON（route / baseline / cautions）がそろうこと。

    キーの名前は frontend の data.ts が前提にしているので、変えると画面が壊れる。
    """
    plan = plan_route(network, SOUTH, EAST, alpha=2)
    data = plan_to_geojson(network.graph, plan)

    # 辞書のキーを set（集合）にして比べると、順番に関係なく
    # 「キーの過不足がないこと」を確かめられる。
    assert set(data) == {"route", "baseline", "cautions"}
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
