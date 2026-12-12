"""OpenStreetMap から道路グラフを取得する。

Overpass API への負荷と待ち時間を避けるため、一度取得したグラフは
GraphML としてローカルに保存し、2回目以降はファイルから読み込む。
"""

# `import X as Y` は「X モジュールを Y という短い名前で使う」。
# nx / ox はそれぞれのライブラリの公式ドキュメントでも使われる慣習的な略称。
import networkx as nx
import osmnx as ox

from saferoute.config import CACHE_DIR, GRAPH_CACHE_FILE, NETWORK_TYPE, TARGET_AREA

# 後段のスコア計算で使う OSM タグ。
# OSMnx はデフォルトでも主要タグを残すが、明示しておくと
# 「どのタグに依存しているか」がコードから読み取れる。
# [...] は「リスト」＝Ruby の Array と同じく変更可能な配列。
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


# `force_download: bool = False` は「型ヒント付きの、デフォルト値ありの引数」。
# Ruby の `def load_graph(force_download: false)` に相当
# （ただし Python では位置引数 load_graph(True) としても渡せる）。
def load_graph(force_download: bool = False) -> nx.MultiDiGraph:
    """対象エリアの道路グラフを返す（キャッシュがあればそれを使う）。

    戻り値は OSMnx の MultiDiGraph:
      - ノード = 交差点・行き止まり（属性: x=経度, y=緯度, street_count など）
      - エッジ = 道路区間（属性: highway, lanes, oneway, length, geometry など）
    一方通行でない道路は、往復2本の有向エッジとして表現される。
    """
    # Python の論理演算子は記号ではなく英単語（and / or / not）。Ruby の && / || / ! に相当。
    if GRAPH_CACHE_FILE.exists() and not force_download:
        return ox.load_graphml(GRAPH_CACHE_FILE)

    # OSMnx がエッジの属性として残すタグの一覧に、EXTRA_WAY_TAGS を足す。
    #   set(...)   : リストを集合（重複なし・順序なし）に変換。Ruby の Set.new(...) / to_set。
    #   A | B      : 集合の和（どちらかにある要素すべて）。Ruby の Array#| とほぼ同じ動き。
    #   sorted(...): 並べ替えた「新しいリスト」を返す（Ruby の sort。元は変更しない）。
    # 集合は順序を持たないので、sorted() で毎回同じ並びに戻している。
    ox.settings.useful_tags_way = sorted(set(ox.settings.useful_tags_way) | set(EXTRA_WAY_TAGS))
    graph = ox.graph_from_bbox(
        bbox=TARGET_AREA.as_osmnx_bbox(),
        network_type=NETWORK_TYPE,
        simplify=True,  # 交差点以外の中間ノードをまとめ、1区間=1エッジにする
    )

    # mkdir(parents=True, exist_ok=True) は Ruby の FileUtils.mkdir_p と同じ
    # （途中のディレクトリも作り、既にあってもエラーにしない）。
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    ox.save_graphml(graph, GRAPH_CACHE_FILE)
    return graph
