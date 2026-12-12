"""道路グラフの写しを DB に置き、事故を最寄りの交差点・道路区間に割り当てる。

設計書 step3 §5.2 の②に当たる。
  - ルート探索は今までどおりメモリのグラフで行う。DB の道路は「最寄り」を検索するための写し。
  - 交差点・交差点付近の事故 → 最寄りの交差点（road_nodes）
    それ以外（単路・カーブ・踏切など） → 最寄りの道路区間（road_edges）
  - 距離の上限（下の定数）を超えるものと、駐車場などの事故は割り当てない。距離は記録しておく。
"""

from collections.abc import Iterator
from itertools import batched
from typing import Any

import networkx as nx
from shapely.geometry import LineString
from sqlalchemy import bindparam, insert, text
from sqlalchemy.orm import Session

from saferoute.db import SRID, RoadEdge, RoadNode
from saferoute.scoring.factors import as_list

# 割り当てのルール（2019〜2025年の距離の分布を見て決めた。設計書 step3 §5.2）
#
# 交差点に割り当てる道路形状と、交差点（ノード）までの距離の上限（m）。コード表「道路形状」より:
#   01 交差点・31 環状交差点 … 30m（交差点の事故の 96.6% が入る）
#   07 交差点付近・37 環状交差点付近 … 60m（定義が「交差点の側端から30m以内」なので、
#                                     交差点の中心からはその分遠くなる。96.5% が入る）
# 上限を超えたものは道路区間に割り当てる。車道のネットワークにない細い道や駐車場の出入口との
# 交差点だと考えられ、実際に道路区間までの距離の中央値は約3m だった。
NODE_MAX_DISTANCE_M = {"01": 30.0, "31": 30.0, "07": 60.0, "37": 60.0}
# 道路区間までの距離の上限（m）。単路の事故の 99% が 27m 以内だった
EDGE_MAX_DISTANCE_M = 30.0
# 割り当てない道路形状。00 一般交通の場所（駐車場・空き地など）は道路の危険度とは別のもの
EXCLUDED_ROAD_SHAPES = ("00",)

# 1回の INSERT にまとめる件数（1件あたり4〜6個の値なので、65,535 個の上限に十分収まる）
BATCH_SIZE = 10_000

# 最寄りの候補をいくつ取ってから、メートルで測り直すか（下の SQL の説明を参照）
CANDIDATES = 5


def undirected_edges(graph: nx.MultiDiGraph) -> Iterator[tuple[int, int, int, dict[str, Any]]]:
    """向きを区別しない道路区間を1本ずつ返す。

    対面通行の道路は u→v と v→u の2本の有向エッジなので、u < v の向きだけを残す。
    逆向きのない一方通行は、そのままの向きで残す。
    """
    for u, v, key, data in graph.edges(keys=True, data=True):
        # 「u > v で、逆向き（同じ key）がある」ものは、もう一方（u < v）で数えるので飛ばす
        if u > v and graph.has_edge(v, u, key):
            continue
        yield u, v, key, data


def edge_line(graph: nx.MultiDiGraph, u: int, v: int, data: dict[str, Any]) -> LineString:
    """道路区間の形。geometry がない（まっすぐな）区間は、両端の交差点を結んだ線にする。

    OSMnx は、途中で曲がらない区間には geometry を付けない（県全域で約30万本）。
    """
    if "geometry" in data:
        return data["geometry"]
    nodes = graph.nodes
    return LineString([(nodes[u]["x"], nodes[u]["y"]), (nodes[v]["x"], nodes[v]["y"])])


def _ewkt(geometry) -> str:
    """shapely の図形を、座標系付きの文字列（EWKT）にする。

    例：'SRID=4326;POINT(130.4 33.59)'。GeoAlchemy2 の列に文字列で渡すと、
    PostGIS の ST_GeomFromEWKT で図形に変換して保存される。
    """
    return f"SRID={SRID};{geometry.wkt}"


def node_rows(graph: nx.MultiDiGraph) -> Iterator[dict[str, Any]]:
    for node, data in graph.nodes(data=True):
        yield {
            "id": node,
            "street_count": data.get("street_count", 0),
            "geom": f"SRID={SRID};POINT({data['x']} {data['y']})",
        }


def edge_rows(graph: nx.MultiDiGraph) -> Iterator[dict[str, Any]]:
    for u, v, key, data in undirected_edges(graph):
        yield {
            "u": u,
            "v": v,
            "key": key,
            # highway は、まとめた道路で種別が違うとリストになる（例: ['primary', 'secondary']）
            "highway": ",".join(str(h) for h in as_list(data.get("highway"))),
            "length_m": data["length"],
            "geom": _ewkt(edge_line(graph, u, v, data)),
        }


def load_roads(session: Session, graph: nx.MultiDiGraph) -> tuple[int, int]:
    """道路の写し（road_nodes, road_edges）を作り直す。戻り値は (ノード数, 区間数)。

    道路が変わると、前の割り当ては意味がなくなるので、accident_assignments も空にする。
    TRUNCATE は「テーブルを空にする」SQL（DELETE より速い。Rails の truncate）。
    """
    session.execute(text("TRUNCATE accident_assignments, road_nodes, road_edges"))
    counts = []
    for model, rows in [(RoadNode, node_rows(graph)), (RoadEdge, edge_rows(graph))]:
        count = 0
        for batch in batched(rows, BATCH_SIZE):
            # insert(モデル) にリストを渡すと、まとめて INSERT する（executemany）
            session.execute(insert(model), list(batch))
            count += len(batch)
        counts.append(count)
    return counts[0], counts[1]


# 最寄りを探す SQL の共通部分の考え方:
#   CROSS JOIN LATERAL (...) … 事故1件ごとに、かっこの中のサブクエリを実行する
#                               （Ruby で言えば accidents.map { |a| 最寄りを探す(a) }）
#   ORDER BY geom <-> a.geom … PostGIS の最近傍検索。空間インデックスを使うので速い
# ただし <-> は「度」での距離なので、経度方向（1度 ≈ 93km）と緯度方向（1度 ≈ 111km）で
# 縮尺が違う。そこで近い候補を CANDIDATES 個取ってから、::geography（地球上のメートル）で測り直す。

# ① 交差点・交差点付近の事故 → 最寄りの交差点（道路形状ごとの上限以内のときだけ）
_ASSIGN_NODES_SQL = f"""
INSERT INTO accident_assignments (accident_id, target, node_id, distance_m)
SELECT a.id, 'node', nearest.id, nearest.distance_m
FROM accidents a
JOIN (VALUES {{limits}}) AS limits(road_shape, max_m) ON limits.road_shape = a.road_shape
CROSS JOIN LATERAL (
    SELECT c.id, ST_Distance(c.geom::geography, a.geom::geography) AS distance_m
    FROM (SELECT id, geom FROM road_nodes ORDER BY geom <-> a.geom LIMIT {CANDIDATES}) c
    ORDER BY distance_m
    LIMIT 1
) nearest
WHERE nearest.distance_m <= limits.max_m
"""

# ② まだ割り当てていない事故（①で遠すぎたものを含む）→ 最寄りの道路区間（上限以内のときだけ）
_ASSIGN_EDGES_SQL = f"""
INSERT INTO accident_assignments (accident_id, target, u, v, key, distance_m)
SELECT a.id, 'edge', nearest.u, nearest.v, nearest.key, nearest.distance_m
FROM accidents a
CROSS JOIN LATERAL (
    SELECT c.u, c.v, c.key, ST_Distance(c.geom::geography, a.geom::geography) AS distance_m
    FROM (SELECT u, v, key, geom FROM road_edges ORDER BY geom <-> a.geom LIMIT {CANDIDATES}) c
    ORDER BY distance_m
    LIMIT 1
) nearest
WHERE a.road_shape NOT IN :excluded
  AND NOT EXISTS (SELECT 1 FROM accident_assignments s WHERE s.accident_id = a.id)
  AND nearest.distance_m <= :edge_max_m
"""


def assign_accidents(session: Session) -> dict[str, int]:
    """すべての事故を、最寄りの交差点か道路区間に割り当て直す。

    戻り値は {"node": 交差点に割り当てた件数, "edge": 道路区間に割り当てた件数}。
    どちらにも割り当てなかった事故（駐車場など・道路から遠い）は accident_assignments に入らない。
    """
    session.execute(text("TRUNCATE accident_assignments"))
    # 道路形状と距離の上限の表を SQL の VALUES で作る：('01', 30.0), ('31', 30.0), ...
    # 値は自分で決めた定数だけなので、SQL に直接埋め込んでも安全（利用者の入力は入らない）
    limits = ", ".join(f"('{shape}', {meters})" for shape, meters in NODE_MAX_DISTANCE_M.items())
    nodes = session.execute(text(_ASSIGN_NODES_SQL.format(limits=limits))).rowcount
    # :excluded に tuple を渡すため、expanding（IN の中身を展開する）指定を付ける
    edges_sql = text(_ASSIGN_EDGES_SQL).bindparams(bindparam("excluded", expanding=True))
    edges = session.execute(
        edges_sql,
        {"excluded": list(EXCLUDED_ROAD_SHAPES), "edge_max_m": EDGE_MAX_DISTANCE_M},
    ).rowcount
    return {"node": nodes, "edge": edges}
