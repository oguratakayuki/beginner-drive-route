"""事故データの入出力：CSV の読み込み・DB への保存と、事故件数の DB からの読み込み。

  取り込み（scripts/import_accidents.py）:
    read_rows（CSV）─▶ parse_row（計算。accidents.py）─▶ upsert_accidents（DB）
  API の起動時（network.load_network）:
    attach_accidents ─▶ load_accident_counts（DB）─▶ apply_accident_counts（計算。accident_risk.py）

DB が起動していない・まだ取り込んでいないときは、事故データなしで続ける。
事故データがなくても、道路の種別・車線数だけでルートは作れるようにするため。
"""

import csv
import logging
from collections.abc import Iterable, Iterator
from pathlib import Path

import networkx as nx
from sqlalchemy import func, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.orm import Session

from saferoute.core.accident_risk import AccidentCounts, apply_accident_counts, coverage
from saferoute.core.accidents import CSV_ENCODING, AccidentRecord
from saferoute.infra.db import SRID, Accident, make_engine

# logging は Ruby の Logger に当たる。モジュールごとに名前付きのロガーを作るのが慣習。
logger = logging.getLogger(__name__)


# ===========================================================================
# 取り込み（CSV → DB）
# ===========================================================================


def read_rows(path: Path) -> Iterator[dict[str, str]]:
    """CSV を1行ずつ「見出し → 値」の辞書として返す。

    Iterator を返す関数（yield を使う関数）は、呼び出し側が for で回したときに1行ずつ読む。
    ファイル全体（約60MB）を一度にメモリに載せない（Ruby の Enumerator / CSV.foreach と同じ）。
    newline="" は csv モジュールの決まりごと（改行の扱いを csv に任せる）。
    """
    with open(path, encoding=CSV_ENCODING, newline="") as f:
        # DictReader は1行目を見出しとして、各行を {見出し: 値} の辞書にする
        # （Ruby の CSV.foreach(path, headers: true) の row.to_h）
        yield from csv.DictReader(f)


def upsert_accidents(session: Session, records: Iterable[AccidentRecord]) -> int:
    """事故を DB に保存する。同じ事故（年・都道府県・警察署・本票番号）があれば上書きする。

    INSERT ... ON CONFLICT DO UPDATE（PostgreSQL の upsert）を使う。
    Rails の upsert_all(..., unique_by: :uq_accidents_report) に相当する。
    戻り値は渡した件数。commit は呼び出し側で行う。
    """
    values = [
        {
            "year": r.year,
            "pref_code": r.pref_code,
            "station_code": r.station_code,
            "report_no": r.report_no,
            "occurred_at": r.occurred_at,
            "severity": r.severity,
            "deaths": r.deaths,
            "injuries": r.injuries,
            "road_shape": r.road_shape,
            "accident_type": r.accident_type,
            # PostGIS の点。ST_MakePoint は (経度, 緯度) の順
            "geom": func.ST_SetSRID(func.ST_MakePoint(r.lon, r.lat), SRID),
            "raw": r.raw,
        }
        for r in records
    ]
    if not values:
        return 0
    statement = insert(Accident).values(values)
    # excluded は「今回入れようとした値」（SQL の EXCLUDED）。キー以外の列をすべて新しい値にする
    updated = {
        column: statement.excluded[column]
        for column in values[0]
        if column not in ("year", "pref_code", "station_code", "report_no")
    }
    session.execute(statement.on_conflict_do_update(constraint="uq_accidents_report", set_=updated))
    return len(values)


# ===========================================================================
# 事故件数の読み込み（DB → グラフ）
# ===========================================================================


def load_accident_counts(session: Session) -> AccidentCounts:
    """accident_assignments を集計して、場所ごとの件数を読み込む。"""
    first_year, last_year = session.execute(
        text("SELECT min(year), max(year) FROM accidents")
    ).one()
    nodes = session.execute(
        text(
            "SELECT node_id, count(*) FROM accident_assignments"
            " WHERE target = 'node' GROUP BY node_id"
        )
    )
    edges = session.execute(
        text(
            "SELECT u, v, key, count(*) FROM accident_assignments"
            " WHERE target = 'edge' GROUP BY u, v, key"
        )
    )
    return AccidentCounts(
        first_year=first_year,
        last_year=last_year,
        # 辞書内包表記（Ruby の rows.to_h { |id, n| [id, n] }）
        nodes={node_id: n for node_id, n in nodes},
        edges={(u, v, key): n for u, v, key, n in edges},
    )


# 割り当て済みの事故のうち、今の道路グラフに見つかる割合がこれ未満なら警告する。
# 道路グラフを OSM から取り直すと、新しい交差点・形の変わった区間の分が少し欠ける。
# 5% 以上欠けていたら、割り当てをやり直した方がよい
MIN_COVERAGE = 0.95


def attach_accidents(graph: nx.MultiDiGraph) -> bool:
    """DB から事故件数を読み込み、グラフに書き込む。成功したら True。

    次のときは、警告を出して False を返す（グラフは変更しない）。
    事故データなしでも、道路の種別・車線数だけでルートは作れるようにするため。
      - DB が起動していない・まだ取り込んでいない
      - 割り当てが今の道路グラフとまったく合わない（平滑化の前提を求められない）
    割り当ての一部が今の道路グラフに見つからないときは、書き込んだうえで警告する。
    """
    try:
        with Session(make_engine()) as session:
            counts = load_accident_counts(session)
    # OperationalError: DB に接続できない、ProgrammingError: テーブルがない
    except (OperationalError, ProgrammingError) as error:
        logger.warning("事故データを読み込めませんでした（事故を考慮しません）: %s", error)
        return False
    if counts.first_year is None or not (counts.nodes or counts.edges):
        logger.warning(
            "事故の割り当てがありません（scripts/assign_accidents.py を実行してください）"
        )
        return False

    found = coverage(graph, counts)
    if min(found.nodes, found.edges) < MIN_COVERAGE:
        logger.warning(
            "事故の割り当てのうち、今の道路グラフに見つかったのは 交差点 %.0f%%・区間 %.0f%% です。"
            "scripts/assign_accidents.py --reload-roads で割り当てをやり直してください",
            found.nodes * 100,
            found.edges * 100,
        )
    try:
        apply_accident_counts(graph, counts)
    except ValueError as error:  # 今のグラフに事故が1件も見つからない
        logger.warning("事故データをグラフに書き込めませんでした（事故を考慮しません）: %s", error)
        return False
    return True
