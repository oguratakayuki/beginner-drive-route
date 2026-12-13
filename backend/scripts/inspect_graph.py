"""取得した道路グラフの中身を確認するスクリプト。

リスクスコアの重み付けを決める前に、対象エリアに
どんな道路属性がどれくらい存在するか（＝欠損の多さ）を把握するために使う。

実行: uv run python scripts/inspect_graph.py
"""

# Counter は「要素ごとの出現回数」を数える辞書（Ruby の Array#tally の結果に近い）。
from collections import Counter

from saferoute.infra.fetch import load_graph

TAGS_TO_INSPECT = ["highway", "lanes", "oneway", "maxspeed", "junction", "lit"]


def main() -> None:
    graph = load_graph()
    print(f"ノード数（交差点など）: {graph.number_of_nodes()}")
    print(f"エッジ数（有向の道路区間）: {graph.number_of_edges()}")

    # graph.edges(data=True) は (始点, 終点, 属性辞書) の3つ組。属性辞書だけを集めている。
    # Ruby の graph.edges.map { |_, _, data| data } と同じ。
    edges = [data for _, _, data in graph.edges(data=True)]
    for tag in TAGS_TO_INSPECT:
        # 区間が統合された結果、値がリストになっている場合があるので文字列化して数える。
        # タグがないエッジは "（欠損）" として数える。
        # Ruby の edges.map { |e| e.fetch(tag, "（欠損）").to_s }.tally に相当。
        counter = Counter(str(e.get(tag, "（欠損）")) for e in edges)
        missing_rate = counter.get("（欠損）", 0) / len(edges)
        # :.0% は「パーセント表示・小数点以下0桁」（0.66 → "66%"）。
        print(f"\n[{tag}] 欠損率 {missing_rate:.0%}")
        # most_common(8) は「多い順に上位8件」を (値, 件数) のタプルで返す
        # （Ruby の tally.sort_by { -_2 }.first(8)）。
        for value, count in counter.most_common(8):
            # :<30 は「30文字幅で左寄せ」（Ruby の value.ljust(30)）。
            print(f"  {value:<30} {count}")


if __name__ == "__main__":
    main()
