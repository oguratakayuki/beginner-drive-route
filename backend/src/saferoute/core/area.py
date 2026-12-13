"""対象エリア（福岡県の境界）を表すクラス。

ステップ3a までは緯度経度の矩形（bbox）で範囲を決めていたが、県全域に広げると
矩形では佐賀県・大分県・熊本県・山口県の一部まで入ってしまう。
そこで、OpenStreetMap の行政界（ポリゴン）をそのまま使う。

注意：OSM の県の境界は海の上まで含む（玄界灘・博多湾・有明海も「県内」になる）。
海の上の地点は service 側で「近くに道路がない」として弾く。

[Python メモ]
- shapely は図形（点・線・多角形）を扱うライブラリ。座標は (経度, 緯度) = (x, y) の順。
  Ruby なら RGeo に相当する。
"""

from dataclasses import dataclass
from typing import Any

import shapely
from shapely.geometry import MultiPolygon, Point, Polygon, box, mapping

# 画面に描く境界線の簡略化の度合い（度）。0.002度 ≈ 200m。
# 元の境界は約12,000点あり、そのまま送ると重いので、約300点（7KB）に減らす。
OUTLINE_TOLERANCE_DEG = 0.002


# frozen=True のデータクラス（Ruby の Data.define に近い）。作成後に polygon を差し替えられない。
@dataclass(frozen=True)
class TargetArea:
    """ルートを計算できる範囲。"""

    # `A | B` の型ヒントは「A または B」（Ruby の RBS の `A | B` と同じ）。
    # 県の境界は島があると MultiPolygon（複数の多角形）になることがある。
    polygon: Polygon | MultiPolygon

    # __post_init__ は、dataclass が自動で作る __init__ の最後に呼ばれるフック
    # （Ruby で initialize の最後に処理を足すイメージ）。
    def __post_init__(self) -> None:
        # prepare は「何度も contains を呼ぶ図形」を高速化する下準備（内部で索引を作る）。
        # 境界は約12,000点あるので、これがないと1回の判定ごとに全辺を調べることになる。
        shapely.prepare(self.polygon)

    # @classmethod は「インスタンスではなくクラスに対して呼ぶメソッド」
    # （Ruby の def self.from_bounds）。
    # 第1引数 cls にはクラス自身が入る。テストで「小さな矩形のエリア」を作るのに使う。
    @classmethod
    def from_bounds(cls, west: float, south: float, east: float, north: float) -> "TargetArea":
        return cls(box(west, south, east, north))

    def contains(self, lat: float, lon: float) -> bool:
        """緯度経度が範囲内にあるか（境界線の上も含む）。"""
        # contains は境界線上の点を「外」とみなすので、境界線も含める covers を使う。
        # Point は (x=経度, y=緯度) の順なので、引数の順番を入れ替えて渡す。
        return self.polygon.covers(Point(lon, lat))

    def outline_geojson(self, tolerance: float = OUTLINE_TOLERANCE_DEG) -> dict[str, Any]:
        """画面に描くための境界線（簡略化した GeoJSON の Feature）。"""
        # preserve_topology=True：簡略化で多角形の辺が交差して壊れないようにする。
        simplified = self.polygon.simplify(tolerance, preserve_topology=True)
        # mapping() は shapely の図形を GeoJSON 形式の辞書にする（Ruby の to_h に近い）。
        return {"type": "Feature", "properties": {}, "geometry": mapping(simplified)}
