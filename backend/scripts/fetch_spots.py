"""練習シーンの候補地を OSM から集めて DB に保存し、件数と分布を表示する（設計書 step3 §6.2）。

使い方（backend ディレクトリで。DB を起動しておく）:
  uv run python scripts/fetch_spots.py            # 保存した JSON があればそれを使う
  uv run python scripts/fetch_spots.py --refresh  # Overpass API から取り直す（1分ほど）
"""

import argparse
from collections import Counter

from sqlalchemy.orm import Session

from saferoute.config import DATA_DIR
from saferoute.core.routing import NodeIndex
from saferoute.core.spots import find_spots
from saferoute.infra.db import make_engine
from saferoute.infra.fetch import download_spot_elements, load_graph, load_spot_elements
from saferoute.infra.spot_store import save_spots

RAW_FILE = DATA_DIR / "raw" / "osm" / "fukuoka_spots.json"

KIND_LABEL = {"convenience": "駐車場のあるコンビニ", "turnaround": "広い駐車場（方向転換）"}


def main() -> None:
    parser = argparse.ArgumentParser(description="練習シーンの候補地を集める")
    parser.add_argument("--refresh", action="store_true", help="Overpass API から取り直す")
    args = parser.parse_args()

    if args.refresh or not RAW_FILE.exists():
        print("Overpass API から取得中…")
        download_spot_elements(RAW_FILE)
    elements = load_spot_elements(RAW_FILE)
    spots = find_spots(elements)

    with Session(make_engine()) as session:
        save_spots(session, spots)
        session.commit()

    print(f"OSM の要素 {len(elements):,}件 → 候補地 {len(spots):,}件\n")
    # 経由地にするときは「最寄りの交差点」に寄るので、その距離も確かめる
    index = NodeIndex(load_graph())
    for kind, label in KIND_LABEL.items():
        group = [s for s in spots if s.kind == kind]
        far = sum(index.nearest(s.lat, s.lon).distance_m > 200 for s in group)
        names = Counter(s.name for s in group).most_common(4)
        print(f"{label}：{len(group):,}件（最寄りの交差点まで 200m 超：{far}件）")
        print("  多い名前：" + "、".join(f"{name} {n}" for name, n in names))


if __name__ == "__main__":
    main()
