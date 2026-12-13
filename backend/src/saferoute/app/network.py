"""ルートの計算に使う道路グラフ一式（RoadNetwork）を組み立てる。

API の起動時（api.py の lifespan）とコマンド（scripts/）は、どれもこのファイルの
load_network() で道路グラフを用意する。組み立ての処理をここ1か所にまとめておくと、
「API とスクリプトで違う状態のグラフを使ってしまう」ことがなくなる（Composition Root）。

組み立ての順番:

    OSM の道路グラフ（キャッシュ）─▶ 事故件数を書き込む（DB）─▶ リスクスコアを書き込む
                                                              ─▶ 最寄りの交差点の索引

事故件数はスコアの材料（AccidentFactor・交差点の負担）なので、必ずスコアより先に書き込む。
順番を逆にしてもエラーにはならず、事故がルートに反映されないだけなので気づきにくい。
"""

from dataclasses import dataclass

import networkx as nx

from saferoute.core.area import TargetArea
from saferoute.core.routing import NodeIndex
from saferoute.core.scoring import score_graph
from saferoute.infra.accident_store import attach_accidents
from saferoute.infra.fetch import load_area, load_graph


@dataclass(frozen=True)
class RoadNetwork:
    """ルートの計算に使うもの一式（サーバーの起動時に1回だけ作り、使い回す）。"""

    graph: nx.MultiDiGraph  # スコア付与済みの道路グラフ
    area: TargetArea  # 地点を受け付ける範囲
    index: NodeIndex  # 最寄りの交差点を探すための下準備

    # @classmethod は Ruby の def self.build に相当。graph から index を作る手間をまとめる。
    @classmethod
    def build(cls, graph: nx.MultiDiGraph, area: TargetArea) -> "RoadNetwork":
        return cls(graph=graph, area=area, index=NodeIndex(graph))


def prepare_graph(graph: nx.MultiDiGraph, *, with_accidents: bool = True) -> nx.MultiDiGraph:
    """読み込んだ道路グラフに、事故件数 → リスクスコアの順で書き込んで返す（グラフ自体を変更する）。

    with_accidents=False なら事故を考慮しない（ステップ1の分析を再現する比較用）。
    DB が動いていないときも、attach_accidents が警告を出して事故なしで続ける。

    引数の `*` は「ここから後ろはキーワードでしか渡せない」という印
    （Ruby のキーワード引数 with_accidents: true と同じく、呼び出し側で名前が必須になる）。
    """
    if with_accidents:
        attach_accidents(graph)
    return score_graph(graph)


def load_network(*, with_accidents: bool = True) -> RoadNetwork:
    """道路グラフ・県境を読み込み、事故とスコアを書き込んだ RoadNetwork を返す（数秒かかる）。"""
    return RoadNetwork.build(
        prepare_graph(load_graph(), with_accidents=with_accidents), load_area()
    )
