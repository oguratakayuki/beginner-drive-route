"""経由地つきのルートを、いくつかの出発地・到着地で作り、距離と時間を確かめる（設計書 step3 §6.3）。

実行（backend ディレクトリで。DB に候補地が入っていること）:
  uv run python scripts/try_waypoints.py
"""

import time

from sqlalchemy.orm import Session

from saferoute.accident_risk import attach_accidents
from saferoute.db import make_engine
from saferoute.fetch import load_graph
from saferoute.routing import DEFAULT_ALPHA, NodeIndex, find_route
from saferoute.scoring import score_graph
from saferoute.waypoints import SCENES, choose_waypoints, find_candidates

TRIPS = [
    ("六本松→天神", (33.5806, 130.3776), (33.5916, 130.3988)),
    ("博多駅→天神", (33.5897, 130.4207), (33.5916, 130.3988)),
    ("大橋→西新", (33.5591, 130.4268), (33.5838, 130.3594)),
    ("小倉駅→戸畑駅", (33.8867, 130.8826), (33.8977, 130.8195)),
    ("久留米駅→西鉄久留米", (33.3197, 130.5249), (33.3123, 130.5212)),
    ("天神→小倉駅（長距離）", (33.5903, 130.4017), (33.886, 130.882)),
]

SCENE_SETS = [["convenience"], ["turnaround"], ["convenience", "turnaround"]]


def main() -> None:
    graph = load_graph()
    attach_accidents(graph)
    score_graph(graph)
    index = NodeIndex(graph)
    with Session(make_engine()) as session:
        for name, origin, destination in TRIPS:
            o, d = index.nearest(*origin).node, index.nearest(*destination).node
            direct = find_route(graph, o, d, DEFAULT_ALPHA)
            print(f"\n{name}：経由地なし {direct.length_m / 1000:.2f}km")
            for kinds in SCENE_SETS:
                started = time.perf_counter()
                groups = [find_candidates(session, index, k, origin, destination) for k in kinds]
                result = choose_waypoints(graph, o, d, groups, DEFAULT_ALPHA)
                elapsed = time.perf_counter() - started
                label = "＋".join(SCENES[k] for k in kinds)
                if result is None:
                    print(f"  {label:<24} 予算内で寄れる候補なし（{elapsed:.2f}秒）")
                    continue
                stops = " → ".join(
                    s.name or f"駐車場（約{s.area_m2:,.0f}m²）" for s in result.stops
                )
                print(
                    f"  {label:<24} {result.route.length_m / 1000:.2f}km（{elapsed:.2f}秒） {stops}"
                )


if __name__ == "__main__":
    main()
