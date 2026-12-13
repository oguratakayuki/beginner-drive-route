"""練習シーンの候補地を経由地として、ルートに組み込む（設計書 step3 §6.3）。

    出発地 O ─▶ 経由地 P1 ─▶ 経由地 P2 ─▶ 到着地 D

[手順]
  ① シーン（コンビニに駐車・方向転換）ごとに、候補地を DB から集める（find_candidates）
       直線距離で d(O,P) + d(P,D) が小さい順に K 件（寄り道が小さそうなもの）
  ② 各候補の「組み合わせ × 立ち寄る順番」をすべて試し、総コストが最小のものを選ぶ（best_order）
       シーンが2つ・K=5 なら 5 × 5 × 2通り = 50通り
  ③ 選んだ順に、区間ごとのルートをつなぐ（choose_waypoints）

[速くするための工夫]
区間（O→P、P→Q、Q→D）ごとに探索すると、50通り × 3区間で150回の探索になる。そこで:
  - 出発地 O から1回探索すれば、全候補までのコスト（O→P）がまとめて分かる
  - 到着地 D から「矢印を逆向きにしたグラフ」で1回探索すれば、全候補から D まで（P→D）が分かる
  - 候補どうし（P→Q）は、シーンが2つ以上のときだけ各候補から探索する
組み合わせの計算では、これらの表を引くだけにする。
探索は「遠回りの予算」までで打ち切る（cutoff）。予算を超える区間は、どうせ採用されないため。
県全域の端から端まででも、1回の探索は約0.8秒。

数学的には「経由地つき最短経路」で、巡回セールスマン問題の小さな版（設計書 §6.3）。
"""

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import permutations, product

import networkx as nx
from sqlalchemy import text
from sqlalchemy.orm import Session

from saferoute.routing import NodeIndex, Route, cost_function, route_from_nodes

# 練習シーンの種類と、画面に出す名前（spots.py の kind と同じ）
SCENES = {
    "convenience": "コンビニに駐車",
    "turnaround": "駐車場で方向転換",
}

# シーンごとに試す候補の数（設計書 §6.3 の K）
CANDIDATES_PER_SCENE = 5
# 候補地から最寄りの交差点までの距離の上限（m）。経由地は最寄りの交差点で表すので、
# 遠いと「寄ったつもりで寄れていない」ルートになる
MAX_SPOT_TO_NODE_M = 200.0
# 遠回りの予算：経由地なしのコストの (1 + この値) 倍 ＋ MIN_EXTRA_COST_M まで。
# 短いルートでは倍にしても数百 m しかないので、最低でも 3km 分の寄り道は認める
MAX_DETOUR_RATIO = 1.0
MIN_EXTRA_COST_M = 3000.0

# 直線距離で近い順に並べる SQL。::geography でメートル単位の距離にする（機能12 と同じ）。
# 同じ交差点に寄る候補が重なることがあるので、K の3倍を取ってから重複を除く
_NEARBY_SQL = """
SELECT id, name, area_m2, ST_Y(geom) AS lat, ST_X(geom) AS lon
FROM practice_spots
WHERE kind = :kind
ORDER BY ST_Distance(geom::geography, ST_SetSRID(ST_MakePoint(:o_lon, :o_lat), 4326)::geography)
       + ST_Distance(geom::geography, ST_SetSRID(ST_MakePoint(:d_lon, :d_lat), 4326)::geography)
LIMIT :limit
"""


@dataclass(frozen=True)
class Candidate:
    """経由地の候補1か所。"""

    spot_id: int  # practice_spots の ID
    kind: str
    name: str | None
    lat: float
    lon: float
    area_m2: float | None
    node: int  # 寄るときに通る交差点（候補地の最寄り）


@dataclass(frozen=True)
class WaypointRoute:
    """経由地を通るルートと、立ち寄る順の経由地。"""

    route: Route
    stops: list[Candidate]
    cost: float  # 総コスト（経由地のないルートと同じく、距離 × (1 + α × リスク) ＋ 交差点の負担）


def find_candidates(
    session: Session,
    index: NodeIndex,
    kind: str,
    origin: tuple[float, float],
    destination: tuple[float, float],
    limit: int = CANDIDATES_PER_SCENE,
) -> list[Candidate]:
    """シーン1つ分の候補を、寄り道が小さそうな順に最大 limit 件返す。"""
    rows = session.execute(
        text(_NEARBY_SQL),
        {
            "kind": kind,
            "o_lat": origin[0],
            "o_lon": origin[1],
            "d_lat": destination[0],
            "d_lon": destination[1],
            "limit": limit * 3,
        },
    )
    candidates: list[Candidate] = []
    used_nodes: set[int] = set()  # set は重複しない集合（Ruby の Set）
    for row in rows:
        nearest = index.nearest(row.lat, row.lon)
        if nearest.distance_m > MAX_SPOT_TO_NODE_M or nearest.node in used_nodes:
            continue
        used_nodes.add(nearest.node)
        candidates.append(
            Candidate(row.id, kind, row.name, row.lat, row.lon, row.area_m2, nearest.node)
        )
        if len(candidates) == limit:
            break
    return candidates


# ===========================================================================
# 組み合わせの選択（純粋関数。テストでは leg_cost を手で与える）
# ===========================================================================

# 型の別名：(区間の始点, 終点) → コスト。届かなければ math.inf（無限大）を返す
LegCost = Callable[[int, int], float]


def best_order(
    origin: int,
    destination: int,
    groups: Sequence[Sequence[Candidate]],
    leg_cost: LegCost,
) -> tuple[list[Candidate], float] | None:
    """各グループ（シーン）から1つずつ選び、立ち寄る順番も含めて総コストが最小の組を返す。

    戻り値は (立ち寄る順の経由地, 総コスト)。どの組み合わせも届かなければ None。
    """
    best: tuple[list[Candidate], float] | None = None
    # product(*groups) は「各グループから1つずつ選ぶ」すべての組み合わせ
    #   （Ruby の groups[0].product(*groups[1..])）
    # permutations(組) はその並べ方すべて（Ruby の combo.permutation）
    for combo in product(*groups):
        for stops in permutations(combo):
            path = [origin, *(c.node for c in stops), destination]
            total = sum(leg_cost(a, b) for a, b in zip(path[:-1], path[1:], strict=True))
            if total < math.inf and (best is None or total < best[1]):
                best = (list(stops), total)
    return best


def _reachable(graph: nx.MultiDiGraph, source: int, cutoff: float, weight) -> dict[int, float]:
    """1つの始点から、cutoff 以内で届く全ノードまでの最小コスト（ダイクストラ法）。"""
    if cutoff < 0:
        return {}
    return nx.single_source_dijkstra_path_length(graph, source, cutoff=cutoff, weight=weight)


def choose_waypoints(
    graph: nx.MultiDiGraph,
    origin: int,
    destination: int,
    groups: Sequence[Sequence[Candidate]],
    alpha: float,
) -> WaypointRoute | None:
    """候補の中から経由地を選び、それを通るルートを作る。予算内で寄れなければ None。"""
    weight = cost_function(alpha)
    direct = nx.shortest_path_length(graph, origin, destination, weight=weight)
    budget = max(direct * (1 + MAX_DETOUR_RATIO), direct + MIN_EXTRA_COST_M)

    # ① 出発地から全候補まで：出発地から1回だけ探索する
    from_origin = _reachable(graph, origin, budget, weight)
    # ② 全候補から到着地まで：矢印を逆向きにしたグラフで、到着地から1回だけ探索する。
    #    graph.reverse(copy=False) はコピーを作らない「逆向きに見せる」ビュー（メモリを使わない）
    to_destination = _reachable(graph.reverse(copy=False), destination, budget, weight)

    # 寄り道だけで予算を超える候補は、組み合わせを試す前に外す
    def detour(c: Candidate) -> float:
        return from_origin.get(c.node, math.inf) + to_destination.get(c.node, math.inf)

    groups = [[c for c in group if detour(c) <= budget] for group in groups]
    if any(not group for group in groups):
        return None

    # ③ 候補どうし（シーンが2つ以上のときだけ要る）：各候補から探索する。
    #    P → Q と進むなら、残りの予算は「予算 − (O → P) − (Q → D の最小)」なので、そこで打ち切る
    between: dict[int, dict[int, float]] = {}
    if len(groups) > 1:
        for i, group in enumerate(groups):
            others = [c for j, g in enumerate(groups) if j != i for c in g]
            rest = min(to_destination[c.node] for c in others)
            for c in group:
                remaining = budget - from_origin[c.node] - rest
                between[c.node] = _reachable(graph, c.node, remaining, weight)

    def leg_cost(a: int, b: int) -> float:
        if a == origin:
            return from_origin.get(b, math.inf)
        if b == destination:
            return to_destination.get(a, math.inf)
        return between.get(a, {}).get(b, math.inf)

    chosen = best_order(origin, destination, groups, leg_cost)
    if chosen is None or chosen[1] > budget:
        return None
    stops, total = chosen

    # 選んだ順に区間ごとの経路を探してつなぐ。つなぎ目のノードは前の区間の終点と重なるので、
    # 2区間目からは先頭を除く（[1:]）
    points = [origin, *(c.node for c in stops), destination]
    nodes: list[int] = [origin]
    for a, b in zip(points[:-1], points[1:], strict=True):
        nodes += nx.shortest_path(graph, a, b, weight=weight)[1:]
    return WaypointRoute(route=route_from_nodes(graph, nodes, alpha), stops=stops, cost=total)
