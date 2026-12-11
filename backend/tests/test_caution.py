"""caution のテスト。

角度計算と判定ルールは純粋関数として個別に、最後に小さな十字路グラフで全体を確かめる。
"""

import networkx as nx
import pytest
from shapely.geometry import LineString

from saferoute.caution import (
    JunctionContext,
    approach_bearing,
    describe_road,
    find_cautions,
    is_major,
    judge,
    road_rank,
    turn_angle,
)
from saferoute.routing import find_route

# --- 角度計算 -------------------------------------------------------------


@pytest.mark.parametrize(
    ("bearing_in", "bearing_out", "expected"),
    [
        (0, 90, 90),  # 北→東：右折
        (0, 270, -90),  # 北→西：左折
        (350, 10, 20),  # 0° をまたぐ
        (90, 90, 0),  # 直進
        (0, 150, 150),  # 鋭角の右折
    ],
)
def test_turn_angle(bearing_in, bearing_out, expected):
    assert turn_angle(bearing_in, bearing_out) == pytest.approx(expected)


def test_approach_bearing_uses_last_segment_of_curved_road():
    # 東へ進んでから最後に北へ曲がって 2 に入る道 → 進入方位は北(0°)付近
    g = nx.MultiDiGraph()
    g.add_node(1, x=130.000, y=33.000)
    g.add_node(2, x=130.001, y=33.001)
    g.add_edge(1, 2, geometry=LineString([(130.000, 33.000), (130.001, 33.000), (130.001, 33.001)]))
    assert approach_bearing(g, 1, 2, 0) == pytest.approx(0, abs=1)


@pytest.mark.parametrize(
    ("highway", "expected"),
    [("trunk", 4), ("primary_link", 3), ("residential", 0), (["tertiary", "secondary"], 2)],
)
def test_road_rank(highway, expected):
    assert road_rank(highway) == expected


# --- 大きな道路の判定 -----------------------------------------------------


@pytest.mark.parametrize(
    ("road", "expected"),
    [
        ({"highway": "secondary", "oneway": False}, True),
        ({"highway": "tertiary", "lanes": "4", "oneway": False}, True),  # 城南線・明治通りの形
        ({"highway": "tertiary", "lanes": "2", "oneway": False}, False),
        ({"highway": "residential", "oneway": False}, False),
    ],
)
def test_is_major(road, expected):
    assert is_major(road) is expected


@pytest.mark.parametrize(
    ("road", "expected"),
    [
        (
            {"highway": "tertiary", "lanes": "6", "oneway": False, "name": "明治通り"},
            "明治通り（片側3車線）",
        ),
        ({"highway": "secondary", "lanes": "2", "oneway": False}, "県道（secondary）"),
        ({"highway": "tertiary", "lanes": "4", "oneway": False}, "主な市道（tertiary・片側2車線）"),
    ],
)
def test_describe_road(road, expected):
    assert describe_road(road) == expected


# --- 判定ルール -----------------------------------------------------------

RESIDENTIAL = {"highway": "residential", "oneway": False}
PRIMARY = {"highway": "primary", "oneway": False}  # 片側2車線と推定される
WIDE_TERTIARY = {"highway": "tertiary", "lanes": "4", "oneway": False}


def ctx(**overrides) -> JunctionContext:
    """「生活道路どうしの十字路を直進」を基本形とし、一部だけ変えて使う。"""
    base = dict(
        angle=0,
        in_road=RESIDENTIAL,
        out_road=RESIDENTIAL,
        major_road=RESIDENTIAL,
        street_count=4,
    )
    return JunctionContext(**(base | overrides))


def kinds(context: JunctionContext) -> list[str]:
    return [kind for kind, _ in judge(context)]


def test_straight_on_residential_is_not_caution():
    assert kinds(ctx()) == []


def test_right_turn_at_major_junction():
    assert kinds(ctx(angle=90, major_road=PRIMARY)) == ["right_turn_major"]


def test_right_turn_at_wide_tertiary_junction():
    assert kinds(ctx(angle=90, major_road=WIDE_TERTIARY)) == ["right_turn_major"]


def test_left_turn_at_major_junction_is_not_caution():
    assert kinds(ctx(angle=-90, major_road=PRIMARY)) == []


def test_right_turn_on_curve_without_junction_is_not_caution():
    assert kinds(ctx(angle=90, major_road=PRIMARY, street_count=2)) == []


def test_sharp_turn():
    assert kinds(ctx(angle=-130)) == ["sharp_turn"]


def test_merge_to_major():
    assert kinds(ctx(out_road=PRIMARY, major_road=PRIMARY)) == ["merge_to_major"]


def test_merge_to_narrow_tertiary_is_not_major():
    road = {"highway": "tertiary", "lanes": "2", "oneway": False}
    assert kinds(ctx(out_road=road, major_road=road)) == []


def test_lane_change_on_same_major_road_is_not_merge():
    wider = {"highway": "tertiary", "lanes": "6", "oneway": False}
    assert kinds(ctx(in_road=WIDE_TERTIARY, out_road=wider, major_road=wider)) == []


def test_complex_junction():
    assert kinds(ctx(street_count=5)) == ["complex_junction"]


def test_multiple_kinds_at_one_point():
    result = kinds(ctx(angle=90, out_road=PRIMARY, major_road=PRIMARY))
    assert result == ["right_turn_major", "merge_to_major"]


# --- ルート全体 -----------------------------------------------------------


def test_find_cautions_on_crossroad():
    """生活道路を北上し、十字路で東西の primary に右折する。

          4
          │
    5 ── 2 ── 3     (2-3, 2-5 は primary)
          │
          1
    """
    g = nx.MultiDiGraph()
    coords = {1: (130.000, 32.999), 2: (130.000, 33.000), 3: (130.001, 33.000)}
    coords |= {4: (130.000, 33.001), 5: (129.999, 33.000)}
    for n, (x, y) in coords.items():
        g.add_node(n, x=x, y=y, street_count=4 if n == 2 else 1)
    for a, b, hw in [
        (1, 2, "residential"),
        (2, 4, "residential"),
        (2, 3, "primary"),
        (2, 5, "primary"),
    ]:
        g.add_edge(a, b, highway=hw, length=100.0, risk=0.3)
        g.add_edge(b, a, highway=hw, length=100.0, risk=0.3)

    route = find_route(g, 1, 3, alpha=0)
    cautions = find_cautions(g, route)

    assert len(cautions) == 1
    assert cautions[0].node == 2
    assert cautions[0].turn_angle_deg == 90
    assert cautions[0].kinds == ["right_turn_major", "merge_to_major"]
