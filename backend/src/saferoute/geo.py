"""道路グラフの形状（座標）に関する共通処理。"""

import networkx as nx

# 座標は GeoJSON と同じ (経度, 緯度) の順で扱う。
LonLat = tuple[float, float]


def edge_coords(graph: nx.MultiDiGraph, u: int, v: int, key: int) -> list[LonLat]:
    """道路区間 u→v の形状を (経度, 緯度) の列で返す。

    OSMnx の geometry は u 側から v 側の向きで格納されている（実データで全件確認済み）。
    直線の区間には geometry が無いので、両端ノードの座標を使う。
    """
    edge = graph.edges[u, v, key]
    if "geometry" in edge:
        return list(edge["geometry"].coords)
    return [(graph.nodes[u]["x"], graph.nodes[u]["y"]), (graph.nodes[v]["x"], graph.nodes[v]["y"])]
