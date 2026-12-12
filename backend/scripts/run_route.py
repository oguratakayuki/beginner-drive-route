"""出発地・目的地を指定してルートを計算し、GeoJSON を出力するスクリプト。

実行例:
  uv run python scripts/run_route.py                       # 六本松駅付近 → 天神駅付近
  uv run python scripts/run_route.py --from 33.5806,130.3776 --to 33.5916,130.3988 --alpha 2

出力（data/output/）:
  route.geojson     … ルート（区間ごと、リスク・理由付き）
  cautions.geojson  … 要注意ポイント
  baseline.geojson  … 比較用の最短経路（α=0）
  preview.geojson   … 上の3つをまとめ、geojson.io で色分け表示できるようにしたもの
"""

# argparse はコマンドライン引数を解析する標準ライブラリ（Ruby の OptionParser）。
import argparse

from saferoute.caution import find_cautions
from saferoute.config import OUTPUT_DIR
from saferoute.export import GeoJSON, cautions_to_geojson, route_to_geojson, save_geojson
from saferoute.fetch import load_graph
from saferoute.routing import DEFAULT_ALPHA, find_route, nearest_node
from saferoute.scoring import score_graph

DEFAULT_ORIGIN = "33.5806,130.3776"  # 六本松駅付近
DEFAULT_DESTINATION = "33.5916,130.3988"  # 天神駅付近


def parse_latlon(text: str) -> tuple[float, float]:
    """'33.5806,130.3776' のような文字列を (緯度, 経度) の数値にする。"""
    # text.split(",") は Ruby と同じく文字列の分割。
    # (float(part) for part in ...) で各部分を数値にし、左辺の2変数に分解して代入する。
    # Ruby の lat, lon = text.split(",").map(&:to_f) と同じ。
    lat, lon = (float(part) for part in text.split(","))
    return lat, lon


def risk_color(risk: float) -> str:
    """リスクを色にする（低=緑、中=黄、高=赤）。geojson.io での目視確認用。"""
    if risk >= 0.7:
        return "#d73027"
    if risk >= 0.4:
        return "#fdae61"
    return "#1a9850"


def build_preview(route: GeoJSON, cautions: GeoJSON, baseline: GeoJSON) -> GeoJSON:
    """geojson.io が解釈するスタイル属性（stroke, marker-color など）を付けて1ファイルにまとめる。

    スタイルはプレビュー専用。フロントエンド向けの route/cautions には含めない。
    """
    features = []
    # 辞書同士の `|` は「マージした新しい辞書」を返す（Ruby の Hash#merge）。右側の値が優先される。
    # 元の辞書は変更しないので、route / cautions / baseline の中身はそのまま残る。
    #   f | {"properties": ...}  … f をコピーし、properties だけ差し替える
    #   f["properties"] | style  … 元の properties に色の指定を足す
    for f in baseline["features"]:
        style = {"stroke": "#888888", "stroke-width": 2, "stroke-opacity": 0.6}
        features.append(f | {"properties": f["properties"] | style | {"layer": "route.baseline"}})
    for f in route["features"]:
        style = {"stroke": risk_color(f["properties"]["risk"]), "stroke-width": 5}
        features.append(f | {"properties": f["properties"] | style})
    for f in cautions["features"]:
        style = {"marker-color": "#7b3294", "marker-symbol": "danger"}
        features.append(f | {"properties": f["properties"] | style})
    return {"type": "FeatureCollection", "features": features}


def main() -> None:
    parser = argparse.ArgumentParser(description="初心者向け練習ルートを GeoJSON で出力する")
    # --from は Python の予約語（from）と同じ名前なので、dest="origin" で別名の変数に入れる。
    parser.add_argument("--from", dest="origin", default=DEFAULT_ORIGIN, help="出発地 '緯度,経度'")
    parser.add_argument("--to", dest="destination", default=DEFAULT_DESTINATION, help="目的地")
    # type=float で、文字列の引数を数値に変換して受け取る。
    parser.add_argument("--alpha", type=float, default=DEFAULT_ALPHA, help="リスク回避度 α")
    args = parser.parse_args()  # args.origin, args.destination, args.alpha で値を読める

    graph = score_graph(load_graph())
    # *parse_latlon(...) で、(緯度, 経度) のタプルを2つの引数に展開して渡す
    # （Ruby の splat と同じ）。
    origin = nearest_node(graph, *parse_latlon(args.origin))
    destination = nearest_node(graph, *parse_latlon(args.destination))

    route = find_route(graph, origin, destination, args.alpha)
    baseline = find_route(graph, origin, destination, alpha=0)
    cautions = find_cautions(graph, route)

    route_json = route_to_geojson(graph, route)
    baseline_json = route_to_geojson(graph, baseline)
    cautions_json = cautions_to_geojson(cautions)
    save_geojson(route_json, OUTPUT_DIR / "route.geojson")
    save_geojson(baseline_json, OUTPUT_DIR / "baseline.geojson")
    save_geojson(cautions_json, OUTPUT_DIR / "cautions.geojson")
    save_geojson(
        build_preview(route_json, cautions_json, baseline_json),
        OUTPUT_DIR / "preview.geojson",
    )

    detour = route.length_m / baseline.length_m - 1
    # f-string の {値:書式} で表示形式を指定できる（Ruby の format に相当）。
    #   :.0f  … 小数点以下0桁（3299.0 → "3299"）
    #   :+.0% … 符号付きのパーセント表示（0.1336 → "+13%"）
    #   :.2f  … 小数点以下2桁（0.2804 → "0.28"）
    print(
        f"α={args.alpha}: {route.length_m:.0f}m（最短 {baseline.length_m:.0f}m から {detour:+.0%}）"
    )
    print(f"  平均リスク {route.mean_risk:.2f}（最短 {baseline.mean_risk:.2f}）")
    # len(x) は要素数（Ruby の x.size / x.length）。Python では関数として呼ぶ。
    print(f"  要注意ポイント {len(cautions)} 地点")
    for c in cautions:
        print(f"    - {' / '.join(c.messages)}")
    print(f"出力先: {OUTPUT_DIR}")


# このファイルを直接実行したときだけ main() を呼ぶ（他のファイルから import したときは呼ばない）。
# Ruby の `if __FILE__ == $0` と同じ定番の書き方。
if __name__ == "__main__":
    main()
