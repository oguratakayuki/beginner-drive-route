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

from saferoute.accident_risk import attach_accidents
from saferoute.config import OUTPUT_DIR
from saferoute.export import GeoJSON, save_geojson
from saferoute.fetch import load_area, load_graph
from saferoute.routing import DEFAULT_ALPHA
from saferoute.scoring import score_graph
from saferoute.service import RoadNetwork, parse_latlon, plan_route, plan_to_geojson

DEFAULT_ORIGIN = "33.5806,130.3776"  # 六本松駅付近
DEFAULT_DESTINATION = "33.5916,130.3988"  # 天神駅付近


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

    graph = load_graph()
    attach_accidents(graph)  # DB から事故件数を読む（DB が動いていなければ考慮しない）
    network = RoadNetwork.build(score_graph(graph), load_area())
    graph = network.graph
    # 入力チェックからルート探索・要注意ポイントまでは、API と共通の plan_route に任せる。
    plan = plan_route(
        network, parse_latlon(args.origin), parse_latlon(args.destination), args.alpha
    )
    route, baseline, cautions = plan.route, plan.baseline, plan.cautions

    # 辞書から3つの値を取り出す（キーの順番ではなく名前で取り出しているので取り違えない）。
    geojson = plan_to_geojson(graph, plan)
    route_json, baseline_json, cautions_json = (
        geojson["route"],
        geojson["baseline"],
        geojson["cautions"],
    )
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
