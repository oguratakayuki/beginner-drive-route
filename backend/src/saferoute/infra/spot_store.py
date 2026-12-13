"""練習シーンの候補地を DB（PostGIS）に保存し、読む（waypoints.CandidateFinder の DB 版）。

  保存：spots.find_spots で選んだ候補地を practice_spots に入れ替える（save_spots）
  読む：ルートの出発地・到着地の近くの候補を集める（DbCandidateFinder）

経由地を選ぶ計算（waypoints.py）は DB を知らない。このファイルが SQL を持ち、
読んだ候補地を waypoints.pick_candidates に渡して、交差点に対応づけてもらう。

    DbCandidateFinder.find ─▶ SQL（直線の寄り道が小さい順）─▶ pick_candidates ─▶ Candidate の一覧
"""

from sqlalchemy import insert, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from saferoute.core.routing import NodeIndex
from saferoute.core.spots import PracticeSpot
from saferoute.core.waypoints import (
    CANDIDATES_PER_SCENE,
    Candidate,
    CandidateSourceError,
    LatLon,
    NearbySpot,
    pick_candidates,
)
from saferoute.infra.db import SRID, Spot

# ===========================================================================
# 候補地の保存（scripts/fetch_spots.py から使う）
# ===========================================================================


def save_spots(session: Session, spots: list[PracticeSpot]) -> None:
    """候補地を DB に入れ替える（前回の分は消す）。"""
    session.execute(text("TRUNCATE practice_spots RESTART IDENTITY"))
    if not spots:
        return
    rows = [
        {
            "kind": s.kind,
            "osm_type": s.osm_type,
            "osm_id": s.osm_id,
            "name": s.name,
            "area_m2": s.area_m2,
            "geom": f"SRID={SRID};POINT({s.lon} {s.lat})",  # (経度 緯度) の順
            "tags": s.tags,
        }
        for s in spots
    ]
    # 1件に7個の値があるので、数千件をまとめると1回の値の数の上限（65,535個）を超えうる。
    # 5,000件（35,000個）ずつに分けて入れる
    for start in range(0, len(rows), 5000):
        session.execute(insert(Spot), rows[start : start + 5000])


# ===========================================================================
# 候補の読み込み（API から使う）
# ===========================================================================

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
        """シーン1つ分の候補を、寄り道が小さそうな順に最大 CANDIDATES_PER_SCENE 件返す。

        DB を読めないときは、SQLAlchemy の例外を CandidateSourceError に変えて投げる
        （呼ぶ側が DB のライブラリを知らずに済むように。元の例外は from で残す）。
        """
        params = {
            "kind": kind,
            "o_lat": origin[0],
            "o_lon": origin[1],
            "d_lat": destination[0],
            "d_lon": destination[1],
            "limit": CANDIDATES_PER_SCENE * 3,
        }
        try:
            # .all() で、ここで全行を読み切る（読みながら接続が切れても、この try で捕まえる）
            rows = self._session.execute(text(_NEARBY_SQL), params).all()
        except SQLAlchemyError as error:
            raise CandidateSourceError("練習シーンの候補地を DB から読めませんでした") from error
        spots = (NearbySpot(row.id, row.name, row.lat, row.lon, row.area_m2) for row in rows)
        return pick_candidates(spots, self._index, kind)
