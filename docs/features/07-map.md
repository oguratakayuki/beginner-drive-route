# 7. 地図表示（frontend）

| 項目 | 内容 |
|---|---|
| ファイル | [`components/RouteMap.tsx`](../../frontend/src/components/RouteMap.tsx), [`geo.ts`](../../frontend/src/geo.ts), [`risk.ts`](../../frontend/src/risk.ts) |
| 入力 | `RouteData`、表示切替・選択中の地点（App から props で受け取る） |
| 出力 | 地図（ルート・最短経路・要注意ポイント・出発/到着） |
| 主なライブラリ | Leaflet, react-leaflet |

## 目的

「なぜこのルートなのか」「どこに注意すべきか」が一目でわかる地図を描きます。

| 描くもの | 見た目 | クリックすると |
|---|---|---|
| ルート | リスクで色分けした太線（緑・黄・赤） | 道路名・リスク・理由のポップアップ |
| 最短経路（比較用） | 濃い灰色の点線（表示切替できる） | — |
| 要注意ポイント | 紫の丸（選択中は大きく） | 種別と説明のポップアップ、一覧で選択状態になり地図が移動 |
| 出発・到着 | 白い丸と常に出ているラベル | — |

## コンポーネントの構成

```
RouteMap
  ├─ MapContainer / TileLayer       … 地図の土台と背景（OSM タイル）
  ├─ Polyline × 43                  … 最短経路（showBaseline のときだけ）
  ├─ RouteSegmentLine × 53          … ルートの区間（Polyline + Popup）
  ├─ EndpointMarker × 2             … 出発・到着（CircleMarker + Tooltip）
  ├─ CautionMarker × 5              … 要注意ポイント（CircleMarker + Popup）
  └─ FlyToCaution                   … 選択された地点へ地図を移動（何も描かない）
```

`RouteMap` は**状態を持たず**、App から受け取った props をそのまま描きます。

## 主要なコード

### 地図の土台

```tsx
<MapContainer
  bounds={routeBounds(route, baseline)}
  boundsOptions={{ padding: [40, 40] }}
  zoomSnap={0.5}
>
  <TileLayer
    attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
    url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
  />
  ...
</MapContainer>
```

- `bounds`：ルートと最短経路がすべて収まる範囲で、最初の表示位置を決めます。
- `zoomSnap={0.5}`：ズームを 0.5 段階で合わせます。整数段階だとルートがぎりぎり収まらず、引きすぎた表示になったためです。
- `attribution`：OSM のタイルを使うときは、帰属表示が必須です。

### 座標の変換（geo.ts）

```ts
export function toLatLng([lon, lat]: Position): LatLngTuple {
  return [lat, lon]
}
```

GeoJSON は `[経度, 緯度]`、Leaflet は `[緯度, 経度]` で、**順番が逆**です。
取り違えると地図上でまったく違う場所に描かれるので、変換はこの関数1か所に集めています。

### ルートの区間とポップアップ

```tsx
function RouteSegmentLine({ segment }: { segment: RouteSegment }) {
  const { risk, reasons, name, length_m } = segment.properties
  return (
    <Polyline
      positions={segment.geometry.coordinates.map(toLatLng)}
      pathOptions={{ color: riskLevel(risk).color, weight: 6, opacity: 0.9 }}
    >
      <Popup>
        <strong>{name ?? '名称なし'}</strong>
        <div>リスク {risk.toFixed(2)}（{length_m.toFixed(0)}m）</div>
        <ul>{reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>
      </Popup>
    </Polyline>
  )
}
```

**セキュリティ上のポイント**
Leaflet には HTML 文字列でポップアップを作る `bindPopup` もありますが、使っていません。
道路名は OSM の利用者が入力した文字列なので、HTML として埋め込むと、悪意のあるスクリプトが実行される危険（**XSS**）があります。
react-leaflet の `<Popup>` の中身は React が描くので、文字列は自動でエスケープされます。

### リスクの色（risk.ts）

```ts
export const RISK_LEVELS: RiskLevel[] = [
  { min: 0.7, color: '#d73027', label: '高（幹線道路など）' },
  { min: 0.4, color: '#fdae61', label: '中' },
  { min: 0,   color: '#1a9850', label: '低（生活道路・市道）' },
]

export function riskLevel(risk: number): RiskLevel {
  return RISK_LEVELS.find((level) => risk >= level.min) ?? RISK_LEVELS[RISK_LEVELS.length - 1]
}
```

- 高い順に並べて、最初に条件を満たしたものを使います。
- 地図の色と凡例（[8](08-side-panel.md)）で**同じ定義**を使うので、両者がずれません。
- 0.7 は backend の `HIGH_RISK_THRESHOLD` と同じ値です。

### 選んだ地点へ地図を移動する

```tsx
function FlyToCaution({ caution }: { caution: Caution | null }) {
  const map = useMap()
  useEffect(() => {
    if (caution) {
      map.flyTo(toLatLng(caution.geometry.coordinates), 18, { duration: 0.8 })
    }
  }, [map, caution])
  return null
}
```

- `useMap()` は react-leaflet のフックで、Leaflet の地図オブジェクトを取り出します。`MapContainer` の内側でしか使えないので、小さなコンポーネントに分けています。
- 選択中の地点（`caution`）が変わるたびに `useEffect` が動き、地図をなめらかに移動します。
- 何も描かないので `null` を返します（「振る舞いだけを持つコンポーネント」）。

### 描く順番

```tsx
{showBaseline && baseline.features.map(...)}   // 最短経路（一番下）
{route.features.map(...)}                      // ルート
<EndpointMarker ... />                         // 出発・到着
{cautions.features.map(...)}                   // 要注意ポイント（一番上）
```

後に書いたものほど上に重なるので、クリックしたいもの（要注意ポイント）を最後にしています。

## 設計判断

- Leaflet を選んだ理由（API キー不要、React コンポーネントとして書ける）→ [設計書 step2 §2](../design/step2.md)
- 見た目の調整：最短経路を細い灰色で描いたら背景地図の国道202号に埋もれたので、濃い灰色・太い点線に変更 → [設計書 step2 §6](../design/step2.md)

## テスト

型チェックと lint に加え、Playwright で実際にクリックして次を確認しました。
- ルート区間をクリック → 道路名・リスク・理由のポップアップが出る
- 要注意ポイントをクリック → ポップアップが出て、一覧の項目も選択状態になる
- コンソールにエラーが出ない
