"""出発地・目的地を指定してルートを計算し、GeoJSON を出力するスクリプト。

実行例:
  uv run python scripts/run_route.py                       # 六本松駅付近 → 天神駅付近
  uv run python scripts/run_route.py --from 33.5806,130.3776 --to 33.5916,130.3988 --alpha 2

出力（data/output/）:
  route.geojson     … ルート（区間ごと、リスク・理由付き）
  cautions.geojson  … 要注意ポイント
  baseline.geojson  … 比較用の最短経路（α=0）
  preview.geojson   … 上の2つと α=0 の最短経路をまとめ、geojson.io で色分け表示できるようにしたもの
"""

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
    parser.add_argument("--from", dest="origin", default=DEFAULT_ORIGIN, help="出発地 '緯度,経度'")
    parser.add_argument("--to", dest="destination", default=DEFAULT_DESTINATION, help="目的地")
    parser.add_argument("--alpha", type=float, default=DEFAULT_ALPHA, help="リスク回避度 α")
    args = parser.parse_args()

    graph = score_graph(load_graph())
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
    print(
        f"α={args.alpha}: {route.length_m:.0f}m（最短 {baseline.length_m:.0f}m から {detour:+.0%}）"
    )
    print(f"  平均リスク {route.mean_risk:.2f}（最短 {baseline.mean_risk:.2f}）")
    print(f"  要注意ポイント {len(cautions)} 地点")
    for c in cautions:
        print(f"    - {' / '.join(c.messages)}")
    print(f"出力先: {OUTPUT_DIR}")


if __name__ == "__main__":
    main()
