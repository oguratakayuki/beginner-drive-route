# 8. サイドパネル（frontend）

| 項目 | 内容 |
|---|---|
| ファイル | [`components/SidePanel.tsx`](../../frontend/src/components/SidePanel.tsx), [`App.tsx`](../../frontend/src/App.tsx), [`index.css`](../../frontend/src/index.css) |
| 入力 | `RouteState`（ルート・取得中か・エラー）、次に置く地点、α、表示切替・選択中の地点 |
| 出力 | 地点の選択・α のスライダー・比較表・表示切替・凡例・ルートの案内（[機能17](17-route-steps.md)） |
| 主なライブラリ | React |

## 目的

地図だけでは伝わりにくい**数値による比較**と、要注意ポイントの**一覧**を表示します。

## 画面の構成

```
┌─────────────────────────────┐
│ 初心者ドライバー練習ルート      │
│ 福岡県全域                        │
├─────────────────────────────┤
│ 地点を変える                   │
│  [出発地を変える] [■やめる■]   │  ← 押したときだけ地図のクリックで置ける
│  リスク回避度 α = 2.0          │
│  距離を優先 ──●── 安全を優先    │  ← 0〜5、0.5 刻み
├─────────────────────────────┤
│ 練習したいこと                  │
│  ☑ コンビニに駐車               │  ← 手順12
│  ☐ 駐車場で方向転換             │
├─────────────────────────────┤
│ （計算中… / エラーの理由）       │
├─────────────────────────────┤
│ ルートの概要                   │
│            このルート  最短経路 │
│  距離      3.28km(+13%) 2.91km │
│  平均リスク  0.38       0.68   │
│  幹線道路    124m      1276m   │
│  事故の記録  114件      336件   │  ← 事故データがあるときだけ
│ ※ 事故データを読み込めていない…  │  ← 事故データがないときは、代わりにこの注意
│ ☑ 最短経路を重ねて表示          │
├─────────────────────────────┤
│ このルートで練習できること      │  ← 手順13
│            このルート  最短経路 │
│  交差点で左折   14回     5回    │
├─────────────────────────────┤
│ 立ち寄る場所（1）               │  ← 練習シーンを選んだときだけ
│  1. コンビニに駐車 ファミリーマート │
├─────────────────────────────┤
│ 凡例（色・線・丸の意味）        │
├─────────────────────────────┤
│ 走行のデモ                     │  ← 機能18・19
│  [▶ 再生] [■ 停止]   速さ [×1]  │
│  ◉ 地図 ○ 車の目線（試作）      │
│  交差点で止まる [要注意と…▾]    │
├─────────────────────────────┤
│ ルートの案内（31）要注意 11     │  ← 機能17。以前の要注意ポイント一覧を統合
│  ☐ 要注意だけ表示               │
│  ● 出発                        │
│  │ 17m                         │
│  ↰ 交差点で左折                 │  ← どの行もクリックで地図が移動
│  …                            │
├─────────────────────────────┤
│ © OpenStreetMap contributors  │
│ リスク評価は目安です…           │
└─────────────────────────────┘
```

## 状態の持ち方（App.tsx）

```tsx
export default function App() {
  const [origin, setOrigin] = useState<LatLng>(DEFAULT_ORIGIN)
  const [destination, setDestination] = useState<LatLng>(DEFAULT_DESTINATION)
  const [alpha, setAlpha] = useState(DEFAULT_ALPHA)
  const [editing, setEditing] = useState<PickTarget | null>(null) // 編集モード（null は見るだけ）
  const [showBaseline, setShowBaseline] = useState(true)
  const [scenes, setScenes] = useState<SceneKind[]>([]) // 練習したいこと
  const [selected, setSelected] = useState<{ data: RouteData; step: number } | null>(null)

  const area = useArea()
  const { data, loading, error } = useRoute({ origin, destination, alpha, scenes })
  const selectedStep = data && selected?.data === data ? selected.step : null
  ...
}
```

| 状態 | 使う場所 |
|---|---|
| `origin`, `destination` | 地図（マーカー）、API のリクエスト |
| `alpha` | パネル（スライダー）、API のリクエスト |
| `editing` | パネル（どちらのボタンが押されているか）、地図（クリック・ドラッグでどちらを置くか、案内を出すか）。`null` のときは見るだけで、地点は動かない |
| `showBaseline` | パネル（チェックボックス）、地図（最短経路を描くか） |
| `selected` | パネル（案内の行の強調）、地図（要注意の丸を大きくする・移動する） |
| `drive`, `driveRate`, `driveStep` | 走行のデモ（[機能18](18-demo-drive.md)）：パネル（再生ボタン・速さ・次の手順の行の強調）、地図（車のマーク・案内の帯） |
| `driveView`, `holdMode` | 走行のデモの見え方（地図／車の目線、[機能19](19-driver-view.md)）と、交差点で止まる場所：パネル（選択）、地図（上下に分けるか、どこで止まるか） |

**状態を共通の親に置く（状態のリフトアップ）**
どの状態も、地図とパネルの**両方**が使います。そこで共通の親の `App` に置き、両方に props で渡しています。

```
          App（状態を持つ・API から取得する）
          ├── 値と更新関数を渡す ──▶ RouteMap
          └── 値と更新関数を渡す ──▶ SidePanel
```

- データは**親から子への一方向**に流れます。子は操作があったことを `onSelectStep(i)` や `onChangeAlpha(a)` で親に伝えるだけです。
- 地図の丸をクリックしても、案内の行をクリックしても、選ばれるのは同じ「手順」なので、動きが揃います（丸のときは App がその要注意ポイントの手順を探します）。
- **選択中の手順は「どのルートの何番目か」で持ちます。** ルートを取り直すと番号の意味が変わる（3番目が別の交差点になる）ので、
  今のルートと違うルートでの選択は、無効（`null`）として扱います。effect で選択を消す方法もありますが、描画のたびに計算するほうが単純です。

## 主要なコード

### 比較表

```tsx
const detour = summary.length_m / baselineSummary.length_m - 1   // 3299 / 2910 - 1 = 0.13

<tr>
  <th>距離</th>
  <td>{formatKm(summary.length_m)}<span className="detour">（{formatPercent(detour)}）</span></td>
  <td>{formatKm(baselineSummary.length_m)}</td>
</tr>
```

集計値は backend が計算済み（GeoJSON の `metadata`）なので、ここでは**表示用の整形だけ**をします（m → km、比率 → %）。

### 表示切替

```tsx
<label className="toggle">
  <input type="checkbox" checked={showBaseline}
         onChange={(e) => onToggleBaseline(e.target.checked)} />
  最短経路を重ねて表示
</label>
```

`checked` を props の値で決める**制御されたコンポーネント**です。画面の状態と React の状態が常に一致します。
`<label>` で囲んでいるので、文字をクリックしてもチェックが切り替わります。

### 凡例

```tsx
{RISK_LEVELS.map((level) => (
  <li key={level.label}>
    <span className="swatch line" style={{ background: level.color }} />
    リスク{level.label}
  </li>
))}
```

地図の色と同じ `RISK_LEVELS`（`risk.ts`）から作るので、色を変えても凡例と地図がずれません。

### ルートの案内（以前の要注意ポイントの一覧）

[機能17](17-route-steps.md) で、要注意ポイントの一覧を「ルートの案内」に統合しました。
選んだ行の下には、その地点のストリートビューを開くリンクを出します（[機能20](20-streetview-link.md)）。

```tsx
const [cautionOnly, setCautionOnly] = useState(false)   // 「要注意だけ表示」
// 添字（i）は data.steps の番号のまま使うので、絞り込む前に組にしておく
const rows = steps
  .map((step, i) => ({ step, i }))
  .filter(({ step }) => !cautionOnly || step.caution_index !== null)

{rows.map(({ step, i }) => {
  const caution = step.caution_index !== null ? cautions.features[step.caution_index] : null
  return (
    <li key={i}>
      {!cautionOnly && step.distance_m > 0 && <span className="step-distance">{formatMeters(step.distance_m)}</span>}
      <button type="button" className={...} onClick={() => onSelectStep(i)}>
        {STEP_ICON[step.kind]} {step.label}
        {step.road && <span className="road"> → {step.road}</span>}
        {/* 要注意なら種別・説明・事故の件数 */}
      </button>
    </li>
  )
})}
```

- クリックできる項目は `<button>` にしています。キーボードでも操作でき、スクリーンリーダーにもボタンとして伝わります。
- 要注意の種別は英語のコード（`right_turn_major`）から、日本語のラベル（「右折」）に変換して表示します。
- 地図の丸から選ばれたときは、選ばれた行を `scrollIntoView({ block: 'nearest' })` でパネルの見える位置に出します（すでに見えていれば動かしません）。

## レイアウト（index.css）

```css
.layout { display: flex; height: 100%; }       /* 左に地図、右にパネル */
.map-area { flex: 1; min-width: 0; }
.side-panel { width: var(--panel-width); overflow-y: auto; }

@media (max-width: 720px) {                     /* 狭い画面では縦に並べる */
  .layout { flex-direction: column; }
  .map-area { flex: none; height: 60%; }
}
```

## 設計判断

- 画面構成と状態を App に集める方針 → [設計書 step2 §4〜5](../design/step2.md)
- フッターに「リスク評価は目安」と明記：道路種別・車線数・過去の事故件数による推定で、実際の交通状況は反映していないため
- フッターに事故データの出典を表示：警察庁の利用規約（PDL1.0）で、出典と加工したことの表示が必要なため

## テスト

Playwright で実際にクリックして次を確認しました。
- 案内の行をクリック → その行が選択状態になり、地図がズーム18で移動する（#27。詳しくは[機能17](17-route-steps.md#テスト)）
- 最短経路のチェックを外す → 灰色の線が 43本 → 0本、付け直すと 43本に戻る
- α のスライダーを 0 にする → 距離の増加が「+0%」になる（ルートが最短経路と一致する）
- 「出発地を変える」を押して地図をクリック → 出発地が置かれ、ボタンが元に戻る（編集モードが終わる。#26）
- エリア外を選ぶ → 赤い枠で理由が表示され、比較表と一覧が消える

## 既知の改善点

- 住所や駅名で地点を探す機能はない（地図のクリックとドラッグだけ）
- α を動かすたびに API を呼ぶ。市内なら1回 0.1秒未満だが、県をまたぐ長距離（100km 超）では1回1〜1.5秒かかる。スライダーを離したときだけ呼ぶ、などの工夫の余地がある
