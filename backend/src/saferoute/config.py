"""プロジェクト全体で共有する設定値。

「どこを対象にするか」「データをどこに置くか」といった、
ロジックではなく *前提条件* に当たる値はここに集約する。
対象エリアを変えたいときは、このファイルだけを編集すればよい。

[Python メモ]
- ファイル先頭の、三重引用符で囲んだ文字列は「docstring」。モジュール・クラス・関数の説明文で、
  help() や IDE で表示される（Ruby の YARD コメントに近い役割）。
- Python ではファイル1つが「モジュール」で、そのまま名前空間になる。
  他のファイルからは `from saferoute.config import TARGET_PLACE` のように取り込む
  （Ruby の require ＋ module 定義を、ファイル単位で自動的にやってくれるイメージ）。
- 大文字の変数（TARGET_PLACE など）は「定数のつもり」という慣習。
  Ruby と違って再代入しても警告は出ない。
"""

# `from X import Y` は「X モジュールから Y だけを取り込む」。以降 Y の名前で直接使える。
from pathlib import Path

# 対象エリア：福岡県全域。OpenStreetMap の行政界をこの名前で検索して使う（area.py）。
# ステップ3a までは中央区の一部（六本松〜天神、約10km²）の矩形だった。
# 県全域に広げた経緯と、測った規模・時間は docs/design/step3.md §4.6 を参照。
TARGET_PLACE = "福岡県, 日本"

# 車で走れる道路のみを対象にする（歩道・自転車道は除外）。
NETWORK_TYPE = "drive"

# --- ディレクトリ設定 ---
# __file__ はこのファイル自身のパス（Ruby の __FILE__）。
# Path(...).resolve() で絶対パスにし、.parents[2] で2階層上をたどる:
#   parents[0]=saferoute/, parents[1]=src/, parents[2]=backend/
# Ruby なら File.expand_path("../..", __dir__) に近い。
BACKEND_ROOT = Path(__file__).resolve().parents[2]
# Path 同士は `/` 演算子で連結できる（Ruby の Pathname#join や Pathname + "data"）。
DATA_DIR = BACKEND_ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"  # OSM から取得した生データ（再取得可能）
OUTPUT_DIR = DATA_DIR / "output"  # GeoJSON などの生成物（フロントエンドが読む）

# 県の境界（OSM の行政界）。GeoJSON で保存する。
AREA_FILE = CACHE_DIR / "fukuoka_pref_area.geojson"
# 道路グラフ。GraphML は中身を読める保存形式、pickle は読み込みを速くするための写し。
#   GraphML の読み込み 15秒 / pickle の読み込み 2秒（県全域、約68万区間）
GRAPH_CACHE_FILE = CACHE_DIR / "fukuoka_pref_drive.graphml"
GRAPH_PICKLE_FILE = CACHE_DIR / "fukuoka_pref_drive.pickle"
