# 8. サイドパネル（frontend）

| 項目 | 内容 |
|---|---|
| ファイル | [`components/SidePanel.tsx`](../../frontend/src/components/SidePanel.tsx), [`App.tsx`](../../frontend/src/App.tsx), [`index.css`](../../frontend/src/index.css) |
| 入力 | ルートと最短経路の集計値、要注意ポイント、表示切替・選択中の地点 |
| 出力 | 比較表・表示切替・凡例・要注意ポイント一覧 |
| 主なライブラリ | React |

## 目的

地図だけでは伝わりにくい**数値による比較**と、要注意ポイントの**一覧**を表示します。

## 画面の構成

```
┌─────────────────────────────┐
│ 初心者ドライバー練習ルート      │
│ 福岡市中央区・六本松 → 天神     │
├─────────────────────────────┤
│ ルートの概要                   │
│            このルート  最短経路 │
│  距離      3.30km(+13%) 2.91km │
│  平均リスク  0.28       0.60   │
│  幹線道路    74m       1276m   │
│ ☑ 最短経路を重ねて表示          │
├─────────────────────────────┤
│ 凡例（色・線・丸の意味）        │
├─────────────────────────────┤
│ 要注意ポイント（5）            │
│  1. 合流 …                    │  ← クリックで地図が移動
│  2. 合流・複雑な交差点 …        │
├─────────────────────────────┤
│ © OpenStreetMap contributors  │
│ リスク評価は目安です…           │
└─────────────────────────────┘
```

## 状態の持ち方（App.tsx）

```tsx
function RouteView({ data }: { data: RouteData }) {
  const [showBaseline, setShowBaseline] = useState(true)
  const [selectedCaution, setSelectedCaution] = useState<number | null>(null)

  return (
    <div className="layout">
      <main className="map-area">
        <RouteMap ... showBaseline={showBaseline}
                      selectedCaution={selectedCaution}
                      onSelectCaution={setSelectedCaution} />
      </main>
      <SidePanel ... showBaseline={showBaseline}
                     onToggleBaseline={setShowBaseline}
                     selectedCaution={selectedCaution}
                     onSelectCaution={setSelectedCaution} />
    </div>
  )
}
```

**状態を共通の親に置く（状態のリフトアップ）**
「どの地点を選んでいるか」は、地図（丸を大きくする・移動する）と一覧（強調表示）の**両方**が使います。
そこで状態を共通の親の `RouteView` に置き、両方に props で渡しています。

```
          RouteView（状態を持つ）
          ├── 値と更新関数を渡す ──▶ RouteMap
          └── 値と更新関数を渡す ──▶ SidePanel
```

- データは**親から子への一方向**に流れます。子は「選ばれた」ことを `onSelectCaution(i)` で親に伝えるだけです。
- 地図の丸をクリックしても、一覧の項目をクリックしても、同じ `onSelectCaution` が呼ばれるので、動きが揃います。
- 選択は配列の**添字**（`number`）で持ち、未選択は `null` です。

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

### 要注意ポイントの一覧

```tsx
{cautions.features.map((caution, i) => (
  <li key={i}>
    <button type="button"
            className={i === selectedCaution ? 'selected' : undefined}
            onClick={() => onSelectCaution(i)}>
      <span className="kinds">
        {caution.properties.kinds.map((kind) => CAUTION_KIND_LABEL[kind]).join('・')}
      </span>
      {caution.properties.messages.map((message) => <span key={message}>{message}</span>)}
    </button>
  </li>
))}
```

- クリックできる項目は `<button>` にしています。キーボードでも操作でき、スクリーンリーダーにもボタンとして伝わります。
- 種別は英語のコード（`right_turn_major`）から、日本語のラベル（「右折」）に変換して表示します。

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
- フッターに「リスク評価は目安」と明記：道路種別と車線数だけによる推定で、実際の交通状況は反映していないため

## テスト

Playwright で実際にクリックして次を確認しました。
- 一覧の項目をクリック → その項目が選択状態になり、地図がズーム18で移動する
- 最短経路のチェックを外す → 灰色の線が 43本 → 0本、付け直すと 43本に戻る

## 既知の改善点

- 拡大した後に、ルート全体の表示へ戻すボタンがない（手動でズームアウトが必要）
- 出発地・目的地は固定（変えるには backend で `run_route.py` を再実行する）
