"""練習シーンの候補地を DB（PostGIS）から読む（waypoints.CandidateFinder の DB 版）。

経由地を選ぶ計算（waypoints.py）は DB を知らない。このファイルが SQL を持ち、
読んだ候補地を waypoints.pick_candidates に渡して、交差点に対応づけてもらう。

    DbCandidateFinder.find ─▶ SQL（直線の寄り道が小さい順）─▶ pick_candidates ─▶ Candidate の一覧
"""

from sqlalchemy import text
from sqlalchemy.orm import Session

from saferoute.routing import NodeIndex
from saferoute.waypoints import (
    CANDIDATES_PER_SCENE,
    Candidate,
    LatLon,
    NearbySpot,
    pick_candidates,
)

# 直線距離で近い順に並べる SQL。::geography でメートル単位の距離にする（機能12 と同じ）。
# 同じ交差点に寄る候補が重なることがあるので、K の3倍を取ってから重複を除く
_NEARBY_SQL = """
SELECT id, name, area_m2, ST_Y(geom) AS lat, ST_X(geom) AS lon
FROM practice_spots
WHERE kind = :kind
ORDER BY ST_Distance(geom::geography, ST_SetSRID(ST_MakePoint(:o_lon, :o_lat), 4326)::geography)
       + ST_Distance(geom::geography, ST_SetSRID(ST_MakePoint(:d_lon, :d_lat), 4326)::geography)
LIMIT :limit
"""


class DbCandidateFinder:
    """練習シーンの候補を、DB の practice_spots から集める。

    waypoints.CandidateFinder（Protocol）を継承はしていないが、同じ find メソッドを持つので、
    CandidateFinder として service に渡せる。
    """

    def __init__(self, session: Session, index: NodeIndex) -> None:
        self._session = session
        self._index = index

    def find(self, kind: str, origin: LatLon, destination: LatLon) -> list[Candidate]:
        """シーン1つ分の候補を、寄り道が小さそうな順に最大 CANDIDATES_PER_SCENE 件返す。"""
        rows = self._session.execute(
            text(_NEARBY_SQL),
            {
                "kind": kind,
                "o_lat": origin[0],
                "o_lon": origin[1],
                "d_lat": destination[0],
                "d_lon": destination[1],
                "limit": CANDIDATES_PER_SCENE * 3,
            },
        )
        spots = (NearbySpot(row.id, row.name, row.lat, row.lon, row.area_m2) for row in rows)
        return pick_candidates(spots, self._index, kind)
