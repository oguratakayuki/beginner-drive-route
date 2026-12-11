"""OpenStreetMap から道路グラフを取得する。

Overpass API への負荷と待ち時間を避けるため、一度取得したグラフは
GraphML としてローカルに保存し、2回目以降はファイルから読み込む。
"""

import networkx as nx
import osmnx as ox

from saferoute.config import CACHE_DIR, GRAPH_CACHE_FILE, NETWORK_TYPE, TARGET_AREA

# 後段のスコア計算で使う OSM タグ。
# OSMnx はデフォルトでも主要タグを残すが、明示しておくと
# 「どのタグに依存しているか」がコードから読み取れる。
EXTRA_WAY_TAGS = [
    "highway",
    "lanes",
    "oneway",
    "maxspeed",
    "width",
    "junction",
    "lit",  # 街灯の有無：将来の防犯レイヤーでも使う
    "sidewalk",
]


def load_graph(force_download: bool = False) -> nx.MultiDiGraph:
    """対象エリアの道路グラフを返す（キャッシュがあればそれを使う）。

    戻り値は OSMnx の MultiDiGraph:
      - ノード = 交差点・行き止まり（属性: x=経度, y=緯度, street_count など）
      - エッジ = 道路区間（属性: highway, lanes, oneway, length, geometry など）
    一方通行でない道路は、往復2本の有向エッジとして表現される。
    """
    if GRAPH_CACHE_FILE.exists() and not force_download:
        return ox.load_graphml(GRAPH_CACHE_FILE)

    ox.settings.useful_tags_way = sorted(set(ox.settings.useful_tags_way) | set(EXTRA_WAY_TAGS))
    graph = ox.graph_from_bbox(
        bbox=TARGET_AREA.as_osmnx_bbox(),
        network_type=NETWORK_TYPE,
        simplify=True,  # 交差点以外の中間ノードをまとめ、1区間=1エッジにする
    )

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    ox.save_graphml(graph, GRAPH_CACHE_FILE)
    return graph
