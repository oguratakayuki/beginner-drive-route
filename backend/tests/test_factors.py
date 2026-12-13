"""Factor（リスク要因）のテスト。

[このファイルが担保すること]
OSM のタグは「文字列」「リスト」「欠損」のどれにもなりうる。どの形のデータを受け取っても、
各 Factor が設計どおりのスコアを返すこと（読み取り関数そのものは tests/test_roads.py）。
ここが崩れると、リスクスコア → ルート選択 → 地図の色分けまで、すべての結果がずれる。

[テストデータ]
エッジは OSMnx の属性辞書を模した dict で表す。実データと同じく、
lanes は文字列（"4"）、highway はリストになりうる形で書いている。

pytest の書き方は tests/README.md（RSpec との対応表）を参照。
"""

import pytest

from saferoute.core.scoring.factors import (
    AccidentFactor,
    MultiLaneFactor,
    NarrowRoadFactor,
    RoadClassFactor,
)

# ===========================================================================
# RoadClassFactor（道路種別）
# ===========================================================================


@pytest.mark.parametrize(
    ("highway", "expected"),
    [
        ("trunk", 1.0),
        ("trunk_link", 1.0),  # ランプ（接続路）は本線と同じ扱い
        ("primary", 0.8),
        ("tertiary", 0.2),
        ("residential", 0.3),  # 生活道路を 0 にしない（すれ違い・歩行者のリスク）
        (["tertiary", "residential"], 0.3),  # 種別が混在する区間はリスクが高い方を採用
        ("service", 0.3),  # 表にない種別は生活道路と同等（例外にしない）
    ],
)
def test_road_class_score(highway, expected):
    """道路種別ごとのリスク値が設計書の表どおりであること、理由文が必ず付くこと。

    担保すること: 設計書 §4.1 の値とコードの値が一致していること
    （値を変えるときは、このテストと設計書を一緒に直す）。
    """
    result = RoadClassFactor(weight=1.0).evaluate({"highway": highway})
    assert result.score == expected
    # 理由文が空でないこと（空文字や None は偽になるので、assert だけで確かめられる）。
    assert result.reason


# ===========================================================================
# MultiLaneFactor（車線の多さ）
# ===========================================================================


@pytest.mark.parametrize(
    ("edge", "expected"),
    [
        ({"highway": "tertiary", "lanes": "2", "oneway": False}, 0.0),  # 片側1車線 → 0
        ({"highway": "primary", "lanes": "4", "oneway": False}, 0.5),  # 片側2車線 → 0.5
        ({"highway": "trunk", "lanes": "6", "oneway": False}, 1.0),  # 片側3車線 → 1.0（上限）
        ({"highway": "primary", "lanes": "2", "oneway": True}, 0.5),  # 一方通行2車線 = 片側2車線
        ({"highway": "residential", "oneway": False}, 0.0),  # 車線数不明・推定不能 → 0
    ],
)
def test_multi_lane_score(edge, expected):
    """片側の車線数に応じたスコア（1→0, 2→0.5, 3以上→1.0）になること。

    対面通行と一方通行で lanes の意味が違う点を、同じ「片側2車線」の2パターンで確かめている。
    """
    assert MultiLaneFactor(weight=1.0).evaluate(edge).score == expected


def test_multi_lane_reason_marks_estimate():
    """推定した車線数を使ったときは、理由文に「（推定）」が付くこと。

    担保すること: 画面に出る理由が、タグの事実なのか推定なのかを利用者が区別できること。
    """
    result = MultiLaneFactor(weight=1.0).evaluate({"highway": "primary", "oneway": False})
    assert result.reason == "片側2車線（推定）"


# ===========================================================================
# NarrowRoadFactor（狭い道）
# ===========================================================================


@pytest.mark.parametrize(
    ("edge", "expected"),
    [
        ({"highway": "residential", "lanes": "1", "oneway": False}, 1.0),  # 対面1車線 → 該当
        ({"highway": "residential", "lanes": "1", "oneway": True}, 0.0),  # 一方通行はすれ違いなし
        ({"highway": "residential", "lanes": "2", "oneway": False}, 0.0),  # 2車線ならすれ違える
        ({"highway": "residential", "oneway": False}, 0.0),  # 車線数不明は判定しない
    ],
)
def test_narrow_road_score(edge, expected):
    """「対面通行なのに合計1車線」のときだけ該当すること。

    担保すること: 根拠のない判定をしないこと（車線数が不明な生活道路は「狭い」と決めつけない）。
    """
    assert NarrowRoadFactor(weight=1.0).evaluate(edge).score == expected


# ===========================================================================
# AccidentFactor（事故の多い区間）
# ===========================================================================


def test_accident_factor_uses_smoothed_score():
    """accident_risk.py が書き込んだスコアをそのまま使い、件数を理由文に出すこと。"""
    result = AccidentFactor(weight=1.0).evaluate({"accident_score": 0.4, "accident_count": 3})

    assert result.score == 0.4
    assert result.reason == "この区間の事故 3件"


@pytest.mark.parametrize(
    "edge",
    [
        {},  # 事故データを読み込んでいない（テストのグラフや DB なしで起動したとき）
        {"accident_score": 0.0, "accident_count": 1},  # 長い区間で1件 → 平均以下
    ],
)
def test_accident_factor_without_score_is_no_risk(edge):
    """スコアがない・0 のときは当てはまらない扱いにすること（理由文も出さない）。"""
    assert AccidentFactor(weight=1.0).evaluate(edge).reason is None
