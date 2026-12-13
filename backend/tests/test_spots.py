"""spots（練習シーンの候補地を OSM から選ぶ）のテスト。

[このファイルが担保すること]
- 使えない駐車場（関係者だけ・立体・路上など）を候補にしないこと
- 駐車場の面積をメートル単位で正しく測ること（緯度経度のままだと「度²」になってしまう）
- コンビニは、30m 以内に駐車場の形があるものだけを候補にすること
- 方向転換の候補は、1,000m² 以上の駐車場だけにすること
- DB に保存し直すと、前回の候補が残らないこと

OSM の要素は、Overpass API が返す JSON と同じ形の辞書を手で作る。
"""

import pytest
from sqlalchemy import func, select

from saferoute.db import Spot
from saferoute.spots import (
    PracticeSpot,
    element_center,
    find_spots,
    is_usable_parking,
    parking_polygon,
    save_spots,
)

# 福岡市中央区あたり。この緯度では、1m ≈ 緯度 1/110,900 度、経度 1/92,800 度
LAT, LON = 33.58, 130.39
DEG_PER_M_LAT = 1 / 110_900
DEG_PER_M_LON = 1 / 92_800


def square_parking(osm_id: int, south_m: float, west_m: float, size_m: float, **tags) -> dict:
    """基準点から (南へ south_m、西へ west_m) の位置を南西の角とする、1辺 size_m の正方形の駐車場。

    `**tags` で、追加のタグを名前付き引数で受け取る（Ruby の **opts）。
    """
    s = LAT + south_m * DEG_PER_M_LAT
    w = LON + west_m * DEG_PER_M_LON
    n = s + size_m * DEG_PER_M_LAT
    e = w + size_m * DEG_PER_M_LON
    corners = [(s, w), (s, e), (n, e), (n, w), (s, w)]  # 始点に戻って閉じる
    return {
        "type": "way",
        "id": osm_id,
        "geometry": [{"lat": lat, "lon": lon} for lat, lon in corners],
        "tags": {"amenity": "parking"} | tags,  # 辞書のマージ（Ruby の merge）
    }


def store(osm_id: int, north_m: float = 0.0, name: str = "テストマート") -> dict:
    """基準点から north_m だけ北にあるコンビニ（点）。"""
    return {
        "type": "node",
        "id": osm_id,
        "lat": LAT + north_m * DEG_PER_M_LAT,
        "lon": LON,
        "tags": {"shop": "convenience", "name": name},
    }


# ===========================================================================
# 個々の判定
# ===========================================================================


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ({}, True),  # タグがなければ使えるとみなす
        ({"access": "customers"}, True),  # お店の利用者用（コンビニの駐車場はこれ）
        ({"access": "private"}, False),  # 関係者だけ
        ({"parking": "surface"}, True),  # 平面
        ({"parking": "multi-storey"}, False),  # 立体
        ({"parking": "street_side"}, False),  # 路上
    ],
)
def test_is_usable_parking(tags, expected):
    """誰でも入れる平面の駐車場だけを、使えるとすること。"""
    assert is_usable_parking(tags) is expected


def test_parking_polygon_measures_area_in_square_meters():
    """40m 四方の駐車場の面積が、約1,600m² になること。

    担保すること: 緯度経度を平面直角座標（メートル）に直してから測っていること。
    度のまま測ると 0.0000002 のような値になり、面積の条件が働かない。
    """
    polygon = parking_polygon(square_parking(1, 0, 0, 40))

    assert polygon.area == pytest.approx(1600, rel=0.02)  # 2% の誤差まで許す


def test_parking_polygon_skips_points():
    """点だけの駐車場（node）は、形がないので None になること。"""
    node = {"type": "node", "id": 1, "lat": LAT, "lon": LON, "tags": {"amenity": "parking"}}

    assert parking_polygon(node) is None


def test_element_center_of_way_without_center_uses_mean_of_points():
    """中心が付いていない way は、形の点の平均を位置にすること。"""
    lat, lon = element_center(
        {"type": "way", "geometry": [{"lat": 1, "lon": 2}, {"lat": 3, "lon": 4}]}
    )

    assert (lat, lon) == (2, 3)


# ===========================================================================
# 候補の選び方
# ===========================================================================


def kinds_by_id(spots: list[PracticeSpot]) -> dict[int, str]:
    return {s.osm_id: s.kind for s in spots}


def test_convenience_needs_parking_within_30m():
    """コンビニは、30m 以内に駐車場があるものだけ候補になること。

    駐車場は基準点の南 10m〜40m の 30m 四方（店からの距離は北の縁まで）:
      店 101 … 基準点にある → 駐車場の縁まで 10m → 候補
      店 102 … 北へ 50m → 縁まで 60m → 候補にしない
    """
    elements = [square_parking(1, -40, -15, 30), store(101), store(102, north_m=50)]

    spots = find_spots(elements)

    assert kinds_by_id(spots) == {101: "convenience"}  # 駐車場 1 は 900m² で方向転換には狭い
    assert spots[0].area_m2 == pytest.approx(900, rel=0.02)
    assert spots[0].name == "テストマート"


def test_convenience_uses_largest_nearby_parking():
    """30m 以内にいくつか駐車場があれば、いちばん広いものを店の駐車場とし、狭すぎる店は除くこと。

    店 101 … 隣に 8m 四方（64m²）と 20m 四方（400m²）→ 広い方の 400m² で候補
    店 102 … 隣に 8m 四方（64m²）だけ → 100m² 未満なので候補にしない
    """
    elements = [
        square_parking(1, -20, -4, 8),
        square_parking(2, 5, -10, 20),
        store(101),
        square_parking(3, 990, -4, 8),
        store(102, north_m=1000),
    ]

    spots = find_spots(elements)

    assert kinds_by_id(spots) == {101: "convenience"}
    assert spots[0].area_m2 == pytest.approx(400, rel=0.02)


def test_convenience_ignores_private_parking():
    """店の隣でも、関係者だけの駐車場しかなければ候補にしないこと。"""
    elements = [square_parking(1, -40, -15, 30, access="private"), store(101)]

    assert find_spots(elements) == []


def test_turnaround_needs_1000_square_meters():
    """方向転換の候補は 1,000m² 以上の駐車場だけで、立体駐車場は除くこと。

    駐車場 1 … 40m 四方 = 1,600m² → 候補
    駐車場 2 … 30m 四方 =   900m² → 狭い
    駐車場 3 … 50m 四方だが立体 → 除く
    """
    elements = [
        square_parking(1, 0, 0, 40),
        square_parking(2, 1000, 0, 30),
        square_parking(3, 2000, 0, 50, parking="multi-storey"),
    ]

    assert kinds_by_id(find_spots(elements)) == {1: "turnaround"}


# ===========================================================================
# DB への保存（Docker の DB が必要）
# ===========================================================================


@pytest.mark.db
def test_save_spots_replaces_previous(session):
    """保存し直すと、前回の候補が消えて今回の分だけになること。"""
    first = find_spots([square_parking(1, 0, 0, 40), square_parking(2, 1000, 0, 40)])
    save_spots(session, first)
    session.commit()
    second = find_spots([square_parking(3, 0, 0, 40)])
    save_spots(session, second)
    session.commit()

    assert session.scalar(select(func.count()).select_from(Spot)) == 1
    saved = session.scalars(select(Spot)).one()
    assert (saved.kind, saved.osm_id) == ("turnaround", 3)
