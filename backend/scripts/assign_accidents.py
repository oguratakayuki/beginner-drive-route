"""事故を最寄りの交差点・道路区間に割り当て、結果と距離の分布を表示する（設計書 step3 §5.2 ②）。

割り当てのルール（距離の上限など）は saferoute/road_store.py の定数を参照。

使い方（backend ディレクトリで。先に import_accidents.py で事故を取り込んでおく）:
  uv run python scripts/assign_accidents.py                 # 道路が空なら登録してから割り当て
  uv run python scripts/assign_accidents.py --reload-roads  # 道路を登録し直してから割り当て

道路データ（GraphML / pickle）を取得し直したときは --reload-roads を付ける。
"""

import argparse
import time

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from saferoute.infra.db import Accident, RoadEdge, make_engine
from saferoute.infra.fetch import load_graph
from saferoute.infra.road_store import assign_accidents, load_roads

# 割り当て先・道路形状ごとの距離の分布（パーセンタイル）。しきい値が妥当かを見るために表示する。
#   percentile_cont(0.9) … 小さい方から 90% の位置の値（9割の事故はこの距離以内）
SUMMARY_SQL = """
SELECT s.target,
       a.road_shape,
       count(*) AS n,
       percentile_cont(ARRAY[0.5, 0.9, 0.95, 0.99]) WITHIN GROUP (ORDER BY s.distance_m) AS p,
       max(s.distance_m) AS max
FROM accident_assignments s JOIN accidents a ON a.id = s.accident_id
GROUP BY s.target, a.road_shape
ORDER BY s.target, n DESC
"""

# 割り当てなかった事故の、道路形状ごとの件数
UNASSIGNED_SQL = """
SELECT a.road_shape, count(*) AS n
FROM accidents a
WHERE NOT EXISTS (SELECT 1 FROM accident_assignments s WHERE s.accident_id = a.id)
GROUP BY a.road_shape
ORDER BY n DESC
"""

ROAD_SHAPE_LABEL = {
    "01": "交差点",
    "31": "環状交差点",
    "07": "交差点付近",
    "37": "環状交差点付近",
    "11": "トンネル",
    "12": "橋",
    "13": "カーブ・屈折",
    "14": "単路その他",
    "21": "踏切（第一種）",
    "22": "踏切（第三種）",
    "23": "踏切（第四種）",
    "00": "一般交通の場所",
}


def main() -> None:
    parser = argparse.ArgumentParser(description="事故を交差点・道路区間に割り当てる")
    # action="store_true"：付けると True、付けなければ False になるフラグ
    parser.add_argument("--reload-roads", action="store_true", help="道路を登録し直す")
    args = parser.parse_args()

    engine = make_engine()
    with Session(engine) as session:
        has_roads = session.scalar(select(func.count()).select_from(RoadEdge)) > 0
        if args.reload_roads or not has_roads:
            # 経過時間を測るための時刻（Ruby の Process.clock_gettime）
            started = time.perf_counter()
            nodes, edges = load_roads(session, load_graph())
            session.commit()
            elapsed = time.perf_counter() - started
            print(f"道路を登録：ノード {nodes:,}、区間 {edges:,}（{elapsed:.0f}秒）")

        started = time.perf_counter()
        assigned = assign_accidents(session)
        session.commit()
        total = session.scalar(select(func.count()).select_from(Accident))
        rest = total - assigned["node"] - assigned["edge"]
        print(
            f"割り当て（{time.perf_counter() - started:.0f}秒）：交差点 {assigned['node']:,}件、"
            f"道路区間 {assigned['edge']:,}件、割り当てなし {rest:,}件（全 {total:,}件）"
        )
        print("\n割り当てなしの内訳")
        for road_shape, n in session.execute(text(UNASSIGNED_SQL)):
            print(f"  {ROAD_SHAPE_LABEL.get(road_shape, road_shape)}：{n:,}件")

        print(f"\n{'先':<4} {'道路形状':<10} {'件数':>7} {'中央値':>6}", end="")
        print(f" {'90%':>6} {'95%':>6} {'99%':>7} {'最大':>8}")
        for row in session.execute(text(SUMMARY_SQL)):
            p50, p90, p95, p99 = row.p
            label = ROAD_SHAPE_LABEL.get(row.road_shape, row.road_shape)
            print(
                f"{row.target:<4} {label:<10} {row.n:>7,} {p50:>5.1f}m {p90:>5.1f}m"
                f" {p95:>5.1f}m {p99:>6.1f}m {row.max:>7.0f}m"
            )


if __name__ == "__main__":
    main()
