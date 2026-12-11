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
from typing import Any

# ---------------------------------------------------------------------------
# 1. OSM タグの読み取り
# ---------------------------------------------------------------------------
# OSMnx のエッジ属性は、OSM の複数の way を1区間にまとめた場合に
# ['tertiary', 'residential'] のようなリストになる。また GraphML から
# 読み込むと数値も文字列（'2'）のまま入っている。
# Factor 側でこれを毎回気にしなくて済むよう、読み取り関数をここにまとめる。


def as_list(value: Any) -> list[Any]:
    """タグ値を常にリストとして扱えるようにする（欠損なら空リスト）。"""
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def parse_lanes(value: Any) -> int | None:
    """lanes タグを整数にする。複数値なら最大値（＝安全側に倒す）を採用する。"""
    numbers = []
    for item in as_list(value):
        try:
            numbers.append(int(float(item)))
        except (TypeError, ValueError):
            continue  # '2;3' のような解釈できない値は無視する
    return max(numbers) if numbers else None


def is_oneway(edge: dict[str, Any]) -> bool:
    """一方通行かどうか。GraphML 読み込み後は bool だが、念のため文字列も受け付ける。"""
    value = edge.get("oneway", False)
    if isinstance(value, str):
        return value.lower() in ("true", "yes", "1")
    return bool(value)


def base_highway(highway: str) -> str:
    """'trunk_link' のような接続路（ランプ）を本線と同じ種別として扱う。"""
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
        per_direction = lanes if oneway else lanes // 2
        return LaneInfo(total=lanes, per_direction=per_direction, estimated=False)

    estimates = [
        TYPICAL_LANES_PER_DIRECTION[base_highway(hw)]
        for hw in as_list(edge.get("highway"))
        if base_highway(hw) in TYPICAL_LANES_PER_DIRECTION
    ]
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
    reason: str | None = None


NO_RISK = FactorResult(score=0.0)


class RiskFactor(ABC):
    """リスク要因の基底クラス。

    weight は「この要因をリスク全体にどれだけ効かせるか」。
    最終的なリスクは score.py で Σ weight × score として合算する。
    """

    def __init__(self, weight: float) -> None:
        self.weight = weight

    @abstractmethod
    def evaluate(self, edge: dict[str, Any]) -> FactorResult:
        """エッジの属性辞書を受け取り、判定結果を返す。"""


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

        def risk_of(hw: str) -> float:
            return ROAD_CLASS_RISK.get(base_highway(hw), UNKNOWN_ROAD_CLASS_RISK)

        worst = max(highways, key=risk_of)
        label = ROAD_CLASS_LABEL.get(base_highway(worst), "その他の道路")
        return FactorResult(risk_of(worst), f"{label}({worst})")


class MultiLaneFactor(RiskFactor):
    """片側の車線数が多いほど高い。車線変更や右折レーンへの移動が必要になるため。

    片側1車線 → 0, 片側2車線 → 0.5, 片側3車線以上 → 1.0
    """

    def evaluate(self, edge: dict[str, Any]) -> FactorResult:
        lanes = read_lanes(edge)
        if lanes is None:
            return NO_RISK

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
        if lanes is None or is_oneway(edge) or lanes.total > 1:
            return NO_RISK
        return FactorResult(1.0, "対面通行で1車線（すれ違い注意）")
