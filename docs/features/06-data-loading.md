# 6. データ読み込み（frontend）

| 項目 | 内容 |
|---|---|
| ファイル | [`data.ts`](../../frontend/src/data.ts), [`types.ts`](../../frontend/src/types.ts), [`vite.config.ts`](../../frontend/vite.config.ts) |
| 入力 | 出発地・到着地・α（App の状態） |
| 出力 | `RouteState`（直前に取得したルート・取得中か・エラーメッセージ）、`AreaOutline`（県境） |
| 主なライブラリ | React（`useState`, `useEffect`）、ブラウザの `fetch`, `AbortController` |

## 目的

出発地・到着地・α が変わるたびに backend の API（[機能9](09-api.md)）からルートを取り直し、**型の付いたデータ**として画面に渡します。

> ステップ2までは、backend が出力した GeoJSON ファイルを `npm run data` で `public/data/` にコピーして読んでいました。
> ステップ3で API から取得する形に変え、コピーの手順はなくなりました。

## データの受け渡し

```
ブラウザ（localhost:5173）
     │  fetch('/api/route?from=…&to=…&alpha=…')
     ▼
Vite の開発サーバー ── proxy ──▶ backend（uvicorn, localhost:8000）
     │
     ▼
RouteData = { route, baseline, cautions }
```

```ts
// vite.config.ts
server: {
  proxy: { '/api': 'http://localhost:8000' },
},
```

ブラウザからは同じオリジン（`localhost:5173`）に見えるので、CORS の設定が要りません。

## 主要なコード

### 型定義（types.ts）

API の応答の型は、手で書かずに **backend から自動で作ります**（[Issue #19](https://github.com/oguratakayuki/beginner-drive-route/issues/19)）。

```
backend/src/saferoute/web/schemas.py   … 応答の型（Pydantic のモデル）。ここだけを手で書く
   │  cd backend && uv run python scripts/export_openapi.py
   ▼
frontend/openapi.json                  … API の仕様（OpenAPI 3.1）
   │  cd frontend && npm run gen:api（openapi-typescript）
   ▼
frontend/src/api/schema.ts             … TypeScript の型（自動生成。手で直さない）
   │
   ▼
frontend/src/types.ts                  … 画面のコードで使う名前を付けるだけ
```

```ts
type Schemas = components['schemas']
export type RouteData = Schemas['RouteResponse']
export type WaypointProps = Schemas['WaypointProps']
/** 要注意ポイントの種別（配列の要素の型を [number] で取り出す） */
export type CautionKind = Schemas['CautionProps']['kinds'][number]
```

- backend で項目名を変えて型を作り直すと、その項目を使っている画面のコードが**型チェック（`npm run build`）で失敗**します。
  実際に `area_m2` を `area` に変えて試し、`RouteMap.tsx` と `risk.ts` がエラーになることを確かめました。
- `CautionKind` のように**取りうる文字列を限定した型**（リテラル型）は、backend の `Literal[...]` から作られます。つづりの間違いを型チェックで見つけられます。
- 作り直し忘れ（`schemas.py` だけ直してコミット）は、CI の `api-types` ジョブが見つけます。
- backend は応答を返す前にこの型で検証するので、型と違う値（項目の抜け・知らない種別）を返すことはありません（返そうとすると 500 になり、テストで気づけます）。

### 取得（data.ts の fetchRoute）

```ts
export async function fetchRoute(request: RouteRequest, signal?: AbortSignal): Promise<RouteData> {
  const query = new URLSearchParams({
    from: request.origin.join(','),
    to: request.destination.join(','),
    alpha: String(request.alpha),
  })
  // 練習シーンは選んだときだけ付ける（?scenes=convenience,turnaround）
  if (request.scenes.length > 0) query.set('scenes', request.scenes.join(','))
  let response: Response
  try {
    response = await fetch(`/api/route?${query}`, { signal })
  } catch {
    throw new Error(CONNECTION_ERROR) // 接続できない（"Failed to fetch" を日本語に置き換える）
  }
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null)
    const detail =
      typeof body === 'object' && body !== null && 'detail' in body ? body.detail : null
    if (typeof detail === 'string') throw new Error(detail)
    // detail のない 5xx は、開発サーバーの中継（proxy）が backend につながらなかったときなどに返る
    throw new Error(
      response.status >= 500
        ? `${CONNECTION_ERROR}（${response.status}）`
        : `ルートを取得できませんでした（${response.status}）`,
    )
  }
  return (await response.json()) as RouteData
}
```

- `URLSearchParams` はクエリ文字列を組み立て、必要な文字をエスケープします。
- `fetch` は 400 などのエラーでも例外を投げないので、`response.ok` を自分で調べます。
- 400 のとき、backend は `{"detail": "出発地が対象エリア（福岡県）の外です…"}` の形で理由を返すので、それをそのまま画面に出します（503・500 も同じ形）。
- API に接続できないとき（止まっている・通信が切れた）は、`fetch` が例外を投げます。ブラウザの英語のメッセージ（"Failed to fetch"）の代わりに「サーバーに接続できませんでした。時間をおいてやり直してください」を出します。

### 状態の型（data.ts）

```ts
export type RouteState = {
  data: RouteData | null   // 最後に取得できたルート（エラーのときは null）
  loading: boolean
  error: string | null     // 利用者に見せるメッセージ
}
```

ステップ2では「読み込み中・失敗・成功のどれか1つ」の union 型でした。
地点を動かすたびに取り直すようになったので、**取得中も直前のルートを描いたまま**にできるよう、3つを別々に持つ形に変えました。

### フック（data.ts の useRoute）

```ts
export function useRoute({ origin, destination, alpha, scenes }: RouteRequest): RouteState {
  const [result, setResult] = useState<Result | null>(null)
  const key = `${origin}|${destination}|${alpha}|${scenes}`   // 今のリクエストを表す文字列

  useEffect(() => {
    const controller = new AbortController()
    fetchRoute({ origin, destination, alpha, scenes }, controller.signal)
      .then((data) => setResult({ key, data, error: null }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setResult({ key, data: null, error: error instanceof Error ? error.message : String(error) })
      })
    return () => controller.abort()
  }, [key, origin, destination, alpha, scenes])

  const loading = result?.key !== key
  return { data: result?.data ?? null, loading, error: loading ? null : (result?.error ?? null) }
}
```

- **古いリクエストの中止**：α のスライダーを動かすと、短い間隔でリクエストが続きます。
  条件が変わると effect の後片付け（`return () => controller.abort()`）が呼ばれ、前のリクエストを中止します。
  これにより、遅れて届いた古い結果で画面が上書きされることを防ぎます。
- **取得中かどうかは計算で求める**：結果に「どのリクエストへの結果か」（`key`）を付けておき、今の `key` と違えば取得中とみなします。
  取得中を別の state にすると effect の中で同期的に更新することになり、余分な再描画が起きるため（oxlint の `react/set-state-in-effect` が警告します）。

### 県境（data.ts の useArea）

```ts
export function useArea(): AreaOutline | null {
  const [area, setArea] = useState<AreaOutline | null>(null)
  useEffect(() => {
    const controller = new AbortController()
    fetch('/api/area', { signal: controller.signal })
      .then((response) => (response.ok ? (response.json() as Promise<AreaOutline>) : null))
      .then(setArea)
      .catch(() => {})
    return () => controller.abort()
  }, [])   // 空の依存配列：最初の描画のあとに1回だけ実行
  return area
}
```

- 地図に枠を描くための県境（約300点、7KB）を1回だけ取得します。
- 失敗しても枠が出ないだけで、ルートには影響しないので、エラーは表示しません（backend が止まっているときは、ルートの方でエラーが出ます）。
- `AbortController` で中止するのは、開発時の React の StrictMode では effect が2回実行されるためです（1回目のリクエストを中止する）。

## 設計判断

- API 化の理由と、公開方法への影響 → [設計書 step3 §4](../design/step3.md)

## テスト

型チェック（`npm run build` に含まれる `tsc -b`、strict 有効）と、Playwright での操作確認（[機能7](07-map.md)）で確かめています。
`useRoute` 単体の自動テストはまだありません。
