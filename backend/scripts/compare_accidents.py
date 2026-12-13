"""事故データ（AccidentFactor と交差点の負担）の重みを変えて、ルートがどう変わるかを比較する。

重みを決める材料にするためのスクリプト（設計書 step3 §5.3）。
いくつかの出発地・到着地で、α=2 のルートの「距離」と「通る場所の事故件数」を並べる。

実行（backend ディレクトリで。DB に事故の割り当てが入っていること）:
  uv run python scripts/compare_accidents.py
"""

from saferoute.core.routing import DEFAULT_ALPHA, NodeIndex, find_route
from saferoute.core.scoring.factors import (
    AccidentFactor,
    MultiLaneFactor,
    NarrowRoadFactor,
    RoadClassFactor,
)
from saferoute.core.scoring.score import score_graph
from saferoute.infra.accident_store import attach_accidents
from saferoute.infra.fetch import load_graph

# (名前, 出発地 (緯度, 経度), 到着地 (緯度, 経度))。駅などのおおよその位置
TRIPS = [
    ("六本松→天神", (33.5806, 130.3776), (33.5916, 130.3988)),
    ("博多駅→天神", (33.5897, 130.4207), (33.5916, 130.3988)),
    ("大橋→西新", (33.5591, 130.4268), (33.5838, 130.3594)),
    ("小倉駅→戸畑駅", (33.8867, 130.8826), (33.8977, 130.8195)),
    ("久留米駅→西鉄久留米", (33.3197, 130.5249), (33.3123, 130.5212)),
]

# (区間の事故の重み, 交差点の負担 m)。(0, 0) は事故を考慮しない場合
SETTINGS = [(0.0, 0.0), (0.3, 100.0), (0.5, 200.0), (1.0, 400.0)]


def main() -> None:
    # 事故の重みを変えてスコアを付け直す比較なので、load_network（重みは固定）は使わず、
    # 事故件数だけを書き込んだグラフを用意して、下のループで score_graph を呼び分ける
    graph = load_graph()
    if not attach_accidents(graph):
        raise SystemExit("事故データを読み込めませんでした")
    index = NodeIndex(graph)
    # [式 for ...] で、各区間の出発地・到着地を最寄りの交差点にしておく
    trips = [
        (name, index.nearest(*origin).node, index.nearest(*dest).node)
        for name, origin, dest in TRIPS
    ]

    print(f"α = {DEFAULT_ALPHA}。各欄は「距離 km / 通る場所の事故件数」\n")
    header = "".join(f"{f'区間{w:g}・交差点{p:g}m':>22}" for w, p in SETTINGS)
    print(f"{'':<14}{'最短経路':>16}{header}")
    rows = {name: [] for name, *_ in trips}
    baseline = {}
    for weight, penalty in SETTINGS:
        factors = [
            RoadClassFactor(weight=1.0),
            MultiLaneFactor(weight=0.2),
            NarrowRoadFactor(weight=0.2),
            AccidentFactor(weight=weight),
        ]
        score_graph(graph, factors, junction_penalty_m=penalty)
        for name, origin, dest in trips:
            route = find_route(graph, origin, dest, DEFAULT_ALPHA)
            rows[name].append(f"{route.length_m / 1000:.2f} / {route.accident_count}")
            if name not in baseline:
                short = find_route(graph, origin, dest, alpha=0)
                baseline[name] = f"{short.length_m / 1000:.2f} / {short.accident_count}"
    for name, cells in rows.items():
        print(f"{name:<14}{baseline[name]:>16}" + "".join(f"{c:>22}" for c in cells))


if __name__ == "__main__":
    main()
