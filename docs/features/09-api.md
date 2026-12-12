# 9. ルート API（backend）

| 項目 | 内容 |
|---|---|
| ファイル | [`api.py`](../../backend/src/saferoute/api.py), [`service.py`](../../backend/src/saferoute/service.py) |
| 入力 | `GET /api/route?from=緯度,経度&to=緯度,経度&alpha=2` |
| 出力 | `{"route": GeoJSON, "baseline": GeoJSON, "cautions": GeoJSON}`（形は機能5のファイルと同じ） |
| 主なライブラリ | FastAPI, uvicorn |

## 目的

画面で選んだ出発地・到着地・α に対して、**その場で**ルートを計算して返します。
ステップ2までは、コマンドで事前に作った GeoJSON ファイルを画面が読むだけで、地点を変えられませんでした。

## 起動

```bash
cd backend
uv run uvicorn saferoute.api:app --reload --port 8000
```

- `saferoute.api:app` は「`saferoute/api.py` の中の `app` という変数」の意味です。
- `http://localhost:8000/docs` を開くと、FastAPI が型ヒントから自動で作った API の説明ページが表示され、ブラウザからそのまま試せます。

## 処理の流れ

```mermaid
flowchart TD
    req["GET /api/route?from=…&to=…&alpha=…"]:::io --> v["FastAPI：型ヒントで検証<br/>（from/to が必須、α は 0〜10 の数値）"]:::lib
    v -- 失敗 --> e422["422 エラー"]:::io
    v --> api["get_route()（api.py）"]:::own
    state[("app.state.graph<br/>起動時に1回だけ読み込み・スコア付与")]:::io --> api
    api --> parse["parse_latlon()<br/>'緯度,経度' → 数値"]:::own
    parse --> plan["plan_route()（service.py）<br/>エリア内か・同じ交差点でないか"]:::own
    plan --> nn["nearest_node() × 2"]:::own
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

```python
def plan_route(graph, origin, destination, alpha, area=TARGET_AREA) -> RoutePlan:
    if not 0 <= alpha <= MAX_ALPHA:
        raise RouteRequestError(...)
    for label, (lat, lon) in [("出発地", origin), ("到着地", destination)]:
        if not area.contains(lat, lon):
            raise RouteRequestError(f"{label}が対象エリアの外です: {lat}, {lon}")
    origin_node = nearest_node(graph, *origin)
    destination_node = nearest_node(graph, *destination)
    if origin_node == destination_node:
        raise RouteRequestError("出発地と到着地が近すぎます（同じ交差点になります）")
    try:
        route = find_route(graph, origin_node, destination_node, alpha)
        baseline = find_route(graph, origin_node, destination_node, alpha=0)
    except nx.NetworkXNoPath:
        raise RouteRequestError("出発地から到着地へ車で行けるルートが見つかりません") from None
    return RoutePlan(route=route, baseline=baseline, cautions=find_cautions(graph, route))
```

- **利用者の入力が原因のエラー**は、すべて `RouteRequestError`（日本語のメッセージ付き）にそろえます。API はこれを 400 に変換するだけです。
- エリア外の地点を弾くのは、道路データがないために、最寄りの交差点がエリアの端の無関係な場所になってしまうからです。

### API（api.py）

```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.graph = score_graph(load_graph())   # 起動時に1回だけ
    yield

app = FastAPI(title="初心者ドライバー向け練習ルート API", lifespan=lifespan)

def get_graph(request: Request) -> nx.MultiDiGraph:
    return request.app.state.graph

@app.get("/api/route")
def get_route(
    origin: Annotated[str, Query(alias="from")],
    destination: Annotated[str, Query(alias="to")],
    graph: Annotated[nx.MultiDiGraph, Depends(get_graph)],
    alpha: Annotated[float, Query(ge=0, le=MAX_ALPHA)] = DEFAULT_ALPHA,
) -> dict[str, GeoJSON]:
    try:
        plan = plan_route(graph, parse_latlon(origin), parse_latlon(destination), alpha)
    except RouteRequestError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return plan_to_geojson(graph, plan)
```

| 書き方 | 意味 | Ruby / Rails での近いもの |
|---|---|---|
| `@app.get("/api/route")` | このパスの GET の処理 | Sinatra の `get "/api/route" do` |
| `Query(alias="from")` | URL では `from`、引数名は `origin`（`from` は Python の予約語） | `params[:from]` |
| `Query(ge=0, le=10)` | 0 以上 10 以下でなければ、関数を呼ばずに 422 を返す | モデルのバリデーション |
| `Depends(get_graph)` | 引数の値を関数で用意する。テストで差し替えられる | — |
| `lifespan` | 起動時・終了時に1回だけ実行する処理 | `config/initializers` |
| 辞書を `return` | JSON に変換して返す | `render json:` |

- **グラフは起動時に1回だけ用意します。** 読み込みとスコア付与に数秒かかるので、リクエストごとに行うと遅すぎるためです。1回のリクエストは約55ms で返ります（六本松→天神）。
- `get_route` は `async def` ではなく `def` で書いています。経路探索は CPU を使う同期処理なので、FastAPI が別スレッドで実行する `def` のほうが、ほかのリクエストを止めません。グラフは読むだけなので、同時に使っても安全です。

### エラーの返し方

| ステータス | いつ | 本文の例 |
|---|---|---|
| 200 | 正常 | `{"route": {...}, "baseline": {...}, "cautions": {...}}` |
| 400 | service が「ルートを作れない」と判断した | `{"detail": "出発地が対象エリアの外です: 33.61, 130.38"}` |
| 422 | 型ヒントの検証に通らない（引数がない、α が範囲外・数値でない） | `{"detail": [{"type": "less_than_equal", ...}]}` |

画面は、`detail` が文字列（400）のときはそのまま表示し、それ以外は「ルートを取得できませんでした（422）」と表示します。

## 設計判断

- AI（LLM）を使わない理由、FastAPI の採用、公開方法への影響 → [設計書 step3 §2・§4](../design/step3.md)

## テスト

| ファイル | 内容 |
|---|---|
| [`test_service.py`](../../backend/tests/test_service.py) | 緯度経度の文字列の読み取り（形式の誤り4パターン）、正常系、エリア外・同じ交差点・到着できない・α の範囲外 |
| [`test_api.py`](../../backend/tests/test_api.py) | `TestClient` で HTTP 経由で呼ぶ：200 の形、α の既定値、400 と日本語の理由、422 |

- テスト用の道路グラフは [`conftest.py`](../../backend/tests/conftest.py) の小さな十字路です。到着できない地点を作るため、出ていく一方通行しかないノードを1つ入れています。
- API のテストでは `app.dependency_overrides` で道路グラフを差し替えるので、本物の道路データを読み込まずに確かめられます。
