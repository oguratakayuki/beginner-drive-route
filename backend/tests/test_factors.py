"""Factor とタグ読み取り関数のテスト。

エッジは OSMnx の属性辞書を模した dict で表す（実データの形をそのまま再現）。
"""

import pytest

from saferoute.scoring.factors import (
    MultiLaneFactor,
    NarrowRoadFactor,
    RoadClassFactor,
    parse_lanes,
    read_lanes,
)

# --- タグ読み取り ---------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2", 2),
        (["3", "4"], 4),  # 複数値は最大値（安全側）
        (None, None),
        ("2;3", None),  # 解釈できない値は欠損扱い
    ],
)
def test_parse_lanes(value, expected):
    assert parse_lanes(value) == expected


def test_read_lanes_uses_tag_when_present():
    lanes = read_lanes({"highway": "primary", "lanes": "4", "oneway": False})
    assert (lanes.total, lanes.per_direction, lanes.estimated) == (4, 2, False)


def test_read_lanes_oneway_tag_is_per_direction():
    lanes = read_lanes({"highway": "primary", "lanes": "3", "oneway": True})
    assert (lanes.total, lanes.per_direction) == (3, 3)


def test_read_lanes_estimates_from_highway():
    lanes = read_lanes({"highway": "primary", "oneway": False})
    assert (lanes.total, lanes.per_direction, lanes.estimated) == (4, 2, True)


def test_read_lanes_estimate_for_divided_road():
    # 上下線分離の幹線道路は一方通行2本で表現される → 片側2車線と推定
    lanes = read_lanes({"highway": "trunk", "oneway": True})
    assert (lanes.total, lanes.per_direction) == (2, 2)


def test_read_lanes_does_not_guess_residential():
    assert read_lanes({"highway": "residential"}) is None


# --- RoadClassFactor ------------------------------------------------------


@pytest.mark.parametrize(
    ("highway", "expected"),
    [
        ("trunk", 1.0),
        ("trunk_link", 1.0),  # 接続路は本線と同じ扱い
        ("primary", 0.8),
        ("tertiary", 0.2),
        ("residential", 0.3),
        (["tertiary", "residential"], 0.3),  # 混在時は高い方
        ("service", 0.3),  # 表に無い種別
    ],
)
def test_road_class_score(highway, expected):
    result = RoadClassFactor(weight=1.0).evaluate({"highway": highway})
    assert result.score == expected
    assert result.reason


# --- MultiLaneFactor ------------------------------------------------------


@pytest.mark.parametrize(
    ("edge", "expected"),
    [
        ({"highway": "tertiary", "lanes": "2", "oneway": False}, 0.0),  # 片側1
        ({"highway": "primary", "lanes": "4", "oneway": False}, 0.5),  # 片側2
        ({"highway": "trunk", "lanes": "6", "oneway": False}, 1.0),  # 片側3
        ({"highway": "primary", "lanes": "2", "oneway": True}, 0.5),  # 一方通行2車線
        ({"highway": "residential", "oneway": False}, 0.0),  # 推定不能
    ],
)
def test_multi_lane_score(edge, expected):
    assert MultiLaneFactor(weight=1.0).evaluate(edge).score == expected


def test_multi_lane_reason_marks_estimate():
    result = MultiLaneFactor(weight=1.0).evaluate({"highway": "primary", "oneway": False})
    assert result.reason == "片側2車線（推定）"


# --- NarrowRoadFactor -----------------------------------------------------


@pytest.mark.parametrize(
    ("edge", "expected"),
    [
        ({"highway": "residential", "lanes": "1", "oneway": False}, 1.0),
        ({"highway": "residential", "lanes": "1", "oneway": True}, 0.0),  # 一方通行は対象外
        ({"highway": "residential", "lanes": "2", "oneway": False}, 0.0),
        ({"highway": "residential", "oneway": False}, 0.0),  # 車線数不明は判定しない
    ],
)
def test_narrow_road_score(edge, expected):
    assert NarrowRoadFactor(weight=1.0).evaluate(edge).score == expected
