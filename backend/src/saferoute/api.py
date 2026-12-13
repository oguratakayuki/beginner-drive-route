"""ルートを返す Web API（FastAPI）。

起動（backend ディレクトリで）:
  uv run uvicorn saferoute.api:app --reload --port 8000

  saferoute.api:app は「saferoute/api.py の中の app という変数」の意味。
  --reload はファイルを保存するたびに自動で再起動する（開発用）。

エンドポイント:
  GET /api/route?from=33.5806,130.3776&to=33.5916,130.3988&alpha=2
  GET /api/route?...&scenes=convenience,turnaround … 練習シーンの経由地を通るルート
  GET /api/area … 対象エリア（福岡県）の境界線。画面に枠として描く
  GET /docs … FastAPI が型ヒントから自動生成する API の説明ページ（ブラウザで試せる）

[FastAPI の考え方（Ruby との対比）]
- `@app.get("/api/route")` を付けた関数が、そのパスの処理になる（Sinatra の get "/api/route" do）。
- 関数の引数に型ヒントを書くと、クエリ文字列をその型に変換・検証してから渡してくれる。
  検証に失敗すると、関数は呼ばれずに 422 エラーが自動で返る。
- `Depends(関数)` は「この引数の値は、その関数を呼んで用意する」という指定（依存性の注入）。
  テストでは差し替えられるので、本物の道路データなしで API を確かめられる。
"""

# contextlib.asynccontextmanager は「前処理 → yield → 後処理」の形の関数を作るデコレータ。
# Ruby で言えば、ブロックを yield する前後に処理を書くメソッドに近い。
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import cache

# Annotated[型, 追加情報] は、型ヒントに FastAPI 向けの情報（Query の検証など）を添える書き方。
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from saferoute.accident_risk import attach_accidents
from saferoute.db import make_engine
from saferoute.export import GeoJSON
from saferoute.fetch import load_area, load_graph
from saferoute.routing import DEFAULT_ALPHA
from saferoute.scoring import score_graph
from saferoute.service import (
    MAX_ALPHA,
    CandidateFinder,
    RoadNetwork,
    RouteRequestError,
    parse_latlon,
    plan_route,
    plan_to_geojson,
)
from saferoute.waypoints import find_candidates


# lifespan：サーバーの起動時と終了時に1回だけ実行する処理。
# 道路グラフの読み込み（約2秒）・事故件数の読み込み・スコア付与（約4秒）は時間がかかるので、
# リクエストごとではなく起動時に1回だけ行い、app.state（アプリ全体で共有する入れ物）に置いておく。
# 事故件数は DB から読む。DB が動いていなければ、事故を考慮せずに起動する（attach_accidents）。
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    graph = load_graph()
    attach_accidents(graph)  # スコアの計算（score_graph）より前に書き込んでおく
    app.state.network = RoadNetwork.build(score_graph(graph), load_area())
    yield  # ここでサーバーが動き続ける。yield の後に書いた処理は終了時に実行される


app = FastAPI(title="初心者ドライバー向け練習ルート API", lifespan=lifespan)


def get_network(request: Request) -> RoadNetwork:
    """起動時に用意した道路グラフ一式を返す（Depends で各エンドポイントに渡す）。

    テストでは app.dependency_overrides[get_network] で小さなグラフに差し替える。
    """
    return request.app.state.network


# @cache：最初の呼び出しの結果を覚えて、2回目からはそれを返す（Ruby の @engine ||= ...）。
# Engine は接続プールを持つので、リクエストごとに作らず1つを使い回す。
@cache
def _engine() -> Engine:
    return make_engine()


def get_candidate_finder(
    network: Annotated[RoadNetwork, Depends(get_network)],
) -> CandidateFinder:
    """練習シーンの候補を DB から集める関数を返す（Depends で get_route に渡す）。

    DB に接続するのは、練習シーンを指定して、この関数が実際に呼ばれたときだけ。
    テストでは app.dependency_overrides で、手で作った候補を返す関数に差し替える。
    """

    def find(kind: str, origin: tuple[float, float], destination: tuple[float, float]):
        with Session(_engine()) as session:
            return find_candidates(session, network.index, kind, origin, destination)

    return find


@app.get("/api/route")
def get_route(
    # 型ヒントの中に検証のルールを書く。
    # alias="from"：URL では ?from=... だが、from は Python の予約語なので引数名は origin にする。
    origin: Annotated[str, Query(alias="from", description="出発地 '緯度,経度'")],
    destination: Annotated[str, Query(alias="to", description="到着地 '緯度,経度'")],
    network: Annotated[RoadNetwork, Depends(get_network)],
    finder: Annotated[CandidateFinder, Depends(get_candidate_finder)],
    # ge / le は「以上 / 以下」。範囲外なら関数が呼ばれる前に 422 エラーが返る。
    alpha: Annotated[
        float, Query(ge=0, le=MAX_ALPHA, description="リスク回避度 α")
    ] = DEFAULT_ALPHA,
    scenes: Annotated[
        str, Query(description="練習シーン（カンマ区切り）: convenience, turnaround")
    ] = "",
) -> dict[str, GeoJSON]:
    """ルート・比較用の最短経路・要注意ポイントを、GeoJSON 3つにまとめて返す。

    `def`（async なし）で書いているので、FastAPI は別スレッドで実行する。
    経路探索は CPU を使う同期処理なので、この方がサーバー全体を止めずに済む。
    グラフは読むだけで書き換えないので、複数のリクエストから同時に使っても安全。
    """
    # "convenience,turnaround" → ["convenience", "turnaround"]（空の部分は捨てる）
    scene_list = [s for s in scenes.split(",") if s]
    try:
        plan = plan_route(
            network,
            parse_latlon(origin),
            parse_latlon(destination),
            alpha,
            scenes=scene_list,
            find_candidates=finder,
        )
    except RouteRequestError as error:
        # 入力が原因のエラーは 400 にし、日本語のメッセージを {"detail": "..."} として返す。
        raise HTTPException(status_code=400, detail=str(error)) from error
    except SQLAlchemyError as error:
        # 練習シーンの候補は DB から読む。DB が止まっていれば 503（一時的に使えない）にする
        raise HTTPException(
            status_code=503,
            detail="練習シーンの候補地を読み込めませんでした（DB に接続できません）",
        ) from error
    # 辞書を返すと、FastAPI が JSON に変換してレスポンスにする（Rails の render json: に相当）。
    return plan_to_geojson(network.graph, plan)


@app.get("/api/area")
def get_area(network: Annotated[RoadNetwork, Depends(get_network)]) -> GeoJSON:
    """対象エリアの境界線（簡略化した GeoJSON の Feature）を返す。

    ステップ3a までは frontend にも範囲の数値を書いていたが、県の境界は複雑な形なので、
    backend の値を1か所の正として、画面はここから読む。
    """
    return network.area.outline_geojson()
