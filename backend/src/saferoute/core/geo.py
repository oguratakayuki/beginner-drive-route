"""道路グラフの形状（座標）に関する共通処理。"""

import networkx as nx

# 座標は GeoJSON と同じ (経度, 緯度) の順で扱う。
LonLat = tuple[float, float]


def edge_coords(graph: nx.MultiDiGraph, u: int, v: int, key: int) -> list[LonLat]:
    """道路区間 u→v の形状を (経度, 緯度) の列で返す。

    OSMnx の geometry は u 側から v 側の向きで格納されている（実データで全件確認済み）。
    直線の区間には geometry が無いので、両端ノードの座標を使う。

    例: [(130.3761, 33.5771), (130.3759, 33.5775), ..., (130.3754, 33.5785)]
    """
    # graph.edges[u, v, key] は graph.edges[(u, v, key)] と同じ（タプルの丸括弧は省略できる）。
    edge = graph.edges[u, v, key]
    # `"geometry" in edge` は「辞書にそのキーがあるか」（Ruby の edge.key?("geometry")）。
    if "geometry" in edge:
        # geometry は Shapely の LineString。.coords は座標の並びで、list(...) でリストに変換する。
        return list(edge["geometry"].coords)
    return [(graph.nodes[u]["x"], graph.nodes[u]["y"]), (graph.nodes[v]["x"], graph.nodes[v]["y"])]
