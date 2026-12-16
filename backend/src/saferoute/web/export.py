"""ルートと要注意ポイントを GeoJSON に変換する（設計書 §5）。

フロントエンド（ステップ2）はこの GeoJSON を読むだけにし、計算ロジックは持たせない。
すべての Feature は properties.layer を持ち、フロントエンドはそれで描画を切り替える。

[Python メモ]
GeoJSON は Python の「辞書とリストの入れ子」としてそのまま組み立て、最後に json.dumps で文字列にする
（Ruby で Hash と Array を組み立てて JSON.generate するのと同じ）。
"""

import json
from pathlib import Path
from typing import Any

import networkx as nx

from saferoute.app.service import RoutePlan
from saferoute.core.caution import Caution
from saferoute.core.geo import edge_coords
from saferoute.core.guidance import Step
from saferoute.core.practice import SkillCount
from saferoute.core.roads import EdgeAttr, GraphAttr, as_list, is_oneway, parse_lanes
from saferoute.core.routing import Route
from saferoute.core.waypoints import Candidate

# 座標の小数点以下の桁数。6桁で約 0.1m の精度があり、ファイルサイズも抑えられる。
COORD_DIGITS = 6

GeoJSON = dict[str, Any]


def _round_coords(coords: list[tuple[float, float]]) -> list[list[float]]:
    """座標の列を小数第6位に丸め、JSON にしやすいリストのリストにする。

    例: [(130.3795123456, 33.5782019)] → [[130.379512, 33.578202]]
    """
    # `for lon, lat in coords` で、各タプル (経度, 緯度) を2つの変数に分解して受け取る。
    # Ruby の coords.map { |lon, lat| [lon.round(6), lat.round(6)] } と同じ。
    return [[round(lon, COORD_DIGITS), round(lat, COORD_DIGITS)] for lon, lat in coords]


def _join(value: Any) -> str | None:
    """リストになりうるタグ値（name, highway）を1つの文字列にする。

    例: ['residential', 'unclassified'] → 'residential・unclassified'、None → None
    """
    # str(v) は文字列への変換（Ruby の to_s）。
    items = [str(v) for v in as_list(value)]
    # "・".join(items) は Ruby の items.join("・")（Python は区切り文字側のメソッド）。
    return "・".join(items) if items else None


def route_to_geojson(
    graph: nx.MultiDiGraph, route: Route, skills: list[SkillCount] | None = None
) -> GeoJSON:
    """ルートを、道路区間ごとの LineString の FeatureCollection にする。

    区間ごとに分けるのは、フロントエンドでリスクに応じて色分けできるようにするため。
    ルート全体の集計値は FeatureCollection の metadata に入れる。
    skills（このルートで練習できる動作。practice.py）を渡すと、metadata の skills に入れる。
    """
    features = []
    # route.edges は [(u, v, key), ...]。各タプルを3つの変数に分解して受け取る。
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
                    # round(値, 桁数) は小数を指定の桁に丸める（Ruby の value.round(2)）。
                    # 0.30000000000000004 のような浮動小数点の誤差を表示に出さないため。
                    "risk": round(edge[EdgeAttr.RISK], 2),
                    "reasons": edge[EdgeAttr.REASONS],
                    "highway": _join(edge.get("highway")),
                    "name": _join(edge.get("name")),
                    "length_m": round(edge["length"], 1),
                    # 車の目線で車線の線を描くのに使う（#34）。lanes は OSM のタグがあるときだけ
                    # （道路種別からの推定値は使わない。目安の線でも、タグのない道に車線を作らない）
                    "lanes": parse_lanes(edge.get("lanes")),
                    "oneway": is_oneway(edge),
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
            "accident_count": route.accident_count,
            # 事故データの期間（例: '2019〜2025年'）。読み込んでいなければ None（JSON の null）
            "accident_period": graph.graph.get(GraphAttr.ACCIDENT_PERIOD),
            # [{"kind": "right_turn", "label": "信号のない交差点で右折", "count": 2}, ...]
            # `or []` は「None なら空リスト」（Ruby の skills || []）
            "skills": [{"kind": s.kind, "label": s.label, "count": s.count} for s in skills or []],
        },
        "features": features,
    }


def cautions_to_geojson(cautions: list[Caution]) -> GeoJSON:
    """要注意ポイントを Point の FeatureCollection にする。"""
    # リスト内包表記の「式」の部分に、辞書をまるごと書いている。
    # Ruby の cautions.map { |c| { "type" => "Feature", ... } } と同じ。
    features = [
        {
            "type": "Feature",
            "geometry": {
                "type": "Point",
                # 1点だけのリストを丸めて、先頭（[0]）を取り出している。
                "coordinates": _round_coords([(c.lon, c.lat)])[0],
            },
            "properties": {
                "layer": "caution.turn",
                "kinds": c.kinds,
                "messages": c.messages,
                "turn_angle_deg": c.turn_angle_deg,
                "accident_count": c.accident_count,
            },
        }
        for c in cautions
    ]
    return {"type": "FeatureCollection", "features": features}


def waypoints_to_geojson(stops: list[Candidate], unavailable: list[str]) -> GeoJSON:
    """経由地（練習シーンの立ち寄り先）を、立ち寄る順の Point の FeatureCollection にする。

    寄れなかったシーンは metadata の unavailable に入れる（画面で「寄れませんでした」と出す）。
    """
    features = [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": _round_coords([(c.lon, c.lat)])[0]},
            "properties": {
                "layer": "waypoint",
                # enumerate(リスト, 1) は 1 から番号を振る（Ruby の each.with_index(1)）
                "order": order,
                "scene": c.kind,
                "name": c.name,
                # 面積は目安なので整数に丸める。コンビニで駐車場の面積が分からなければ None
                "area_m2": round(c.area_m2) if c.area_m2 is not None else None,
            },
        }
        for order, c in enumerate(stops, 1)
    ]
    return {
        "type": "FeatureCollection",
        "metadata": {"unavailable": unavailable},
        "features": features,
    }


# `-> None` は「戻り値なし」
# （Ruby では最後の式が戻り値になるが、Python は return がなければ None を返す）。
def save_geojson(data: GeoJSON, path: Path) -> None:
    """GeoJSON をファイルに保存する（日本語をそのまま読めるよう ensure_ascii=False）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    # json.dumps は Ruby の JSON.pretty_generate に相当。
    #   ensure_ascii=False … 日本語を 城 のようにエスケープせず、そのまま書く
    #   indent=2          … 2スペースでインデントして読みやすくする
    # path.write_text は Ruby の File.write(path, 文字列)。
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def steps_to_json(steps: list[Step]) -> list[dict[str, Any]]:
    """案内リストを JSON にしやすい辞書のリストにする（GeoJSON ではない、ただの配列）。"""
    return [
        {
            "kind": s.kind,
            "label": s.label,
            "distance_m": round(s.distance_m),  # 画面では m 単位で出すので整数にする
            "lat": round(s.lat, COORD_DIGITS),
            "lon": round(s.lon, COORD_DIGITS),
            "road": s.road,
            "caution_index": s.caution_index,
            "stop_order": s.stop_order,
        }
        for s in steps
    ]


def plan_to_geojson(graph: nx.MultiDiGraph, plan: RoutePlan) -> dict[str, Any]:
    """RoutePlan を、frontend が読む4つの GeoJSON と案内リスト（steps）にする。

    route / baseline / cautions の形はステップ1・2で出力していたファイルと同じ。
    waypoints（経由地）はステップ3c で追加した。練習シーンを指定しなければ空。
    ここでは計算をせず、plan_route で求めた結果を GeoJSON の形に写すだけにする。
    """
    return {
        "route": route_to_geojson(graph, plan.route, plan.skills),
        "baseline": route_to_geojson(graph, plan.baseline, plan.baseline_skills),
        "cautions": cautions_to_geojson(plan.cautions),
        "waypoints": waypoints_to_geojson(plan.stops, plan.unavailable),
        "steps": steps_to_json(plan.steps),  # 案内リスト（#27）
    }
