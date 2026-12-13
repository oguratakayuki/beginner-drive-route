"""area（対象エリア＝福岡県の境界）のテスト。

[このファイルが担保すること]
- 地点がエリアの中か外かを、境界線の上も含めて正しく判定できること
- 画面に送る境界線が、GeoJSON の Feature の形になり、点の数が減らされていること

本物の県境（約12,000点）は使わず、結果がひと目でわかる矩形と三角形で確かめる。
"""

import pytest
from shapely.geometry import Polygon

from saferoute.core.area import TargetArea

# 経度 130.0〜131.0、緯度 33.0〜34.0 の正方形
SQUARE = TargetArea.from_bounds(west=130.0, south=33.0, east=131.0, north=34.0)


@pytest.mark.parametrize(
    ("lat", "lon", "expected"),
    [
        (33.5, 130.5, True),  # 真ん中
        (34.0, 130.5, True),  # 北の境界線の上（含める）
        (34.1, 130.5, False),  # 北の外
        (33.5, 129.9, False),  # 西の外
    ],
)
def test_contains(lat, lon, expected):
    """エリアの中・境界線の上は True、外は False になること。

    担保すること: 緯度と経度の順番を取り違えていないこと
    （shapely は (経度, 緯度) の順なので、area.py の中で入れ替えている）。
    """
    assert SQUARE.contains(lat, lon) is expected


def test_contains_follows_polygon_shape():
    """矩形ではなく、ポリゴンの形どおりに判定すること。

    三角形 (130,33)-(131,33)-(130,34) の右上の部分は、外接する矩形の中だが三角形の外。
    担保すること: bbox（矩形）での判定に戻っていないこと（県境に沿って判定できること）。
    """
    triangle = TargetArea(Polygon([(130.0, 33.0), (131.0, 33.0), (130.0, 34.0)]))

    assert triangle.contains(33.2, 130.2) is True
    assert triangle.contains(33.9, 130.9) is False


def test_outline_geojson_is_simplified_feature():
    """境界線が GeoJSON の Feature になり、細かいでこぼこが省かれること。

    正方形の1辺に、0.0001度（約10m）だけ外に出た点を足した5角形を作る。
    簡略化（0.002度 ≈ 200m 未満の凹凸を省く）すると、その点は消えて正方形の4角に戻る。
    担保すること: 画面に送るデータ量を抑えられること（本物の県境は約12,000点 → 約300点）。
    """
    bumpy = TargetArea(
        Polygon([(130.0, 33.0), (130.5, 32.9999), (131.0, 33.0), (131.0, 34.0), (130.0, 34.0)])
    )

    outline = bumpy.outline_geojson()

    assert outline["type"] == "Feature"
    assert outline["geometry"]["type"] == "Polygon"
    ring = outline["geometry"]["coordinates"][0]
    # GeoJSON のポリゴンは最初と最後が同じ点なので、4角 + 1 = 5点
    assert len(ring) == 5
    assert (130.5, 32.9999) not in ring
