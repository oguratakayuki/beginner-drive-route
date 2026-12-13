"""spot_store（練習シーンの候補地を DB に保存し、読む）のテスト。

最後の1件以外は Docker の DB が必要。

[このファイルが担保すること]
- 保存し直すと、前回の候補が消えて今回の分だけになること
- 直線の寄り道（出発地からの距離 ＋ 到着地までの距離）が小さい順に読むこと
- 読んだ候補地を交差点に対応づけ、同じ交差点の候補と、道路から遠い候補を除くこと
  （除き方そのものは test_waypoints.py の pick_candidates で確かめている。
   ここでは SQL の並び順と、つなぎ込みを確かめる）
- DB を読めないときは、DB のライブラリの例外ではなく CandidateSourceError にすること
"""

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from saferoute.core.routing import NodeIndex
from saferoute.core.spots import PracticeSpot
from saferoute.core.waypoints import CandidateSourceError
from saferoute.infra.db import Spot
from saferoute.infra.spot_store import DbCandidateFinder, save_spots

from conftest import CENTER, EAST


def spot(osm_id: int, lat: float, lon: float) -> PracticeSpot:
    return PracticeSpot(
        kind="convenience", osm_type="node", osm_id=osm_id, name=f"店{osm_id}",
        lat=lat, lon=lon, area_m2=500.0, tags={},
    )  # fmt: skip


@pytest.mark.db
def test_save_spots_replaces_previous(session):
    """保存し直すと、前回の候補が消えて今回の分だけになること。"""
    save_spots(session, [spot(1, *CENTER), spot(2, *EAST)])
    session.commit()
    save_spots(session, [spot(3, *EAST)])
    session.commit()

    assert session.scalar(select(func.count()).select_from(Spot)) == 1
    saved = session.scalars(select(Spot)).one()
    assert (saved.kind, saved.osm_id) == ("convenience", 3)


@pytest.mark.db
def test_find_orders_by_detour_and_dedupes(session, area_graph):
    """直線の寄り道が小さい順に並べ、同じ交差点の候補と、道路から遠い候補を除くこと。

    area_graph の 1（南）→ 3（東）に対して（直線で 1→3 は約145m）:
      店3 … 交差点 3 の 22m 北 → 寄り道（直線）約 +37m → 1番目
      店1 … 十字路 2 の 11m 北 → 約 +71m → 2番目
      店2 … 十字路 2 の 19m 西。店1 と同じ十字路 2 に寄ることになり、寄り道は大きい → 除く
      店4 … どの交差点からも 1km 以上離れている → 除く
    保存する順番は、並び順と変えてある（SQL が並べ替えていることを確かめるため）。
    """
    save_spots(
        session,
        [
            spot(1, CENTER[0] + 0.0001, CENTER[1]),
            spot(2, CENTER[0], CENTER[1] - 0.0002),
            spot(3, EAST[0] + 0.0002, EAST[1]),
            spot(4, CENTER[0] + 0.01, CENTER[1] + 0.01),
        ],
    )
    session.commit()

    finder = DbCandidateFinder(session, NodeIndex(area_graph))
    found = finder.find("convenience", origin=(33.584, 130.385), destination=EAST)

    assert [c.name for c in found] == ["店3", "店1"]
    assert [c.node for c in found] == [3, 2]


def test_find_without_db_raises_candidate_source_error(area_graph):
    """DB に接続できないときは、CandidateSourceError を投げること（DB は不要）。

    接続先を、誰も待ち受けていないポートにする。
    担保すること: 呼ぶ側（API）が SQLAlchemy の例外を知らずに、503 を返せること。
    """
    unreachable = create_engine("postgresql+psycopg://x:x@127.0.0.1:1/x")
    with Session(unreachable) as session:
        finder = DbCandidateFinder(session, NodeIndex(area_graph))

        with pytest.raises(CandidateSourceError):
            finder.find("convenience", origin=(33.584, 130.385), destination=EAST)
