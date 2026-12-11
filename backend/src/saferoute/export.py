"""ルートと要注意ポイントを GeoJSON に変換する（設計書 §5）。

フロントエンド（ステップ2）はこの GeoJSON を読むだけにし、計算ロジックは持たせない。
すべての Feature は properties.layer を持ち、フロントエンドはそれで描画を切り替える。
"""

import json
from pathlib import Path
from typing import Any

import networkx as nx

from saferoute.caution import Caution
from saferoute.geo import edge_coords
from saferoute.routing import Route
from saferoute.scoring.factors import as_list

# 座標の小数点以下の桁数。6桁で約 0.1m の精度があり、ファイルサイズも抑えられる。
COORD_DIGITS = 6

GeoJSON = dict[str, Any]


def _round_coords(coords: list[tuple[float, float]]) -> list[list[float]]:
    return [[round(lon, COORD_DIGITS), round(lat, COORD_DIGITS)] for lon, lat in coords]


def _join(value: Any) -> str | None:
    """リストになりうるタグ値（name, highway）を1つの文字列にする。"""
    items = [str(v) for v in as_list(value)]
    return "・".join(items) if items else None


def route_to_geojson(graph: nx.MultiDiGraph, route: Route) -> GeoJSON:
    """ルートを、道路区間ごとの LineString の FeatureCollection にする。

    区間ごとに分けるのは、フロントエンドでリスクに応じて色分けできるようにするため。
    ルート全体の集計値は FeatureCollection の metadata に入れる。
    """
    features = []
    for u, v, key in route.edges:
        edge = graph.edges[u, v, key]
        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "LineString",
                    "coordinates": _round_coords(edge_coords(graph, u, v, key)),
                },
                "properties": {
                    "layer": "route.segment",
                    "risk": round(edge["risk"], 2),
                    "reasons": edge["reasons"],
                    "highway": _join(edge.get("highway")),
                    "name": _join(edge.get("name")),
                    "length_m": round(edge["length"], 1),
                },
            }
        )

    return {
        "type": "FeatureCollection",
        "metadata": {
            "alpha": route.alpha,
            "length_m": round(route.length_m, 1),
            "mean_risk": round(route.mean_risk, 2),
            "high_risk_length_m": round(route.high_risk_length_m, 1),
        },
        "features": features,
    }


def cautions_to_geojson(cautions: list[Caution]) -> GeoJSON:
    """要注意ポイントを Point の FeatureCollection にする。"""
    features = [
        {
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": _round_coords([(c.lon, c.lat)])[0],
            },
            "properties": {
                "layer": "caution.turn",
                "kinds": c.kinds,
                "messages": c.messages,
                "turn_angle_deg": c.turn_angle_deg,
            },
        }
        for c in cautions
    ]
    return {"type": "FeatureCollection", "features": features}


def save_geojson(data: GeoJSON, path: Path) -> None:
    """GeoJSON をファイルに保存する（日本語をそのまま読めるよう ensure_ascii=False）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
