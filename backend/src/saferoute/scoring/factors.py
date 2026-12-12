"""リスク要因（Factor）の定義。

1つの Factor は「道路区間（エッジ）の属性を見て、0〜1 のスコアと理由文を返す」
だけの小さなクラスにする。新しい観点（街灯なし・浸水想定区域など）を
加えるときは、ここに Factor を1つ追加し、score.py の DEFAULT_FACTORS に並べればよい。

このファイルの構成:
  1. OSM タグの読み取り（文字列・リスト・欠損のゆれを吸収する）
  2. Factor の共通インターフェース
  3. 各 Factor の実装
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass

# Any は「どんな型でもよい」を表す型ヒント。OSM のタグ値は文字列・リスト・None など
# 何が来るか分からないので Any にしている。
from typing import Any

# ---------------------------------------------------------------------------
# 1. OSM タグの読み取り
# ---------------------------------------------------------------------------
# OSMnx のエッジ属性は、OSM の複数の way を1区間にまとめた場合に
# ['tertiary', 'residential'] のようなリストになる。また GraphML から
# 読み込むと数値も文字列（'2'）のまま入っている。
# Factor 側でこれを毎回気にしなくて済むよう、読み取り関数をここにまとめる。


def as_list(value: Any) -> list[Any]:
    """タグ値を常にリストとして扱えるようにする（欠損なら空リスト）。

    例: None → [], 'tertiary' → ['tertiary'], ['a', 'b'] → ['a', 'b']
    Ruby の Array(value) とほぼ同じ役割（ただし Array(nil) と同じく None は [] になる）。
    """
    # None は Ruby の nil。None との比較は `== None` ではなく `is None` と書くのが慣習。
    if value is None:
        return []
    # isinstance(x, list) は Ruby の x.is_a?(Array)。
    if isinstance(value, list):
        return value
    return [value]


# `int | None` は「int か None のどちらか」という型（Ruby/RBS の Integer?）。
def parse_lanes(value: Any) -> int | None:
    """lanes タグを整数にする。複数値なら最大値（＝安全側に倒す）を採用する。

    例: '4' → 4, ['3', '4'] → 4, '2;3' → None（解釈できない）, None → None
    """
    numbers = []
    for item in as_list(value):
        # try / except は Ruby の begin / rescue。
        # int('2.0') はエラーになるので、一度 float にしてから int にしている。
        try:
            numbers.append(int(float(item)))
        except (TypeError, ValueError):
            continue  # '2;3' のような解釈できない値は無視する（Ruby の next）
    # `A if 条件 else B` は Python の三項演算子（Ruby の `条件 ? A : B`）。
    # 【Ruby との違いに注意】Python では空リスト [] は「偽」として扱われる（Ruby では [] も真）。
    # なので `if numbers` は「numbers が空でなければ」という意味になる（Ruby の numbers.any?）。
    return max(numbers) if numbers else None


# dict[str, Any] は「キーが文字列、値は何でもよい辞書」。辞書（dict）は Ruby の Hash。
def is_oneway(edge: dict[str, Any]) -> bool:
    """一方通行かどうか。GraphML 読み込み後は bool だが、念のため文字列も受け付ける。"""
    # edge.get("oneway", False) は「キーがあればその値、なければ False」。
    # Ruby の edge.fetch("oneway", false) に相当（edge["oneway"] だとキーがないとき例外になる）。
    value = edge.get("oneway", False)
    if isinstance(value, str):
        # `x in (a, b, c)` は Ruby の [a, b, c].include?(x)。
        return value.lower() in ("true", "yes", "1")
    # bool(x) は真偽値への変換（Ruby の !!x に近いが、上の「空は偽」のルールに従う）。
    return bool(value)


def base_highway(highway: str) -> str:
    """'trunk_link' のような接続路（ランプ）を本線と同じ種別として扱う。

    removesuffix は末尾が一致したときだけ取り除く（Ruby の delete_suffix）。
    例: 'trunk_link' → 'trunk', 'tertiary' → 'tertiary'
    """
    return highway.removesuffix("_link")


# 車線数が欠損しているときに使う、道路種別ごとの「典型的な片側車線数」。
# 福岡市中央区の実データ（対面通行で lanes が入っている区間）の傾向から決めた仮説値:
#   trunk/primary は合計4車線、secondary/tertiary は合計2車線が大半だった。
# 「合計」ではなく「片側」で持つのは、上下線が分かれた幹線道路（一方通行2本で表現される）
# にも同じ表を使えるようにするため。
# 生活道路は 1 車線か 2 車線かを種別だけでは判断できないため推定しない。
TYPICAL_LANES_PER_DIRECTION: dict[str, int] = {
    "trunk": 2,
    "primary": 2,
    "secondary": 1,
    "tertiary": 1,
}


@dataclass(frozen=True)
class LaneInfo:
    """車線数の情報。

    total:         道路全体の車線数（対面通行なら両方向の合計）
    per_direction: 進行方向側の車線数
    estimated:     タグではなく道路種別から推定した値かどうか
    """

    total: int
    per_direction: int
    estimated: bool


def read_lanes(edge: dict[str, Any]) -> LaneInfo | None:
    """エッジの車線数を返す。タグが無ければ道路種別から推定し、推定不能なら None。

    OSM の lanes は「対面通行なら両方向の合計、一方通行ならその方向の数」を表す。
    """
    oneway = is_oneway(edge)

    lanes = parse_lanes(edge.get("lanes"))
    if lanes is not None:
        # `//` は「切り捨ての割り算」（Ruby の整数同士の / と同じ）。
        # Python の `/` は整数同士でも小数を返す（4 / 2 = 2.0）ので、整数が欲しいときは // を使う。
        per_direction = lanes if oneway else lanes // 2
        return LaneInfo(total=lanes, per_direction=per_direction, estimated=False)

    # ↓ これは「リスト内包表記」。[式 for 変数 in 元のリスト if 条件] の形で、
    #   Ruby で書くと次と同じ:
    #     as_list(edge["highway"])
    #       .select { |hw| TYPICAL_LANES_PER_DIRECTION.key?(base_highway(hw)) }
    #       .map    { |hw| TYPICAL_LANES_PER_DIRECTION[base_highway(hw)] }
    #   `キー in 辞書` は Ruby の hash.key?(キー)。
    estimates = [
        TYPICAL_LANES_PER_DIRECTION[base_highway(hw)]
        for hw in as_list(edge.get("highway"))
        if base_highway(hw) in TYPICAL_LANES_PER_DIRECTION
    ]
    # `not estimates` は「estimates が空なら」（空リストは偽。Ruby の estimates.empty?）。
    if not estimates:
        return None
    per_direction = max(estimates)
    total = per_direction if oneway else per_direction * 2
    return LaneInfo(total=total, per_direction=per_direction, estimated=True)


# ---------------------------------------------------------------------------
# 2. Factor の共通インターフェース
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
# 3. 各 Factor の実装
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

# 理由文に出す日本語名（日本の OSM での一般的な対応）。
ROAD_CLASS_LABEL: dict[str, str] = {
    "trunk": "国道などの幹線道路",
    "primary": "主要地方道",
    "secondary": "県道",
    "tertiary": "主な市道",
    "residential": "生活道路",
    "unclassified": "その他の市道",
    "living_street": "生活道路",
}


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
        score = edge.get("accident_score", 0.0)
        if score <= 0:
            return NO_RISK
        return FactorResult(score, f"この区間の事故 {edge['accident_count']}件")
