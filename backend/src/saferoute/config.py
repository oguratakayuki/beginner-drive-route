"""プロジェクト全体で共有する設定値。

「どこを対象にするか」「データをどこに置くか」といった、
ロジックではなく *前提条件* に当たる値はここに集約する。
対象エリアを変えたいときは、このファイルだけを編集すればよい。

[Python メモ]
- ファイル先頭の、三重引用符で囲んだ文字列は「docstring」。モジュール・クラス・関数の説明文で、
  help() や IDE で表示される（Ruby の YARD コメントに近い役割）。
- Python ではファイル1つが「モジュール」で、そのまま名前空間になる。
  他のファイルからは `from saferoute.config import TARGET_AREA` のように取り込む
  （Ruby の require ＋ module 定義を、ファイル単位で自動的にやってくれるイメージ）。
- 大文字の変数（TARGET_AREA など）は「定数のつもり」という慣習。
  Ruby と違って再代入しても警告は出ない。
"""

# `from X import Y` は「X モジュールから Y だけを取り込む」。以降 Y の名前で直接使える。
from dataclasses import dataclass
from pathlib import Path


# @dataclass は、フィールド定義から __init__（Ruby の initialize）や比較・表示用メソッドを
# 自動生成するデコレータ。frozen=True で作成後の書き換えを禁止する。
# Ruby 3.2 の `BoundingBox = Data.define(:west, :south, :east, :north)` とほぼ同じ。
@dataclass(frozen=True)
class BoundingBox:
    """緯度経度の矩形範囲。

    OSMnx 2.x の bbox 引数は (west, south, east, north) の順なので、
    取り違えを防ぐために名前付きで保持し、変換メソッドを用意しておく。
    """

    # `名前: 型` はフィールド宣言。型ヒントは実行時にはチェックされない
    # （ruff やエディタが静的に見るための注釈。RBS/Sorbet に近い）。
    west: float
    south: float
    east: float
    north: float

    # Python のメソッドは第1引数に自分自身（self、Ruby の self）を明示的に受け取る。
    # `-> tuple[...]` は戻り値の型ヒント。
    def as_osmnx_bbox(self) -> tuple[float, float, float, float]:
        # (a, b, c, d) は「タプル」＝変更できない配列（Ruby の配列を freeze したもの）。
        return (self.west, self.south, self.east, self.north)

    def contains(self, lat: float, lon: float) -> bool:
        """緯度経度が範囲内にあるか（境界上も含む）。"""
        # a <= x <= b は Python の連鎖比較（Ruby の x.between?(a, b)）。
        return self.south <= lat <= self.north and self.west <= lon <= self.east


# 福岡市中央区：六本松〜大濠公園〜天神をカバーする範囲。
# 交差点が範囲外で途切れないよう、少し余白を持たせている。
# `west=130.366` のようなキーワード引数で渡すと、順番の取り違えを防げる
# （Ruby のキーワード引数と同じ）。
TARGET_AREA = BoundingBox(
    west=130.366,
    south=33.574,
    east=130.408,
    north=33.598,
)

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

GRAPH_CACHE_FILE = CACHE_DIR / "chuo_drive.graphml"
