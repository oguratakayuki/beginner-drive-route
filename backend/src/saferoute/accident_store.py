"""事故件数を DB から読み込み、グラフに書き込む（平滑化の計算は accident_risk.py）。

    attach_accidents ─▶ load_accident_counts（DB）─▶ apply_accident_counts（計算。accident_risk.py）

DB が起動していない・まだ取り込んでいないときは、事故データなしで続ける。
事故データがなくても、道路の種別・車線数だけでルートは作れるようにするため。
"""

import logging

import networkx as nx
from sqlalchemy import text
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.orm import Session

from saferoute.accident_risk import AccidentCounts, apply_accident_counts
from saferoute.db import make_engine

# logging は Ruby の Logger に当たる。モジュールごとに名前付きのロガーを作るのが慣習。
logger = logging.getLogger(__name__)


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


def attach_accidents(graph: nx.MultiDiGraph) -> bool:
    """DB から事故件数を読み込み、グラフに書き込む。成功したら True。

    DB が起動していない・まだ取り込んでいないときは、警告を出して False を返す
    （事故データなしでも、道路の種別・車線数だけでルートは作れるようにするため）。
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
    apply_accident_counts(graph, counts)
    return True
