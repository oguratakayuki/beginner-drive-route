"""リスク要因（Factor）の定義。

1つの Factor は「道路区間（エッジ）の属性を見て、0〜1 のスコアと理由文を返す」
だけの小さなクラスにする。新しい観点（街灯なし・浸水想定区域など）を
加えるときは、ここに Factor を1つ追加し、score.py の DEFAULT_FACTORS に並べればよい。

OSM タグの読み取り（文字列・リスト・欠損のゆれの吸収）は、要注意ポイントなどとも共通なので
roads.py にある。

このファイルの構成:
  1. Factor の共通インターフェース
  2. 各 Factor の実装
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass

# Any は「どんな型でもよい」を表す型ヒント。OSM のタグ値は文字列・リスト・None など
# 何が来るか分からないので Any にしている。
from typing import Any

from saferoute.core.roads import (
    ROAD_CLASS_LABEL,
    EdgeAttr,
    as_list,
    base_highway,
    is_oneway,
    read_lanes,
)

# ---------------------------------------------------------------------------
# 1. Factor の共通インターフェース
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FactorResult:
    """Factor の判定結果。

    score:  0〜1。0 なら「このリスク要因は当てはまらない」。
    reason: 人が読める理由文。score が 0 のときは None。
    """

    score: float
    # `= None` はデフォルト値。FactorResult(0.0) のように reason を省略して作れる。
    reason: str | None = None


# 「当てはまらない」ことを表す共通の結果。frozen なので使い回しても安全。
NO_RISK = FactorResult(score=0.0)


# `class 子(親)` で継承する（Ruby の `class RiskFactor < ABC`）。
# ABC（Abstract Base Class）を継承し、@abstractmethod を付けたメソッドを持つクラスは、
# そのままではインスタンス化できない。子クラスで evaluate を実装し忘れると、
# 生成した時点でエラーになる
# （Ruby で raise NotImplementedError を書く慣習を、言語機能で強制するもの）。
class RiskFactor(ABC):
    """リスク要因の基底クラス。

    weight は「この要因をリスク全体にどれだけ効かせるか」。
    最終的なリスクは score.py で Σ weight × score として合算する。
    """

    # __init__ は Ruby の initialize。self.weight = ... は Ruby の @weight = ...。
    # Python には attr_reader のような宣言は不要で、外から factor.weight で読める。
    def __init__(self, weight: float) -> None:
        self.weight = weight

    @abstractmethod
    def evaluate(self, edge: dict[str, Any]) -> FactorResult:
        """エッジの属性辞書を受け取り、判定結果を返す。"""
        # 本体は docstring だけ。Python は「中身が空のメソッド」を書けないので、
        # docstring か `pass` / `...` を置く。


# ---------------------------------------------------------------------------
# 2. 各 Factor の実装
# ---------------------------------------------------------------------------

# 道路種別ごとのリスク値（設計書 §4.1）。値は仮説で、ルートを見ながら調整する。
# 生活道路を 0 にしないのは、狭い道での歩行者・対向車とのすれ違いがあるため。
ROAD_CLASS_RISK: dict[str, float] = {
    "trunk": 1.0,
    "primary": 0.8,
    "secondary": 0.5,
    "tertiary": 0.2,
    "residential": 0.3,
    "unclassified": 0.3,
    "living_street": 0.3,
}
# 表に無い種別（service など）は生活道路と同等とみなす。
UNKNOWN_ROAD_CLASS_RISK = 0.3


class RoadClassFactor(RiskFactor):
    """道路種別（highway タグ）によるリスク。スコアの主軸。

    複数の種別が混ざった区間は、最もリスクが高い種別を採用する。
    """

    def evaluate(self, edge: dict[str, Any]) -> FactorResult:
        highways = as_list(edge.get("highway"))
        if not highways:
            return FactorResult(UNKNOWN_ROAD_CLASS_RISK, "道路種別不明")

        # メソッドの中で関数を定義できる（内側の関数）。Ruby のラムダ ->(hw) { ... } に近い。
        def risk_of(hw: str) -> float:
            return ROAD_CLASS_RISK.get(base_highway(hw), UNKNOWN_ROAD_CLASS_RISK)

        # max(リスト, key=関数) は「関数の結果が最大になる要素」を返す（Ruby の max_by）。
        #   Ruby: highways.max_by { |hw| risk_of(hw) }
        worst = max(highways, key=risk_of)
        label = ROAD_CLASS_LABEL.get(base_highway(worst), "その他の道路")
        # f"..." は f-string。{式} の部分に値が埋め込まれる（Ruby の "#{label}(#{worst})"）。
        return FactorResult(risk_of(worst), f"{label}({worst})")


class MultiLaneFactor(RiskFactor):
    """片側の車線数が多いほど高い。車線変更や右折レーンへの移動が必要になるため。

    片側1車線 → 0, 片側2車線 → 0.5, 片側3車線以上 → 1.0
    """

    def evaluate(self, edge: dict[str, Any]) -> FactorResult:
        lanes = read_lanes(edge)
        if lanes is None:
            return NO_RISK

        # (片側車線数 - 1) / 2 を 0〜1 に収める。/ は小数の割り算（1 / 2 = 0.5）。
        score = min(1.0, max(0, lanes.per_direction - 1) / 2)
        if score == 0:
            return NO_RISK

        suffix = "（推定）" if lanes.estimated else ""
        return FactorResult(score, f"片側{lanes.per_direction}車線{suffix}")


class NarrowRoadFactor(RiskFactor):
    """対面通行なのに合計1車線しかない道。すれ違いで寄せる・待つ判断が必要になるため。

    車線数が分からない生活道路は判定しない（狭いかどうか根拠が無いため）。
    """

    def evaluate(self, edge: dict[str, Any]) -> FactorResult:
        lanes = read_lanes(edge)
        # `or` は左から順に評価し、真になった時点で止まる（Ruby の || と同じ短絡評価）。
        # lanes が None のときは lanes.total を読む前に止まるので、エラーにならない。
        if lanes is None or is_oneway(edge) or lanes.total > 1:
            return NO_RISK
        return FactorResult(1.0, "対面通行で1車線（すれ違い注意）")


class AccidentFactor(RiskFactor):
    """過去の交通事故が、道路の長さに比べて多い区間（ステップ3b）。

    スコアは accident_risk.apply_accident_counts が平滑化して書き込んだ accident_score。
    事故データを読み込んでいないグラフ（テストなど）では属性がないので、当てはまらない扱いにする。
    """

    def evaluate(self, edge: dict[str, Any]) -> FactorResult:
        score = edge.get(EdgeAttr.ACCIDENT_SCORE, 0.0)
        if score <= 0:
            return NO_RISK
        return FactorResult(score, f"この区間の事故 {edge[EdgeAttr.ACCIDENT_COUNT]}件")
