# 9. ルート API（backend）

| 項目 | 内容 |
|---|---|
| ファイル | [`api.py`](../../backend/src/saferoute/web/api.py), [`export.py`](../../backend/src/saferoute/web/export.py)（`plan_to_geojson`）, [`schemas.py`](../../backend/src/saferoute/web/schemas.py)（応答の型）, [`service.py`](../../backend/src/saferoute/app/service.py), [`routing.py`](../../backend/src/saferoute/core/routing.py)（`NodeIndex`） |
| 入力 | `GET /api/route?from=緯度,経度&to=緯度,経度&alpha=2`（練習シーンは `&scenes=convenience,turnaround`。[機能15](15-waypoints.md)）、`GET /api/area` |
| 出力 | `{"route": GeoJSON, "baseline": GeoJSON, "cautions": GeoJSON}`（形は機能5のファイルと同じ）、県境の GeoJSON |
| 主なライブラリ | FastAPI, uvicorn |

## 目的

画面で選んだ出発地・到着地・α に対して、**その場で**ルートを計算して返します。
ステップ2までは、コマンドで事前に作った GeoJSON ファイルを画面が読むだけで、地点を変えられませんでした。

## 起動

```bash
cd backend
uv run uvicorn saferoute.web.api:app --reload --port 8000
```

- `saferoute.web.api:app` は「`saferoute/web/api.py` の中の `app` という変数」の意味です。
- `http://localhost:8000/docs` を開くと、FastAPI が型ヒントから自動で作った API の説明ページが表示され、ブラウザからそのまま試せます。
- 応答の形は `schemas.py` の Pydantic のモデルで決めています（`@app.get(..., response_model=RouteResponse)`）。FastAPI は、`export.py` が組み立てた辞書をこの型で検証してから返し、エラー（400・503・500）の形と一緒に OpenAPI に載せます。frontend の型はこの OpenAPI から自動で作ります（[データ読み込み](06-data-loading.md#型定義typests)）。

## 処理の流れ

```mermaid
flowchart TD
    req["GET /api/route?from=…&to=…&alpha=…"]:::io --> v["FastAPI：型ヒントで検証<br/>（from/to が必須、α は 0〜10 の数値）"]:::lib
    v -- 失敗 --> e422["422 エラー"]:::io
    v --> api["get_route()（api.py）"]:::own
    state[("app.state.network<br/>起動時に1回だけ用意<br/>グラフ・県境・NodeIndex")]:::io --> api
    api --> parse["parse_latlon()<br/>'緯度,経度' → 数値"]:::own
    parse --> plan["plan_route()（service.py）<br/>県内か・道路から遠すぎないか<br/>同じ交差点でないか"]:::own
    plan --> nn["NodeIndex.nearest() × 2"]:::own
    nn --> fr["find_route()：α と α=0"]:::own
    fr --> fc["find_cautions()"]:::own
    fc --> gj["plan_to_geojson()<br/>route / baseline / cautions"]:::own
    gj --> res["200：JSON"]:::io
    parse -- RouteRequestError --> e400["400 エラー<br/>{detail: 日本語の理由}"]:::io
    plan -- RouteRequestError --> e400

    classDef own fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
    classDef lib fill:#eeeeee,stroke:#888888,color:#333333
    classDef io fill:#fef3c7,stroke:#d97706,color:#78350f
```

## 主要なコード

### 処理の流れを service.py にまとめる

API（`api.py`）とコマンド（`scripts/run_route.py`）は、どちらも「入力チェック → 最寄りの交差点 → ルート探索 → 要注意ポイント」を行います。
同じ処理を2か所に書かないよう、`plan_route()` にまとめました。

`plan_route` 本体は「入力チェック → 呼び出す順番」だけが読めるようにし、チェックの中身は小さな関数に分けています（[Issue #2](https://github.com/oguratakayuki/beginner-drive-route/issues/2)）。

```python
def plan_route(network, origin, destination, alpha, scenes=(), finder=None) -> RoutePlan:
    # 1. 入力のチェック
    _check_options(alpha, scenes)              # α の範囲・知らない練習シーン
    origin_node, destination_node = _nearest_nodes(network, origin, destination)
    graph = network.graph

    # 2. ルート探索（リスクを考慮したルートと、比較用の最短経路）
    try:
        route = find_route(graph, origin_node, destination_node, alpha)
        baseline = find_route(graph, origin_node, destination_node, alpha=0)
    except nx.NetworkXNoPath:
        raise RouteRequestError("出発地から到着地へ車で行けるルートが見つかりません") from None

    # 3. 練習シーンがあれば、候補を集め（DB）、寄り方を決めて（計算）、ルートを差し替える
    if scenes:
        groups = {s: finder.find(s, origin, destination) for s in dict.fromkeys(scenes)}
        stop_plan = plan_stops(graph, origin_node, destination_node, groups, alpha)
        ...

    # 4. ルート上の要注意ポイントと、練習できる動作
    return RoutePlan(
        route=route,
        baseline=baseline,
        cautions=find_cautions(graph, route),
        skills=count_skills(graph, route),             # 練習できる動作（機能16）
        baseline_skills=count_skills(graph, baseline),
        stops=stops,
        unavailable=unavailable,
    )


def _nearest_nodes(network, origin, destination) -> tuple[int, int]:
    for label, (lat, lon) in [("出発地", origin), ("到着地", destination)]:
        if not network.area.contains(lat, lon):
            raise RouteRequestError(f"{label}が対象エリア（福岡県）の外です: {lat}, {lon}")
        nearest = network.index.nearest(lat, lon)
        if nearest.distance_m > MAX_SNAP_DISTANCE_M:   # 1km
            raise RouteRequestError(f"{label}の近くに車で通れる道路がありません（…）")
        ...
    if origin_node == destination_node:
        raise RouteRequestError("出発地と到着地が近すぎます（同じ交差点になります）")
    return origin_node, destination_node
```

練習シーンの寄り方（全部には寄れないときに1つだけ寄る、など）は `waypoints.plan_stops` が決め、service は呼ぶだけです（[機能15](15-waypoints.md)）。

計算はすべて `plan_route`（app 層の `service.py`）で済ませ、`plan_to_geojson`（web 層の `export.py`）は結果を GeoJSON の形に写すだけにしています（[Issue #4](https://github.com/oguratakayuki/beginner-drive-route/issues/4)、[ADR-001](../design/adr-001-package-layout.md)）。

- **利用者の入力が原因のエラー**は、すべて `RouteRequestError`（日本語のメッセージ付き）にそろえます。API はこれを 400 に変換するだけです。
- エリア外の地点を弾くのは、道路データがないために、最寄りの交差点がエリアの端の無関係な場所になってしまうからです。
- **道路から遠い地点も弾きます。** OSM の県の境界は海の上まで含むので、玄界灘をクリックすると「いちばん近い岸の交差点」が出発点になってしまいます。
  最寄りの交差点まで 1km を超えたらエラーにしました。山道は交差点の間が長いこともあるので、ゆとりを持たせています。

### 起動時に用意するもの（RoadNetwork・network.py）

```python
@dataclass(frozen=True)
class RoadNetwork:
    graph: nx.MultiDiGraph   # スコア付与済みの道路グラフ
    area: TargetArea         # 県の境界
    index: NodeIndex         # 最寄りの交差点を探すための下準備

    @classmethod
    def build(cls, graph, area) -> "RoadNetwork":
        return cls(graph=graph, area=area, index=NodeIndex(graph))
```

- `NodeIndex` は、全ノードの緯度・経度を NumPy の配列にしておくクラスです。配列を作るのに約0.3秒かかるので、リクエストごとではなく起動時に1回だけ作ります。探すのは1回約5ms です。
- 3つをまとめて1つの引数にしたので、API・コマンド・テストのどれからも `plan_route(network, ...)` と同じ形で呼べます。
- 組み立ては [`network.py`](../../backend/src/saferoute/app/network.py) の `load_network()` 1か所にまとめています（[Issue #10](https://github.com/oguratakayuki/beginner-drive-route/issues/10)）。
  「道路グラフ → 事故件数 → リスクスコア」の順番を間違えると、エラーにならずに事故がルートに反映されなくなるため、API とスクリプトが同じ関数を使うようにしました。

```python
def prepare_graph(graph, *, with_accidents=True):
    if with_accidents:
        attach_accidents(graph)    # 事故件数（DB）を先に書き込む
    return score_graph(graph)      # その後でスコアを付ける

def load_network(*, with_accidents=True) -> RoadNetwork:
    return RoadNetwork.build(prepare_graph(load_graph(), with_accidents=with_accidents), load_area())
```

### API（api.py）

```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.network = load_network()  # 起動時に1回だけ（network.py）
    yield

app = FastAPI(title="初心者ドライバー向け練習ルート API", lifespan=lifespan)

def get_network(request: Request) -> RoadNetwork:
    return request.app.state.network

def get_candidate_finder(network: ...) -> Iterator[CandidateFinder]:
    with Session(_engine()) as session:     # リクエストの間だけ DB のセッションを開く
        yield DbCandidateFinder(session, network.index)   # 練習シーンの候補を DB から読む（infra）

@app.get(
    "/api/route",
    response_model=RouteResponse,           # 応答の型（schemas.py）。検証して OpenAPI に載せる
    responses={**ERROR_RESPONSES, 503: {"model": ErrorResponse, ...}},
)
def get_route(
    origin: Annotated[str, Query(alias="from")],
    destination: Annotated[str, Query(alias="to")],
    network: Annotated[RoadNetwork, Depends(get_network)],
    finder: Annotated[CandidateFinder, Depends(get_candidate_finder)],
    alpha: Annotated[float, Query(ge=0, le=MAX_ALPHA)] = DEFAULT_ALPHA,
    scenes: Annotated[str, Query()] = "",   # 練習シーン（カンマ区切り）
) -> dict[str, GeoJSON]:
    scene_list = [s for s in scenes.split(",") if s]
    try:
        plan = plan_route(
            network, parse_latlon(origin), parse_latlon(destination), alpha, scenes=scene_list, finder=finder
        )
    except RouteRequestError as error:      # 入力が原因 → 400
        raise HTTPException(status_code=400, detail=str(error)) from error
    except CandidateSourceError as error:   # 候補を DB から読めない → 503
        raise HTTPException(status_code=503, detail="練習シーンの候補地を読み込めませんでした（DB に接続できません）") from error
    return plan_to_geojson(network.graph, plan)

@app.get("/api/area", response_model=AreaOutline, responses=ERROR_RESPONSES)
def get_area(network: Annotated[RoadNetwork, Depends(get_network)]) -> GeoJSON:
    return network.area.outline_geojson()   # 県境（約300点に簡略化）

@app.exception_handler(Exception)           # どこでも捕まえなかった例外 → 500（日本語の決まった文）
async def handle_unexpected_error(request: Request, error: Exception) -> JSONResponse:
    ...
```

| 書き方 | 意味 | Ruby / Rails での近いもの |
|---|---|---|
| `@app.get("/api/route")` | このパスの GET の処理 | Sinatra の `get "/api/route" do` |
| `Query(alias="from")` | URL では `from`、引数名は `origin`（`from` は Python の予約語） | `params[:from]` |
| `Query(ge=0, le=10)` | 0 以上 10 以下でなければ、関数を呼ばずに 422 を返す | モデルのバリデーション |
| `Depends(get_network)` | 引数の値を関数で用意する。テストで差し替えられる | — |
| `lifespan` | 起動時・終了時に1回だけ実行する処理 | `config/initializers` |
| 辞書を `return` | JSON に変換して返す | `render json:` |

- **グラフは起動時に1回だけ用意します。** 読み込み（約2秒）とスコア付与（約4秒）に時間がかかるので、リクエストごとに行うと遅すぎるためです。起動から受け付け開始まで約8秒、メモリは約1.4GB です。

| ルート（α=2） | 距離 | 応答時間 | 応答の大きさ |
|---|---|---|---|
| 六本松 → 天神 | 3.3km | 約0.03秒 | 29KB |
| 博多 → 久留米 | 40.5km | 約0.7秒 | 234KB |
| 小倉 → 大牟田 | 129.8km | 約1.5秒 | 704KB |

ルート（α）と最短経路（α=0）の2回探索するので、長距離では探索1回の約2倍の時間になります。
- `get_route` は `async def` ではなく `def` で書いています。経路探索は CPU を使う同期処理なので、FastAPI が別スレッドで実行する `def` のほうが、ほかのリクエストを止めません。グラフは読むだけなので、同時に使っても安全です。

### エラーの返し方

| ステータス | いつ | 本文の例 |
|---|---|---|
| 200 | 正常 | `{"route": {...}, "baseline": {...}, "cautions": {...}}` |
| 400 | service が「ルートを作れない」と判断した | `{"detail": "到着地が対象エリア（福岡県）の外です: 33.25, 130.3"}`<br/>`{"detail": "到着地の近くに車で通れる道路がありません（最寄りの交差点まで約5.0km）"}` |
| 422 | 型ヒントの検証に通らない（引数がない、α が範囲外・数値でない） | `{"detail": [{"type": "less_than_equal", ...}]}` |
| 503 | 練習シーンの候補を DB から読めない（infra が `CandidateSourceError` に変えたもの） | `{"detail": "練習シーンの候補地を読み込めませんでした（DB に接続できません）"}` |
| 500 | 想定外の例外（バグ）。`@app.exception_handler(Exception)` でまとめて受ける | `{"detail": "サーバーで想定外のエラーが起きました。時間をおいてやり直してください"}` |

画面は、`detail` が文字列のときはそのまま表示し、それ以外は「ルートを取得できませんでした（422）」と表示します。全体の方針は [例外処理の方針](../error-handling.md) にまとめています。

## 設計判断

- AI（LLM）を使わない理由、FastAPI の採用、公開方法への影響 → [設計書 step3 §2・§4](../design/step3.md)

## テスト

| ファイル | 内容 |
|---|---|
| [`test_service.py`](../../backend/tests/test_service.py) | 緯度経度の文字列の読み取り（形式の誤り4パターン）、正常系、エリア外・道路から遠い・同じ交差点・到着できない・α の範囲外 |
| [`test_api.py`](../../backend/tests/test_api.py) | `TestClient` で HTTP 経由で呼ぶ：200 の形（GeoJSON 4つと案内リスト）、α の既定値、400 と日本語の理由、422、県境の GeoJSON、練習シーン |
| [`test_routing.py`](../../backend/tests/test_routing.py) | `NodeIndex` が最寄りのノードと距離を返すこと |

- テスト用の道路グラフは [`conftest.py`](../../backend/tests/conftest.py) の小さな十字路で、対象エリアは本物の県境ではなく矩形（`TargetArea.from_bounds`）です。到着できない地点を作るため、出ていく一方通行しかないノードを1つ入れています。
- API のテストでは `app.dependency_overrides` で道路グラフを差し替えるので、本物の道路データを読み込まずに確かめられます。
