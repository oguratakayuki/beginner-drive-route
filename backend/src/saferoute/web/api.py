"""ルートを返す Web API（FastAPI）。

起動（backend ディレクトリで）:
  uv run uvicorn saferoute.web.api:app --reload --port 8000

  saferoute.web.api:app は「saferoute/api.py の中の app という変数」の意味。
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
import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from functools import cache

# Annotated[型, 追加情報] は、型ヒントに FastAPI 向けの情報（Query の検証など）を添える書き方。
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from saferoute.app.network import RoadNetwork, load_network
from saferoute.app.service import (
    MAX_ALPHA,
    RouteRequestError,
    parse_latlon,
    plan_route,
)
from saferoute.core.routing import DEFAULT_ALPHA
from saferoute.core.waypoints import CandidateFinder, CandidateSourceError
from saferoute.infra.db import make_engine
from saferoute.infra.spot_store import DbCandidateFinder
from saferoute.web.export import GeoJSON, plan_to_geojson
from saferoute.web.schemas import AreaOutline, ErrorResponse, RouteResponse


# lifespan：サーバーの起動時と終了時に1回だけ実行する処理。
# 道路グラフの読み込み（約2秒）・事故件数の読み込み・スコア付与（約4秒）は時間がかかるので、
# リクエストごとではなく起動時に1回だけ行い、app.state（アプリ全体で共有する入れ物）に置いておく。
# 組み立ての順番（事故 → スコア）は load_network（network.py）にまとめてある。
# 事故件数は DB から読む。DB が動いていなければ、事故を考慮せずに起動する。
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # saferoute の警告（事故データを読めなかった、など）を、uvicorn のログと同じ形で出す。
    # 設定しないと、ロガーの名前や重要度なしの文面だけが出て、見落としやすい
    logging.basicConfig(level=logging.INFO, format="%(levelname)s:     %(name)s - %(message)s")
    app.state.network = load_network()
    yield  # ここでサーバーが動き続ける。yield の後に書いた処理は終了時に実行される


app = FastAPI(title="初心者ドライバー向け練習ルート API", lifespan=lifespan)

UNEXPECTED_ERROR_MESSAGE = "サーバーで想定外のエラーが起きました。時間をおいてやり直してください"


# @app.exception_handler(例外の型)：どこでも捕まえなかった例外を、ここで応答に変える
# （Rails の rescue_from に相当）。Exception はすべての例外の親なので「想定外のすべて」を受ける。
# 既定では 500 と英語の文字列 "Internal Server Error" が返るので、画面が読める
# {"detail": "日本語"} の形にそろえる。例外の詳細（スタックトレース）は利用者には見せず、
# この関数の後でサーバーのログに出る（FastAPI がこの例外を投げ直すため）。
@app.exception_handler(Exception)
async def handle_unexpected_error(request: Request, error: Exception) -> JSONResponse:
    return JSONResponse(status_code=500, content={"detail": UNEXPECTED_ERROR_MESSAGE})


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
) -> Iterator[CandidateFinder]:
    """練習シーンの候補を DB から集めるもの（DbCandidateFinder）を、get_route に渡す。

    yield を使う依存は「前処理 → yield で値を渡す → リクエストが終わったら後処理」になる。
    ここでは with で開いた Session を、リクエストの終わりに閉じる。
    Session は最初に SQL を実行するまで DB に接続しないので、練習シーンを指定しなければ接続しない。
    テストでは app.dependency_overrides で、手で作った候補を返す偽物に差し替える。
    """
    with Session(_engine()) as session:
        yield DbCandidateFinder(session, network.index)


# エラーの応答の形を OpenAPI に載せる（422 は FastAPI が自動で載せる）
ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorResponse, "description": "入力が原因でルートを作れない（理由は日本語）"},
    500: {"model": ErrorResponse, "description": "想定外のエラー"},
}


# response_model：応答の型。返した辞書をこの型で検証してから返し、OpenAPI にも載せる。
# responses：正常以外の応答の型（OpenAPI に載せるだけ）。
@app.get(
    "/api/route",
    response_model=RouteResponse,
    responses={
        **ERROR_RESPONSES,  # ** は辞書の展開（Ruby の **hash）
        503: {"model": ErrorResponse, "description": "練習シーンの候補地を DB から読めない"},
    },
)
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
    """ルート・比較用の最短経路・要注意ポイント・経由地を、GeoJSON 4つにまとめて返す。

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
            finder=finder,
        )
    except RouteRequestError as error:
        # 入力が原因のエラーは 400 にし、日本語のメッセージを {"detail": "..."} として返す。
        raise HTTPException(status_code=400, detail=str(error)) from error
    except CandidateSourceError as error:
        # 練習シーンの候補は DB から読む。DB が止まっていれば 503（一時的に使えない）にする。
        # DB のライブラリ（SQLAlchemy）の例外は、infra（spot_store）でこの例外に変えてある
        raise HTTPException(
            status_code=503,
            detail="練習シーンの候補地を読み込めませんでした（DB に接続できません）",
        ) from error
    # 辞書を返すと、FastAPI が JSON に変換してレスポンスにする（Rails の render json: に相当）。
    return plan_to_geojson(network.graph, plan)


@app.get("/api/area", response_model=AreaOutline, responses=ERROR_RESPONSES)
def get_area(network: Annotated[RoadNetwork, Depends(get_network)]) -> GeoJSON:
    """対象エリアの境界線（簡略化した GeoJSON の Feature）を返す。

    ステップ3a までは frontend にも範囲の数値を書いていたが、県の境界は複雑な形なので、
    backend の値を1か所の正として、画面はここから読む。
    """
    return network.area.outline_geojson()
