"""α（リスク回避度）を変えたときに、ルートがどう変わるかを比較するスクリプト。

「何 m 遠回りすると、幹線道路をどれだけ避けられるか」を表にして、
α の初期値を決める材料にする。

実行: uv run python scripts/compare_alpha.py
"""

from saferoute.app.network import load_network
from saferoute.core.routing import find_route, nearest_node

# 比較用の出発地・目的地（名前, 緯度, 経度）のタプル。駅周辺のおおよその位置。
ORIGIN = ("六本松駅付近", 33.5806, 130.3776)
DESTINATION = ("天神駅付近", 33.5916, 130.3988)

ALPHAS = [0, 0.5, 1, 2, 3, 5]


def main() -> None:
    # ステップ1の分析（道路の種別・車線数だけ）を再現するため、事故は考慮しない
    graph = load_network(with_accidents=False).graph
    # ORIGIN[1] は緯度、ORIGIN[2] は経度（タプルの添字は0始まり）。
    origin = nearest_node(graph, ORIGIN[1], ORIGIN[2])
    destination = nearest_node(graph, DESTINATION[1], DESTINATION[2])
    print(f"{ORIGIN[0]} → {DESTINATION[0]}\n")

    baseline = find_route(graph, origin, destination, alpha=0)
    # f-string の書式指定で表の列をそろえている。
    #   :>4    … 4文字幅で右寄せ（Ruby の rjust(4)）
    #   :>8.0f … 8文字幅で右寄せ、小数点以下0桁
    #   :>+7.0% … 7文字幅で右寄せ、符号付きパーセント
    print(f"{'α':>4} {'距離(m)':>8} {'遠回り':>7} {'平均risk':>8} {'高risk区間(m)':>13}")
    for alpha in ALPHAS:
        route = find_route(graph, origin, destination, alpha)
        detour = route.length_m / baseline.length_m - 1
        # 隣り合う f-string は自動で1つの文字列に連結される（長い行を分けるための書き方）。
        print(
            f"{alpha:>4} {route.length_m:>8.0f} {detour:>+7.0%} "
            f"{route.mean_risk:>8.2f} {route.high_risk_length_m:>13.0f}"
        )


if __name__ == "__main__":
    main()
