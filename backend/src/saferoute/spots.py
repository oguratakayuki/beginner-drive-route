"""練習シーンの候補地（コンビニの駐車場・広い駐車場）を、OSM の要素から選ぶ（設計書 step3 §6.2）。

候補の種類:
  convenience … 駐車場のあるコンビニ（「コンビニに駐車」の練習）
                OSM でコンビニの 30m 以内に、100m² 以上の駐車場の形が登録されているものだけ。
  turnaround  … 誰でも使える、平面の広い駐車場（1,000m² 以上。「方向転換」の練習）

[なぜ「駐車場を確認できたコンビニ」だけにするか]
福岡県の OSM には、コンビニが 1,676件あるが、駐車場の形が近くに登録されているのは約4分の1。
実際には郊外のコンビニのほとんどに駐車場があるが、確かめようがないものを経由地に選ぶと、
「行ってみたら駐車場がなかった」になりうる。練習の案内として、確かなものだけを使う。

[距離と面積の測り方]
緯度経度のままだと「度」の単位になるので、平面直角座標系 II 系（九州北部用。EPSG:6670、
単位はメートル）に変換してから測る。地図の投影法の一つで、狭い範囲なら距離・面積の誤差がごく小さい。

このファイルは判定（計算）だけを持つ。OSM（Overpass API）からの取得は fetch.py、
DB への保存は spot_store.py にある。

    fetch.download_spot_elements ─▶ find_spots（このファイル）─▶ spot_store.save_spots
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

import shapely
from pyproj import Transformer
from shapely.geometry import Point, Polygon
from shapely.strtree import STRtree

# 緯度経度（EPSG:4326）→ 平面直角座標系 II 系（EPSG:6670、メートル）
# always_xy=True：座標を (経度, 緯度) の順で受け渡す（shapely・GeoJSON と同じ順）
_TO_METERS = Transformer.from_crs("EPSG:4326", "EPSG:6670", always_xy=True)

# --- 候補の条件（2026-12-13 の福岡県の OSM データを見て決めた） ---
# コンビニと駐車場の距離の上限（m）。駐車場の形の「縁」までの距離で測る
CONVENIENCE_PARKING_MAX_M = 30.0
# コンビニの駐車場の広さの下限（m²）。100m² は3〜4台分。これより狭いと、駐車の練習で
# 空いている枠を選ぶ余地がない（2台分ほどの駐車場が20件あった）
CONVENIENCE_MIN_PARKING_M2 = 100.0
# 方向転換に使う駐車場の広さの下限（m²）。普通車の駐車枠1台分＋通路で約30m²。
# 1,000m² は30台程度で、空いている場所で切り返しができる広さ
TURNAROUND_MIN_AREA_M2 = 1000.0
# 使えない駐車場。access（使える人）と parking（駐車場の形式）のタグで判定する
CLOSED_ACCESS = {"private", "no", "permit"}  # 関係者だけ・許可制
# 平面ではない・車の動きが特殊な形式（立体・地下・屋上・路上・車庫）
UNSUITABLE_PARKING = {
    "multi-storey",
    "underground",
    "rooftop",
    "street_side",
    "lane",
    "carports",
    "garage_boxes",
}


@dataclass(frozen=True)
class PracticeSpot:
    """練習シーンの候補地1か所。"""

    kind: str  # "convenience" または "turnaround"
    osm_type: str  # "node" / "way" / "relation"
    osm_id: int
    name: str | None
    lat: float
    lon: float
    area_m2: float | None  # 駐車場の面積（コンビニは、その横の駐車場の面積）
    tags: dict[str, str]


# ===========================================================================
# 判定（純粋関数）
# ===========================================================================


def to_meters(geometry):
    """緯度経度の図形を、メートル単位の平面の図形にする。

    shapely.transform は図形の全座標に関数を当てはめる（Ruby の coords.map { ... } に近い）。
    interleaved=False：関数に「経度の配列, 緯度の配列」の2つを渡す（pyproj の受け取り方）。
    """
    return shapely.transform(geometry, _TO_METERS.transform, interleaved=False)


def element_center(element: dict[str, Any]) -> tuple[float, float]:
    """要素の位置 (緯度, 経度)。node はその点、way / relation は Overpass が付けた中心。"""
    if element["type"] == "node":
        return element["lat"], element["lon"]
    if "center" in element:
        return element["center"]["lat"], element["center"]["lon"]
    # out geom で取った way は中心がないので、形の点の平均で代用する
    points = element["geometry"]
    return (
        sum(p["lat"] for p in points) / len(points),
        sum(p["lon"] for p in points) / len(points),
    )


def parking_polygon(element: dict[str, Any]) -> Polygon | None:
    """駐車場の way を、メートル単位のポリゴンにする。形にできなければ None。

    relation（複数の way からなる駐車場。県内に26件）と、点だけの駐車場（node）は
    面積もコンビニとの距離も測れないので使わない。
    """
    points = element.get("geometry") or []
    if element["type"] != "way" or len(points) < 4:  # 閉じた形には始点を含めて4点以上いる
        return None
    polygon = to_meters(Polygon([(p["lon"], p["lat"]) for p in points]))
    if not polygon.is_valid or polygon.area <= 0:  # 線が交差しているなど、壊れた形
        return None
    return polygon


def is_usable_parking(tags: dict[str, str]) -> bool:
    """誰でも入れる、平面の駐車場か（タグがないものは使えるとみなす）。"""
    return tags.get("access") not in CLOSED_ACCESS and tags.get("parking") not in UNSUITABLE_PARKING


def _spot(kind: str, element: dict[str, Any], area_m2: float | None) -> PracticeSpot:
    lat, lon = element_center(element)
    tags = element.get("tags", {})
    return PracticeSpot(
        kind=kind,
        osm_type=element["type"],
        osm_id=element["id"],
        # ブランド名だけの店も多いので、name がなければ brand を使う
        name=tags.get("name") or tags.get("brand"),
        lat=lat,
        lon=lon,
        area_m2=area_m2,
        tags=tags,
    )


def find_spots(elements: Iterable[dict[str, Any]]) -> list[PracticeSpot]:
    """OSM の要素から、2種類の候補地を選ぶ。"""
    stores, parkings = [], []
    for element in elements:
        tags = element.get("tags", {})
        if tags.get("shop") == "convenience":
            stores.append(element)
        elif tags.get("amenity") == "parking" and is_usable_parking(tags):
            polygon = parking_polygon(element)
            if polygon is not None:
                parkings.append((element, polygon))

    spots = [
        _spot("turnaround", element, polygon.area)
        for element, polygon in parkings
        if polygon.area >= TURNAROUND_MIN_AREA_M2
    ]

    # STRtree は図形の空間インデックス（PostGIS の GiST と同じ役割）。
    # 「この範囲と重なる駐車場」を、全件と比べずに素早く探せる
    polygons = [polygon for _, polygon in parkings]
    tree = STRtree(polygons)
    for store in stores:
        lat, lon = element_center(store)
        point = to_meters(Point(lon, lat))
        # 店の位置から 30m の円と重なる駐車場（の添字の配列）
        nearby = tree.query(point.buffer(CONVENIENCE_PARKING_MAX_M), predicate="intersects")
        if len(nearby) == 0:
            continue
        # 30m 以内でいちばん広い駐車場を、店の駐車場とみなす（広さの目安として記録する）
        largest = max(polygons[i].area for i in nearby)
        if largest >= CONVENIENCE_MIN_PARKING_M2:
            spots.append(_spot("convenience", store, largest))
    return spots
