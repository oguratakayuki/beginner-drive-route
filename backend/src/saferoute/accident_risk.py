"""交差点・道路区間ごとの事故件数を平滑化し、グラフに書き込む（設計書 step3 §5.2 ③・§5.3）。

[なぜ平滑化するか]
1つの交差点の事故は7年で0〜数件。たまたま1件あっただけの交差点を「危険」と決めつけると、
ルートが偶然に振り回される。そこで「全体の傾向」と「その場所の記録」を、記録の多さに応じて
混ぜ合わせた値（経験ベイズ推定）を使う。

[計算のしかた（ポアソン・ガンマモデル）]
  場所 i の事故件数 n_i は、その場所の「事故の起こりやすさ」λ_i に比例して起こる（ポアソン分布）。
  λ_i は場所ごとにばらつき、そのばらつきをガンマ分布（形 a、率 b）で表す。
    1. 全体の件数の平均と分散から a, b を求める（積率法。fit_gamma_prior）
    2. 場所 i の推定値 = (n_i + a) / (E_i + b)            （posterior_rate）
         E_i は「機会の量」。交差点は 1、道路区間は長さ（m）。
         記録（n_i, E_i）が少ないほど、全体の平均 a / b に近づく。
    3. 全体の平均との比（相対リスク）を対数で 0〜1 に直す（relative_risk_score）
  県全域では、交差点で1件 → 相対リスク約2.4、3件 → 約7、10件 → 約22 になった。

[限界]
交通量のデータがないので、交通量の多い道ほど件数が多く出る（1台あたりの危険度ではない）。
"""

import logging
import math
from collections.abc import Iterable
from dataclasses import dataclass

import networkx as nx
from sqlalchemy import text
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.orm import Session

from saferoute.db import make_engine
from saferoute.road_store import undirected_edges
from saferoute.roads import EdgeAttr, GraphAttr, NodeAttr

# logging は Ruby の Logger に当たる。モジュールごとに名前付きのロガーを作るのが慣習。
logger = logging.getLogger(__name__)

# 相対リスクがこの値で、スコアが 1.0 になる。対数で 0〜1 に直すので、
#   相対リスク 1（平均と同じ）→ 0、約5.5 → 0.5、30 以上 → 1.0
# 県全域では、交差点の 99.9% が相対リスク約34 以下だった。
RELATIVE_RISK_FOR_MAX_SCORE = 30.0

# 平滑化の前提（ガンマ分布の形）を求めるときに使う交差点の条件。
# 行き止まり（接続する道路が1本）には交差点の事故がほぼ割り当たらないので、
# 含めると平均が下がりすぎる。3方向以上に分かれる地点だけで求める。
MIN_STREETS_FOR_PRIOR = 3


@dataclass(frozen=True)
class GammaPrior:
    """事故の起こりやすさのばらつき（ガンマ分布）。平均は shape / rate。"""

    shape: float  # a
    rate: float  # b

    @property  # メソッドを属性のように読めるようにする（prior.mean）。Ruby の attr_reader に近い
    def mean(self) -> float:
        return self.shape / self.rate


def fit_gamma_prior(counts: Iterable[int], exposures: Iterable[float]) -> GammaPrior:
    """全体の件数から、ガンマ分布の形 a と率 b を積率法で求める。

    件数 n_i、機会の量 E_i として、
      平均 m = Σn / ΣE
      ばらつき v = Σ[(n_i - m E_i)² - m E_i] / ΣE_i²   （ポアソン分布のぶんの揺れを差し引く）
      b = m / v、a = m × b
    v が 0 以下（場所ごとの差がポアソンの揺れより小さい）なら、差はないとみなし、
    すべての場所を平均 m にする（a, b を非常に大きくする）。
    """
    # zip で2つの列を組にしてリストにする（ジェネレータを2回読むため、先に list にする）
    pairs = list(zip(counts, exposures, strict=True))
    total_count = sum(n for n, _ in pairs)
    total_exposure = sum(e for _, e in pairs)
    if total_count == 0 or total_exposure <= 0:
        raise ValueError("事故の件数か機会の量が 0 なので、平滑化の前提を求められません")
    mean = total_count / total_exposure
    spread = sum((n - mean * e) ** 2 - mean * e for n, e in pairs) / sum(e * e for _, e in pairs)
    if spread <= 0:
        return GammaPrior(shape=mean * 1e9, rate=1e9)
    rate = mean / spread
    return GammaPrior(shape=mean * rate, rate=rate)


def posterior_rate(count: int, exposure: float, prior: GammaPrior) -> float:
    """場所1つの事故の起こりやすさの推定値（記録が少ないほど全体の平均に近づく）。"""
    return (count + prior.shape) / (exposure + prior.rate)


def relative_risk_score(relative_risk: float) -> float:
    """相対リスク（全体の平均との比）を 0〜1 のスコアにする。平均以下は 0。"""
    if relative_risk <= 1:
        return 0.0
    return min(1.0, math.log(relative_risk) / math.log(RELATIVE_RISK_FOR_MAX_SCORE))


@dataclass(frozen=True)
class AccidentCounts:
    """DB から読み込んだ、交差点・道路区間ごとの事故件数（割り当てがあった場所だけ）。"""

    first_year: int
    last_year: int
    nodes: dict[int, int]  # {ノード ID: 件数}
    # {(u, v, key): 件数}。対面通行の道路は road_store と同じく u < v の向きの1本で持つ
    edges: dict[tuple[int, int, int], int]

    @property
    def period(self) -> str:
        """画面に出す期間（例: '2019〜2025年'）。"""
        return f"{self.first_year}〜{self.last_year}年"


def load_accident_counts(session: Session) -> AccidentCounts:
    """accident_assignments を集計して、場所ごとの件数を読み込む。"""
    first_year, last_year = session.execute(
        text("SELECT min(year), max(year) FROM accidents")
    ).one()
    nodes = session.execute(
        text(
            "SELECT node_id, count(*) FROM accident_assignments"
            " WHERE target = 'node' GROUP BY node_id"
        )
    )
    edges = session.execute(
        text(
            "SELECT u, v, key, count(*) FROM accident_assignments"
            " WHERE target = 'edge' GROUP BY u, v, key"
        )
    )
    return AccidentCounts(
        first_year=first_year,
        last_year=last_year,
        # 辞書内包表記（Ruby の rows.to_h { |id, n| [id, n] }）
        nodes={node_id: n for node_id, n in nodes},
        edges={(u, v, key): n for u, v, key, n in edges},
    )


def apply_accident_counts(graph: nx.MultiDiGraph, counts: AccidentCounts) -> nx.MultiDiGraph:
    """グラフのノードとエッジに、事故件数と平滑化したスコアを書き込む（グラフ自体を変更する）。

    書き込む属性:
      ノード: accident_count（件数）、accident_score（0〜1）
      エッジ: accident_count、accident_score（対面通行の往復2本には同じ値）
      グラフ: graph.graph["accident_period"]（例: '2019〜2025年'）
    """
    # --- 交差点 ---
    junctions = [
        n for n, d in graph.nodes(data=True) if d.get("street_count", 0) >= MIN_STREETS_FOR_PRIOR
    ]
    node_prior = fit_gamma_prior(
        (counts.nodes.get(n, 0) for n in junctions), (1.0 for _ in junctions)
    )
    for node, data in graph.nodes(data=True):
        count = counts.nodes.get(node, 0)
        relative_risk = posterior_rate(count, 1.0, node_prior) / node_prior.mean
        data[NodeAttr.ACCIDENT_COUNT] = count
        data[NodeAttr.ACCIDENT_SCORE] = relative_risk_score(relative_risk)

    # --- 道路区間（機会の量 = 長さ） ---
    # 1本にまとめた区間の (u, v, key, 長さ) の一覧。road_store と同じまとめ方にする
    segments = [(u, v, key, data["length"]) for u, v, key, data in undirected_edges(graph)]
    edge_prior = fit_gamma_prior(
        (counts.edges.get((u, v, key), 0) for u, v, key, _ in segments),
        (length for *_, length in segments),
    )
    for u, v, key, data in graph.edges(keys=True, data=True):
        # 逆向きのエッジ（v→u）は、まとめた側の (v, u, key) で件数を引く
        count = counts.edges.get((u, v, key), counts.edges.get((v, u, key), 0))
        relative_risk = posterior_rate(count, data["length"], edge_prior) / edge_prior.mean
        data[EdgeAttr.ACCIDENT_COUNT] = count
        data[EdgeAttr.ACCIDENT_SCORE] = relative_risk_score(relative_risk)

    graph.graph[GraphAttr.ACCIDENT_PERIOD] = counts.period
    return graph


def attach_accidents(graph: nx.MultiDiGraph) -> bool:
    """DB から事故件数を読み込み、グラフに書き込む。成功したら True。

    DB が起動していない・まだ取り込んでいないときは、警告を出して False を返す
    （事故データなしでも、道路の種別・車線数だけでルートは作れるようにするため）。
    """
    try:
        with Session(make_engine()) as session:
            counts = load_accident_counts(session)
    # OperationalError: DB に接続できない、ProgrammingError: テーブルがない
    except (OperationalError, ProgrammingError) as error:
        logger.warning("事故データを読み込めませんでした（事故を考慮しません）: %s", error)
        return False
    if counts.first_year is None or not (counts.nodes or counts.edges):
        logger.warning(
            "事故の割り当てがありません（scripts/assign_accidents.py を実行してください）"
        )
        return False
    apply_accident_counts(graph, counts)
    return True
