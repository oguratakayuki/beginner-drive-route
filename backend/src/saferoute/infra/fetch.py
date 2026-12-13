"""OpenStreetMap から対象エリアの境界・道路グラフ・練習シーンの候補地の元データを取得する。

Overpass API への負荷と待ち時間を避けるため、一度取得したものはローカルに保存し、
2回目以降はファイルから読み込む。

県全域の道路グラフは、初回の取得に約46分かかる（Overpass API への12回の問い合わせと、
混雑による待ち時間）。2回目以降は pickle から約2秒で読み込める。

外部（Overpass API）との通信はこのファイルに集めてあり、自動テストの対象外にしている。
取得したデータの判定（候補地の選び方など）は、通信のない別のモジュール（spots.py など）で行う。
"""

# pickle は Python のオブジェクトをそのままバイト列に保存・復元する標準ライブラリ
# （Ruby の Marshal.dump / Marshal.load に相当）。
# 読み込むときにファイルの中のコードが実行されうるので、自分で作ったファイル以外は読み込まない。
import json
import logging
import pickle
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

# `import X as Y` は「X モジュールを Y という短い名前で使う」。
# gpd / nx / ox はそれぞれのライブラリの公式ドキュメントでも使われる慣習的な略称。
import geopandas as gpd
import networkx as nx
import osmnx as ox
import requests

from saferoute.config import (
    AREA_FILE,
    CACHE_DIR,
    GRAPH_CACHE_FILE,
    GRAPH_PICKLE_FILE,
    NETWORK_TYPE,
    TARGET_PLACE,
)
from saferoute.core.area import TargetArea

# logging は Ruby の Logger に当たる。モジュールごとに名前付きのロガーを作るのが慣習。
logger = logging.getLogger(__name__)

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


def load_area(force_download: bool = False) -> TargetArea:
    """対象エリア（県の境界）を返す（保存したファイルがあればそれを使う）。"""
    if AREA_FILE.exists() and not force_download:
        # GeoDataFrame は「図形の列を持つ表」（pandas の表の地理版）。1行目の図形が県の境界。
        return TargetArea(gpd.read_file(AREA_FILE).geometry.iloc[0])

    # geocode_to_gdf は Nominatim（OSM の地名検索）で地名を調べ、境界のポリゴンを返す。
    gdf = ox.geocode_to_gdf(TARGET_PLACE)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    gdf.to_file(AREA_FILE, driver="GeoJSON")
    return TargetArea(gdf.geometry.iloc[0])


# `force_download: bool = False` は「型ヒント付きの、デフォルト値ありの引数」。
# Ruby の `def load_graph(force_download: false)` に相当
# （ただし Python では位置引数 load_graph(True) としても渡せる）。
def load_graph(force_download: bool = False) -> nx.MultiDiGraph:
    """対象エリアの道路グラフを返す（保存したファイルがあればそれを使う）。

    戻り値は OSMnx の MultiDiGraph:
      - ノード = 交差点・行き止まり（属性: x=経度, y=緯度, street_count など）
      - エッジ = 道路区間（属性: highway, lanes, oneway, length, geometry など）
    一方通行でない道路は、往復2本の有向エッジとして表現される。

    読み込む順番:
      1. pickle（GraphML より新しいとき）… 約2秒
      2. GraphML … 約15秒。読み込んだら pickle を作り直す
      3. どちらもなければ OSM から取得 … 約46分。GraphML と pickle の両方を保存する
    """
    if not force_download:
        if _is_fresh_pickle():
            # `with open(...) as f:` はファイルを開き、ブロックを抜けると自動で閉じる
            # （Ruby の File.open(path) { |f| ... } と同じ）。"rb" はバイナリの読み込み。
            with open(GRAPH_PICKLE_FILE, "rb") as f:
                return pickle.load(f)
        if GRAPH_CACHE_FILE.exists():
            graph = ox.load_graphml(GRAPH_CACHE_FILE)
            _save_pickle(graph)
            return graph

    # OSMnx がエッジの属性として残すタグの一覧に、EXTRA_WAY_TAGS を足す。
    #   set(...)   : リストを集合（重複なし・順序なし）に変換。Ruby の Set.new(...) / to_set。
    #   A | B      : 集合の和（どちらかにある要素すべて）。Ruby の Array#| とほぼ同じ動き。
    #   sorted(...): 並べ替えた「新しいリスト」を返す（Ruby の sort。元は変更しない）。
    # 集合は順序を持たないので、sorted() で毎回同じ並びに戻している。
    ox.settings.useful_tags_way = sorted(set(ox.settings.useful_tags_way) | set(EXTRA_WAY_TAGS))
    # 境界のポリゴンの中の道路を取得する。広い範囲は OSMnx が自動で分割して問い合わせる。
    # 既定（retain_all=False）では、つながっている最大の道路網だけを残す。
    # 橋のない島（能古島・相島など）の道路は入らない。
    graph = ox.graph_from_polygon(
        load_area(force_download).polygon,
        network_type=NETWORK_TYPE,
        simplify=True,  # 交差点以外の中間ノードをまとめ、1区間=1エッジにする
    )

    # mkdir(parents=True, exist_ok=True) は Ruby の FileUtils.mkdir_p と同じ
    # （途中のディレクトリも作り、既にあってもエラーにしない）。
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    ox.save_graphml(graph, GRAPH_CACHE_FILE)
    _save_pickle(graph)
    return graph


def _is_fresh_pickle() -> bool:
    """pickle があり、GraphML と同じかそれより新しいか。

    GraphML を取得し直したのに古い pickle を読んでしまうことを防ぐ。
    stat().st_mtime はファイルの更新時刻（Ruby の File.mtime）。
    """
    if not GRAPH_PICKLE_FILE.exists():
        return False
    if not GRAPH_CACHE_FILE.exists():
        return True
    return GRAPH_PICKLE_FILE.stat().st_mtime >= GRAPH_CACHE_FILE.stat().st_mtime


def _save_pickle(graph: nx.MultiDiGraph) -> None:
    # "wb" はバイナリの書き込み。protocol=5 は Python 3.8 以降の、大きなデータに向いた形式。
    with open(GRAPH_PICKLE_FILE, "wb") as f:
        pickle.dump(graph, f, protocol=5)


# ===========================================================================
# 練習シーンの候補地（コンビニ・駐車場）の取得（spots.py が判定に使う）
# ===========================================================================

OVERPASS_URL = "https://overpass-api.de/api/interpreter"

# Overpass QL（OSM のデータを条件で取り出す問い合わせ言語）。
#   area[...]->.pref     … 福岡県の行政界を「pref」という名前で覚える
#   nwr[...](area.pref)  … 県の中の node / way / relation のうち、タグが一致するもの
#   out center tags      … 形は中心点だけ、タグ付きで出す（コンビニは位置だけ分かればよい）
#   out geom tags        … 形をまるごと出す（駐車場は面積と、コンビニとの距離を測るため）
# 道路グラフ全体の取得（46分）と違い、タグを絞っているので1分ほどで返ってくる。
OVERPASS_QUERY = """
[out:json][timeout:300];
area["name"="福岡県"]["admin_level"="4"]->.pref;
nwr["shop"="convenience"](area.pref);
out center tags;
nwr["amenity"="parking"](area.pref);
out geom tags;
"""


def download_spot_elements(path: Path) -> None:
    """Overpass API から福岡県のコンビニと駐車場を取得し、JSON のまま保存する。"""
    response = _request_with_retry("POST", OVERPASS_URL, data={"data": OVERPASS_QUERY}, timeout=400)
    _save_atomically(path, [response.content])


def load_spot_elements(path: Path) -> list[dict[str, Any]]:
    """保存した Overpass の JSON から、要素（node / way / relation）の一覧を読む。"""
    return json.loads(path.read_text(encoding="utf-8"))["elements"]


# ===========================================================================
# ダウンロードの共通処理（やり直し・途中で失敗したときに壊れたファイルを残さない）
# ===========================================================================

# 混雑・一時的な不調を表す応答（429 は「問い合わせが多すぎる」、5xx は「サーバー側の都合」）。
# Overpass は混雑すると 429 / 502 / 504 を返す
RETRY_STATUSES = {429, 502, 503, 504}
# 待ち時間を倍にしながら（30秒 → 60秒 → …）、この回数まで試す（指数バックオフ）
MAX_ATTEMPTS = 5
FIRST_WAIT_SECONDS = 30


def download_file(url: str, path: Path) -> None:
    """URL のファイルをダウンロードして保存する（事故データの CSV など、大きなファイル用）。

    stream=True で少しずつ受け取り、メモリにまとめて載せない。
    受け取っている途中で接続が切れたときは、やり直さずに例外にする（壊れたファイルは残らない）。
    """
    response = _request_with_retry("GET", url, stream=True, timeout=60)
    # iter_content は、受け取ったデータを決まった大きさ（ここでは 1MB）ずつ返す
    # （1 << 20 は 2 の 20 乗 = 1,048,576。Ruby でも同じ書き方）
    _save_atomically(path, response.iter_content(chunk_size=1 << 20))


def _request_with_retry(method: str, url: str, **kwargs: Any) -> requests.Response:
    """HTTP の問い合わせを、混雑・接続の失敗のときは待ってからやり直す。

    やり直すもの：RETRY_STATUSES の応答、接続できない（ConnectionError）、
                  応答がない（Timeout）。
    やり直さないもの：それ以外のエラーの応答（404 など）。すぐに例外にする。
    MAX_ATTEMPTS 回試してもだめなら、最後の失敗を例外にする。
    `**kwargs` は名前付き引数をまとめて受け取り、そのまま requests に渡す（Ruby の **opts）。
    """
    wait = FIRST_WAIT_SECONDS
    for attempt in range(1, MAX_ATTEMPTS + 1):
        is_last = attempt == MAX_ATTEMPTS
        try:
            response = requests.request(method, url, **kwargs)
        except (requests.ConnectionError, requests.Timeout) as error:
            if is_last:
                raise  # 引数なしの raise は、今捕まえた例外をそのまま投げ直す（Ruby の raise）
            reason = f"接続できません: {type(error).__name__}"
        else:  # try の中で例外が起きなかったとき（Ruby の begin / rescue / else と同じ）
            if response.status_code not in RETRY_STATUSES or is_last:
                # エラーの応答なら例外にする（Ruby の Net::HTTP の value）
                response.raise_for_status()
                return response
            reason = f"混雑しています: {response.status_code}"
        logger.warning(
            "%s（%s）。%d秒後に再試行（%d/%d回目）", url, reason, wait, attempt, MAX_ATTEMPTS
        )
        time.sleep(wait)
        wait *= 2
    # range の最後の回は、上で return か raise をするので、ここには来ない
    raise AssertionError("ここには来ない")


def _save_atomically(path: Path, chunks: Iterable[bytes]) -> None:
    """一時ファイル（○○.part）に書き終えてから、本来の名前に変える。

    途中で失敗したら一時ファイルを消すので、本来の名前のファイルは「完全なもの」か「ない」かの
    どちらかになる。壊れたファイルが残ると、次の実行で「もう取得済み」と判断して使ってしまうため。
    Path.replace は名前の変更（同じディスクの中なら一瞬で終わり、途中の状態がない）。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".part")
    try:
        with open(partial, "wb") as f:
            for chunk in chunks:
                f.write(chunk)
        partial.replace(path)
    except BaseException:
        # BaseException は Ctrl+C（KeyboardInterrupt）も含むすべての例外の親。
        # 中断されたときも一時ファイルを消してから、例外をそのまま投げ直す（Ruby の ensure に近い）
        partial.unlink(missing_ok=True)
        raise
