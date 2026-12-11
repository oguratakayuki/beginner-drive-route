"""プロジェクト全体で共有する設定値。

「どこを対象にするか」「データをどこに置くか」といった、
ロジックではなく *前提条件* に当たる値はここに集約する。
対象エリアを変えたいときは、このファイルだけを編集すればよい。
"""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class BoundingBox:
    """緯度経度の矩形範囲。

    OSMnx 2.x の bbox 引数は (west, south, east, north) の順なので、
    取り違えを防ぐために名前付きで保持し、変換メソッドを用意しておく。
    """

    west: float
    south: float
    east: float
    north: float

    def as_osmnx_bbox(self) -> tuple[float, float, float, float]:
        return (self.west, self.south, self.east, self.north)


# 福岡市中央区：六本松〜大濠公園〜天神をカバーする範囲。
# 交差点が範囲外で途切れないよう、少し余白を持たせている。
TARGET_AREA = BoundingBox(
    west=130.366,
    south=33.574,
    east=130.408,
    north=33.598,
)

# 車で走れる道路のみを対象にする（歩道・自転車道は除外）。
NETWORK_TYPE = "drive"

# --- ディレクトリ設定 ---
BACKEND_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = BACKEND_ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"  # OSM から取得した生データ（再取得可能）
OUTPUT_DIR = DATA_DIR / "output"  # GeoJSON などの生成物（フロントエンドが読む）

GRAPH_CACHE_FILE = CACHE_DIR / "chuo_drive.graphml"
