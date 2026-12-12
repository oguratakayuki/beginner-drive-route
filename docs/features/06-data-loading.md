# 6. データ読み込み（frontend）

| 項目 | 内容 |
|---|---|
| ファイル | [`data.ts`](../../frontend/src/data.ts), [`types.ts`](../../frontend/src/types.ts) |
| 入力 | `frontend/public/data/` の GeoJSON 3ファイル |
| 出力 | `LoadState`（読み込み中 / 失敗 / 成功＋`RouteData`） |
| 主なライブラリ | React（`useState`, `useEffect`）、ブラウザの `fetch` |

## 目的

backend が出力した GeoJSON を読み込み、**型の付いたデータ**として画面に渡します。
API サーバーは立てず、静的ファイルを読むだけにしています（GitHub Pages などにそのまま置けるようにするため）。

## データの受け渡し

```
backend/data/output/*.geojson
     │  npm run data（cp でコピー）
     ▼
frontend/public/data/*.geojson     ← git では管理しない（生成物）
     │  fetch
     ▼
RouteData
```

```bash
cd frontend
npm run data   # = mkdir -p public/data && cp ../backend/data/output/{route,baseline,cautions}.geojson public/data/
```

## 主要なコード

### 型定義（types.ts）

```ts
export type RouteSegmentProps = {
  layer: 'route.segment'
  risk: number
  reasons: string[]
  highway: string | null
  name: string | null
  length_m: number
}

export type RouteCollection = FeatureCollection<LineString, RouteSegmentProps> & {
  metadata: RouteSummary
}

export type CautionKind = 'sharp_turn' | 'right_turn_major' | 'merge_to_major' | 'complex_junction'
```

- GeoJSON の基本の型（`FeatureCollection`, `LineString` など）は `@types/geojson` を使い、`properties` の中身だけを自分で定義しています。
- `layer: 'route.segment'` や `CautionKind` のように、**取りうる文字列を限定した型**（リテラル型）にすると、つづりの間違いを型チェックで見つけられます。
- 型は backend の出力に合わせて**手で**書いています。backend の出力を変えたら、ここも合わせる必要があります。

### 読み込み状態の型（data.ts）

```ts
export type LoadState =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | { status: 'ready'; data: RouteData }
```

**判別可能な union 型**と呼ばれる書き方です。
`status` を見れば、その状態で使える項目が決まります（`ready` のときだけ `data` がある）。
「読み込み中なのにデータがある」のようなありえない組み合わせを、型で防げます。

### 読み込み（data.ts）

```ts
export async function loadRouteData(): Promise<RouteData> {
  const base = `${import.meta.env.BASE_URL}data`
  const [route, baseline, cautions] = await Promise.all([
    fetchJson<RouteCollection>(`${base}/route.geojson`),
    fetchJson<RouteCollection>(`${base}/baseline.geojson`),
    fetchJson<CautionCollection>(`${base}/cautions.geojson`),
  ])
  return { route, baseline, cautions }
}
```

- `Promise.all` で3ファイルを**並行して**取得します。
- `import.meta.env.BASE_URL` は Vite が用意する値で、サブディレクトリに公開した場合でもパスがずれないようにします。
- `fetchJson` は、HTTP エラー（404 など）のときに例外を投げます（`fetch` は 404 でも例外にならないため）。

### コンポーネントから使うフック（data.ts）

```ts
export function useRouteData(): LoadState {
  const [state, setState] = useState<LoadState>({ status: 'loading' })

  useEffect(() => {
    let cancelled = false
    loadRouteData()
      .then((data) => { if (!cancelled) setState({ status: 'ready', data }) })
      .catch((error: unknown) => { if (!cancelled) setState({ status: 'error', message: String(error) }) })
    return () => { cancelled = true }
  }, [])

  return state
}
```

- `useEffect(..., [])` の第2引数が空配列なので、**最初の表示のときに1回だけ**実行されます。
- `cancelled` フラグは、読み込みが終わる前にコンポーネントが消えた場合に、古い結果で状態を更新しないためのものです。
  開発時の React（StrictMode）は動作確認のために effect を2回実行するので、そのときの二重更新も防げます。

### 状態に応じた表示（App.tsx）

```tsx
const state = useRouteData()
if (state.status === 'loading') return <p>読み込み中…</p>
if (state.status === 'error') return <div>…run_route.py と npm run data を実行してください…</div>
return <RouteView data={state.data} />   // ここでは state.data が必ずある
```

エラー画面には、**データを用意する手順**を表示しています。初めて動かした人がつまずきやすい点のためです。

## 設計判断

- 静的ファイルを読む方式にした理由、データの受け渡し → [設計書 step2 §3](../design/step2.md)

## テスト

型チェック（`npm run build` に含まれる `tsc -b`、strict 有効）で確認しています。
読み込みに失敗したときのエラー表示は、自動テストを作っていません。
