# 7. 地図表示（frontend）

| 項目 | 内容 |
|---|---|
| ファイル | [`components/RouteMap.tsx`](../../frontend/src/components/RouteMap.tsx), [`geo.ts`](../../frontend/src/geo.ts), [`risk.ts`](../../frontend/src/risk.ts) |
| 入力 | `RouteData`（取得前・エラー時は `null`）、出発地・到着地、表示切替・選択中の地点（App から props で受け取る） |
| 出力 | 地図（ルート・最短経路・要注意ポイント・出発/到着・県境の枠）と、クリック・ドラッグの操作 |
| 主なライブラリ | Leaflet, react-leaflet |

## 目的

「なぜこのルートなのか」「どこに注意すべきか」が一目でわかる地図を描きます。

| 描くもの | 見た目 | クリックすると |
|---|---|---|
| ルート | リスクで色分けした太線（緑・黄・赤） | 道路名・リスク・理由のポップアップ |
| 最短経路（比較用） | 濃い灰色の点線（表示切替できる） | — |
| 要注意ポイント | 紫の丸（選択中は大きく） | 種別と説明のポップアップ、一覧で選択状態になり地図が移動 |
| 出発・到着 | 「出発」（青）「到着」（黒）の吹き出し | 編集モードのとき、変えようとしている方だけドラッグで動かせる |
| 対象エリアの枠（県境） | 紺の点線 | 編集モードのとき、枠の中の地図をクリックすると地点を置ける。境界線は API（`/api/area`）から取得する |

## コンポーネントの構成

```
RouteMap
  ├─ MapContainer / TileLayer       … 地図の土台と背景（OSM タイル）
  ├─ GeoJSON                        … 県境の枠（クリックは地図に通す）
  ├─ Polyline × 43                  … 最短経路（showBaseline のときだけ）
  ├─ RouteSegmentLine × 45          … ルートの区間（Polyline + Popup）
  ├─ CautionMarker × 11             … 要注意ポイント（CircleMarker + Popup。ストリートビューのリンク付き。[機能20](20-streetview-link.md)）
  ├─ WaypointMarker                 … 立ち寄る場所（練習シーン。番号の四角 + Popup。[機能15](15-waypoints.md)）
  ├─ EndpointMarker × 2             … 出発・到着（Marker + divIcon。編集モードの方だけドラッグできる）
  ├─ ClickToPlace                   … 編集モードのときだけ、地図のクリックで地点を置く（何も描かない）
  ├─ EditingBanner                  … 編集モードのとき、地図の上に案内を出し、カーソルを十字にする
  ├─ FitBoundsControl               … 「全体を表示」ボタン。最初のルートが届いたときも自動で合わせる
  ├─ FlyToStep                      … 案内リストで選ばれた手順の地点へ地図を移動（何も描かない）
  └─ DriveLayer                     … 走行のデモのとき、車のマークと次の案内の帯・交差点のカード（[機能18](18-demo-drive.md)）
       └─ DriverView                 … 「車の目線」のとき、地図の上の区画に 3D の街を描く（[機能19](19-driver-view.md)）
```

数は、六本松→天神（α=2）のときのものです。

`RouteMap` は**状態を持たず**、App から受け取った props をそのまま描きます。

## 主要なコード

### 地図の土台

```tsx
<MapContainer bounds={boundsOf([origin, destination])} boundsOptions={FIT_OPTIONS} zoomSnap={0.5}>
  <TileLayer
    attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
    url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
  />
  ...
</MapContainer>
```

- `bounds`：最初は出発地と到着地が収まる範囲を表示し、最初のルートが届いたら `FitBoundsControl` がルート全体に合わせます。
  `MapContainer` の `bounds` は最初の表示にだけ使われ、あとから変わっても地図は動きません。
  県全体は広すぎて、最初に表示すると市街地の道が見えないため、対象エリア全体ではなく地点のまわりから始めます。

### 県境の枠

```tsx
{area && (
  <GeoJSON
    data={area}
    style={{ color: AREA_COLOR, weight: 2.5, dashArray: '10 6', fill: false }}
    interactive={false}
  />
)}
```

- 境界線は `useArea()`（[機能6](06-data-loading.md)）が API から1回だけ取得します。ステップ3a までは矩形の座標を frontend にも書いていましたが、県境は複雑な形なので backend の値だけを正にしました。
- `interactive={false}` で、枠のクリックを地図に通します。
- react-leaflet の `GeoJSON` は `data` が変わっても描き直しませんが、境界線は1回しか取得しないので問題ありません。
- `zoomSnap={0.5}`：ズームを 0.5 段階で合わせます。整数段階だとルートがぎりぎり収まらず、引きすぎた表示になったためです。
- `maxZoom={20}`：ズーム 20 まで拡大できます。地図の画像（OpenStreetMap）は 19 までしかないので、`TileLayer` に `maxNativeZoom={19}` を指定し、20 では 19 の画像を引き伸ばして表示します。指定しないと、画像の標準の上限（18）で止まります（[Issue #25](https://github.com/oguratakayuki/beginner-drive-route/issues/25)）。
- `attribution`：OSM のタイルを使うときは、帰属表示が必須です。

### 地点を置く・動かす（編集モード）

以前は、地図をクリックすると必ず地点が置かれました。そのため、ポップアップを閉じる・地図を動かすつもりのクリックでも地点が動き、意図せずルートが変わることがありました。
そこで、**サイドパネルの「出発地を変える」「到着地を変える」を押したときだけ**（編集モード）、地点を置けるようにしています（[Issue #26](https://github.com/oguratakayuki/beginner-drive-route/issues/26)）。

```tsx
{/* ドラッグできるのは、編集モードで変えようとしている地点のマーカーだけ */}
<EndpointMarker position={origin} icon={ORIGIN_ICON} draggable={editing === 'origin'} onMove={onPlace} />
<EndpointMarker position={destination} icon={DESTINATION_ICON} draggable={editing === 'destination'} onMove={onPlace} />

{/* 編集モードのときだけ、地図のクリックで地点を置く */}
{editing && <ClickToPlace onClick={onPlace} />}
{editing && <EditingBanner target={editing} />}
```

- `editing` は App の状態で、`'origin'`・`'destination'`・`null`（見るだけ）のどれかです。
- 地点を置く（クリック・ドラッグ）と、App が編集モードを終えます。Esc キーや、同じボタン（「やめる」に変わる）をもう一度押しても終わります。
- 編集モードのあいだは、地図の上に「地図をクリックして出発地を置いてください（Esc でやめる）」と出し、カーソルを十字にします。今クリックすると地点が動く、ということが地図を見ているだけで分かるようにするためです。
- `ClickToPlace` は、編集モードのときだけ描画します。描画しないときは地図のクリックを受け取らないので、何も起きません。

```tsx
function ClickToPlace({ onClick }: { onClick: (point: LatLng) => void }) {
  useMapEvents({
    click: (event) => onClick(roundLatLng([event.latlng.lat, event.latlng.lng])),
  })
  return null
}
```

- `useMapEvents` は react-leaflet のフックで、地図のイベント（クリックなど）を受け取ります。
- どちらの地点を置くかは App の `editing` が決めます（[機能8](08-side-panel.md) の「地点を変える」ボタン）。
- 座標は小数第6位（約10cm）に丸めます。そのままだと `33.572579934825015` のように桁が多く、URL やエラーメッセージが読みにくいためです。
- **編集モードでも、線や丸をクリックしたときは、地点を置かないようにしています。** Leaflet では、線のクリックが地図のクリックとしても伝わります（イベントの伝播）。
  区間の説明を見ようとしただけで地点が動いてしまうので、ルート・最短経路・要注意ポイントには `bubblingMouseEvents: false` を指定しています。
- 「全体を表示」ボタンも同じ理由で、`L.DomEvent.disableClickPropagation` でクリックを地図に伝えないようにしています。

出発・到着のマーカーは、編集モードのときだけドラッグでも動かせます（`draggable` を切り替えると、react-leaflet がドラッグの有効・無効を切り替えます）。離したとき（`dragend`）に新しい位置を App に伝えます。
アイコンは Leaflet 標準のピン画像ではなく、HTML と CSS で描いています（`L.divIcon`）。標準の画像は、Vite でビルドすると画像のパスが崩れやすいためです。

### 全体を表示

```tsx
const fitted = useRef(false)
useEffect(() => {
  if (fitOnFirstRoute && !fitted.current) {
    map.fitBounds(bounds, FIT_OPTIONS)
    fitted.current = true
  }
}, [map, bounds, fitOnFirstRoute])
```

- 自動で地図を合わせるのは**最初のルートが届いたときだけ**です。地点を動かすたびに縮尺が変わると、続けて操作しにくいためです。それ以降は「全体を表示」ボタンで合わせます。
- 範囲には、ルート・最短経路に加えて出発地・到着地も含めます（エラーでルートがないときも、2つの地点が見えるように）。
- 余白は上を広めにとっています（`paddingTopLeft: [40, 64]`）。右上のボタンの下に到着地が隠れたためです。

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

要注意ポイント（紫の丸）のポップアップには、種別・説明の下に、ストリートビューを開くリンクを出します（[機能20](20-streetview-link.md)）。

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
function FlyToStep({ step }: { step: Step | null }) {
  const map = useMap()
  useEffect(() => {
    if (step) {
      map.flyTo([step.lat, step.lon], CAUTION_ZOOM, { duration: 0.8 })   // 18。周りの道も見えるよう上限より引く
    }
  }, [map, step])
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

Playwright で実際にクリックして次を確認しました。

**ステップ2**
- ルート区間をクリック → 道路名・リスク・理由のポップアップが出る
- 要注意ポイントをクリック → ポップアップが出て、一覧の項目も選択状態になる

**ステップ3a（地点の選択）**
- ルート区間をクリックしてもポップアップが出るだけで、地点は動かない（API も呼ばれない）
- 地図をクリック → 出発地が移動し、次に置く地点が「到着地」に切り替わる。ルートが取り直される（※ #26 で編集モードに変更。下の「編集モード」を参照）
- 到着地をドラッグ → ルートが取り直される
- 「全体を表示」→ 出発地・到着地が画面に収まる。ボタンを押しても地点は動かない
- 対象エリアの外をクリック → 「到着地が対象エリア（福岡県）の外です」と表示され、ルートが消える。枠の中に戻すとルートが再表示される
- 県全体まで縮小し、到着地を北九州に置く → 約67km のルートが表示される
- 海の上（玄界灘）をクリック → 「到着地の近くに車で通れる道路がありません（最寄りの交差点まで約5.0km）」と表示される

**編集モード（#26）**
- 見るだけのとき：地図をクリック・出発地のマーカーをドラッグ・ルートの線をクリックしても、API は呼ばれない（地点は変わらない）
- 「出発地を変える」→ 地図の上に案内が出て、カーソルが十字に、ボタンが「やめる」に変わる
- 地図をクリック → 出発地だけが変わり、編集モードが終わる
- 「到着地を変える」→ Esc → 地図をクリックしても変わらない。ボタンをもう一度押してもやめられる
- 「到着地を変える」→ 到着のマーカーをドラッグ → 到着地が変わり、編集モードが終わる
- コンソールに JavaScript のエラーが出ない（エリア外を試したときの 400 応答は、ブラウザのネットワークログに出る）
