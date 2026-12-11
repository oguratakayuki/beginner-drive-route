"""取得した道路グラフの中身を確認するスクリプト。

リスクスコアの重み付けを決める前に、対象エリアに
どんな道路属性がどれくらい存在するか（＝欠損の多さ）を把握するために使う。

実行: uv run python scripts/inspect_graph.py
"""

from collections import Counter

from saferoute.fetch import load_graph

TAGS_TO_INSPECT = ["highway", "lanes", "oneway", "maxspeed", "junction", "lit"]


def main() -> None:
    graph = load_graph()
    print(f"ノード数（交差点など）: {graph.number_of_nodes()}")
    print(f"エッジ数（有向の道路区間）: {graph.number_of_edges()}")

    edges = [data for _, _, data in graph.edges(data=True)]
    for tag in TAGS_TO_INSPECT:
        # 区間が統合された結果、値がリストになっている場合があるので文字列化して数える
        counter = Counter(str(e.get(tag, "（欠損）")) for e in edges)
        missing_rate = counter.get("（欠損）", 0) / len(edges)
        print(f"\n[{tag}] 欠損率 {missing_rate:.0%}")
        for value, count in counter.most_common(8):
            print(f"  {value:<30} {count}")


if __name__ == "__main__":
    main()
