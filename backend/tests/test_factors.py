"""Factor（リスク要因）とタグ読み取り関数のテスト。

[このファイルが担保すること]
OSM のタグは「文字列」「リスト」「欠損」のどれにもなりうる。そのゆれを吸収する読み取り関数と、
それを使う3つの Factor が、どの形のデータを受け取っても設計どおりのスコアを返すこと。
ここが崩れると、リスクスコア → ルート選択 → 地図の色分けまで、すべての結果がずれる。

[テストデータ]
エッジは OSMnx の属性辞書を模した dict で表す。実データと同じく、
lanes は文字列（"4"）、highway はリストになりうる形で書いている。

pytest の書き方は tests/README.md（RSpec との対応表）を参照。
"""

import pytest

from saferoute.scoring.factors import (
    AccidentFactor,
    MultiLaneFactor,
    NarrowRoadFactor,
    RoadClassFactor,
    parse_lanes,
    read_lanes,
)

# ===========================================================================
# タグ読み取り（parse_lanes / read_lanes）
# ===========================================================================


# parametrize：下の表の1行ごとに test_parse_lanes が1回ずつ実行される（この関数だけで4件のテスト）。
# RSpec で書くと次のようなイメージ:
#   [["2", 2], [["3", "4"], 4], ...].each do |value, expected|
#     it { expect(parse_lanes(value)).to eq(expected) }
#   end
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2", 2),  # 基本形：GraphML から読むと数値も文字列で入っている
        (["3", "4"], 4),  # 複数の way をまとめた区間：最大値を採用（リスクを低く見積もらない）
        (None, None),  # タグなし（実データの66%）：None のまま返し、推定は read_lanes に任せる
        ("2;3", None),  # OSM で時々ある解釈できない書き方：例外にせず欠損扱いにする
    ],
)
def test_parse_lanes(value, expected):
    """lanes タグの値を、どんな形で来ても整数か None に正規化できること。

    担保すること: 想定外の値（'2;3' など）が来てもプログラムが止まらないこと。
    """
    assert parse_lanes(value) == expected


def test_read_lanes_uses_tag_when_present():
    """タグがあれば推定せずにタグの値を使い、対面通行なら 2 で割って片側の車線数にすること。

    OSM の lanes は対面通行だと「両方向の合計」なので、合計4車線 → 片側2車線。
    estimated=False（推定ではない）であることも確かめ、理由文に「（推定）」が付かないことを担保する。
    """
    lanes = read_lanes({"highway": "primary", "lanes": "4", "oneway": False})
    # タプルにまとめて比較すると、3つの値を1行で確かめられる
    # （Ruby の expect([a, b, c]).to eq([4, 2, false]) と同じ）。
    assert (lanes.total, lanes.per_direction, lanes.estimated) == (4, 2, False)


def test_read_lanes_oneway_tag_is_per_direction():
    """一方通行では lanes がそのまま片側の車線数になること（2 で割らない）。

    OSM の仕様で、一方通行の lanes は「その方向の車線数」を表すため。
    """
    lanes = read_lanes({"highway": "primary", "lanes": "3", "oneway": True})
    assert (lanes.total, lanes.per_direction) == (3, 3)


def test_read_lanes_estimates_from_highway():
    """タグがないとき、道路種別から推定し、推定であることを記録すること。

    primary は実データで合計4車線が大半 → 片側2車線と推定する。
    estimated=True によって、画面の理由文に「（推定）」が付く（根拠の透明性）。
    """
    lanes = read_lanes({"highway": "primary", "oneway": False})
    assert (lanes.total, lanes.per_direction, lanes.estimated) == (4, 2, True)


def test_read_lanes_estimate_for_divided_road():
    """上下線が分かれた幹線道路（一方通行2本で表現される）でも、正しく推定できること。

    【回帰テスト】最初の実装では推定表を「合計車線数」で持っていたため、
    一方通行の trunk が「片側4車線（推定）」と過大に判定されるバグがあった。
    推定表を「片側の車線数」に直したことで、片側2車線と判定されることを担保する。
    """
    lanes = read_lanes({"highway": "trunk", "oneway": True})
    assert (lanes.total, lanes.per_direction) == (2, 2)


def test_read_lanes_does_not_guess_residential():
    """生活道路は、タグがなければ推定しない（None を返す）こと。

    生活道路が1車線か2車線かは種別だけでは判断できないため。
    ここで推定してしまうと、NarrowRoadFactor（狭い道）が根拠なく発動してしまう。
    """
    # `is None` で「None そのものか」を確かめている（Ruby の be_nil）。
    assert read_lanes({"highway": "residential"}) is None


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
