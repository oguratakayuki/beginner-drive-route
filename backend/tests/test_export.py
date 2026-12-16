"""export（GeoJSON 出力）のテスト。

[このファイルが担保すること]
frontend は GeoJSON を読むだけで、中身の形を TypeScript の型（frontend/src/types.ts）として
前提にしている。
そのため、出力の形が設計書 §5 のスキーマから少しでも変わると、画面が壊れる。
このテストは backend と frontend の「約束（スキーマ）」を守るためのもの。

- 区間ごとの Feature に、決められた properties がすべて、決められた形で入ること
- 座標・数値が決めた桁数に丸められること
- リストになったタグが1つの文字列に結合されること
- 車線数（lanes）はタグがあるときだけ整数で入り、ないときは null になること（推定値は入れない）
- 日本語がエスケープされずに保存されること
"""

import json

import networkx as nx

from saferoute.core.caution import Caution
from saferoute.core.routing import find_route
from saferoute.web.export import cautions_to_geojson, route_to_geojson, save_geojson


def make_graph() -> nx.MultiDiGraph:
    """丸めと結合の処理を確かめるための、1区間だけのグラフ。

    わざと「丸めが必要な値」と「リストになったタグ」を入れている:
    - x=130.0000001 … 小数第6位に丸めると 130.0 になる
    - length=93.25  … 小数第1位に丸めると 93.2 になる（下のテストのコメント参照）
    - risk=0.333    … 小数第2位に丸めると 0.33 になる
    - highway がリスト … "residential・unclassified" に結合される
    """
    g = nx.MultiDiGraph()
    g.add_node(1, x=130.0000001, y=33.0)
    g.add_node(2, x=130.001, y=33.0)
    g.add_edge(
        1,
        2,
        length=93.25,
        risk=0.333,
        reasons=["生活道路(residential)"],
        highway=["residential", "unclassified"],
        name="大名中央通り",
    )
    return g


def test_route_to_geojson():
    """ルートの GeoJSON が、スキーマどおりの構造と値になること。

    properties は辞書全体を == で比較している。項目の過不足があっても失敗するので、
    「frontend の型と食い違う項目を追加・削除していないこと」まで担保できる。
    """
    g = make_graph()
    data = route_to_geojson(g, find_route(g, 1, 2, alpha=2))

    assert data["type"] == "FeatureCollection"
    # 【Python の丸めに注意】93.25 を小数第1位に丸めると 93.2 になる
    # （Ruby の 93.25.round(1) は 93.3）。
    # Python の round は「ちょうど真ん中のときは偶数側に丸める」方式（銀行丸め）のため。
    # 表示用の値なので、この差は問題にしていない。
    assert data["metadata"]["length_m"] == 93.2
    # 事故データを読み込んでいないグラフでは、件数 0・期間なし（JSON では null）
    assert data["metadata"]["accident_count"] == 0
    assert data["metadata"]["accident_period"] is None
    assert data["metadata"]["skills"] == []  # 練習できる動作を渡さなければ空
    feature = data["features"][0]
    assert feature["geometry"] == {
        "type": "LineString",
        "coordinates": [[130.0, 33.0], [130.001, 33.0]],  # 130.0000001 → 130.0（6桁に丸める）
    }
    assert feature["properties"] == {
        "layer": "route.segment",  # frontend が描き方を決める目印
        "risk": 0.33,  # 0.333 → 0.33
        "reasons": ["生活道路(residential)"],
        "highway": "residential・unclassified",  # リスト → 「・」で結合した文字列
        "name": "大名中央通り",
        "length_m": 93.2,
        "lanes": None,  # lanes タグがない（生活道路には推定値も入れない）
        "oneway": False,
    }


def test_route_to_geojson_lanes():
    """車線数と一方通行が、車の目線で車線の線を描ける形で入ること（#34）。

    - lanes タグが複数の値なら最大値（parse_lanes と同じ）
    - 幹線道路でも、lanes タグがなければ null（道路種別から推定した値は入れない。
      画面で「タグのない道は端の線だけ」にするため）
    """
    g = nx.MultiDiGraph()
    g.add_node(1, x=130.0, y=33.0)
    g.add_node(2, x=130.001, y=33.0)
    g.add_node(3, x=130.002, y=33.0)
    common = {"length": 93.0, "risk": 0.5, "reasons": [], "highway": "trunk"}
    g.add_edge(1, 2, **common, lanes=["2", "4"], oneway="yes")
    g.add_edge(2, 3, **common)  # 幹線道路だが lanes タグがない
    props = [f["properties"] for f in route_to_geojson(g, find_route(g, 1, 3, alpha=0))["features"]]

    assert (props[0]["lanes"], props[0]["oneway"]) == (4, True)
    assert (props[1]["lanes"], props[1]["oneway"]) == (None, False)


def test_cautions_to_geojson():
    """要注意ポイントの GeoJSON が、Point と決められた properties になること。

    座標が [経度, 緯度] の順（GeoJSON の仕様）になっていることを確かめる。
    Caution は lat, lon の順で持っているので、ここで順番を入れ替え損ねると地図上の位置がずれる。
    """
    caution = Caution(
        node=1,
        lat=33.58,
        lon=130.39,
        turn_angle_deg=91,
        kinds=["right_turn_major"],
        messages=["右折：明治通り（片側2車線）の交差点"],
        accident_count=2,
    )
    feature = cautions_to_geojson([caution])["features"][0]
    assert feature["geometry"] == {"type": "Point", "coordinates": [130.39, 33.58]}  # [経度, 緯度]
    assert feature["properties"]["layer"] == "caution.turn"
    assert feature["properties"]["kinds"] == ["right_turn_major"]
    assert feature["properties"]["accident_count"] == 2


# tmp_path は pytest が用意する一時ディレクトリ（Path 型）。テストが終わると自動で片付く。
# 引数に名前を書くだけで使える組み込みの fixture（RSpec で Dir.mktmpdir を使うのに近い）。
def test_save_geojson_keeps_japanese(tmp_path):
    """日本語がエスケープされずに保存され、読み戻しても同じ値になること。

    担保すること:
    - ファイルを開いて目で見たときに日本語が読めること（\\u660e のような表記にならない）
    - 保存先のディレクトリ（out/）がなくても自動で作られること
    """
    path = tmp_path / "out" / "a.geojson"  # out/ はまだ存在しない
    save_geojson({"type": "FeatureCollection", "features": [], "note": "明治通り"}, path)
    text = path.read_text(encoding="utf-8")
    # `"明治通り" in text` は「文字列に含まれるか」（Ruby の text.include?("明治通り")）。
    assert "明治通り" in text
    # json.loads は JSON 文字列を辞書に戻す（Ruby の JSON.parse）。
    assert json.loads(text)["note"] == "明治通り"
