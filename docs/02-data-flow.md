# データフロー

**データの形がどう変わっていくか**に注目した資料です。
関数の呼び出し順は [処理の流れ](04-processing-flow.md) を参照してください。

## 全体図

```mermaid
flowchart TD
    OSM[("OpenStreetMap<br/>way / node ＋ タグ")]
    G1["道路グラフ MultiDiGraph（福岡県全域）<br/>ノード 245,061 / エッジ 684,162"]
    CACHE[("GraphML ＋ pickle<br/>キャッシュ")]
    G2["リスク付きグラフ<br/>各エッジに risk, reasons"]
    R["Route<br/>通るエッジの列＋集計値"]
    C["Caution のリスト<br/>地点・種別・説明文"]
    GJ[("GeoJSON<br/>route / baseline / cautions")]
    TS["RouteData<br/>TypeScript の型付きオブジェクト"]
    UI["画面<br/>地図・サイドパネル"]

    OSM -- "① 取得・グラフ化" --> G1
    G1 <-- "保存 / 読み込み" --> CACHE
    G1 -- "② スコア付与" --> G2
    G2 -- "③ 経路探索 (α)" --> R
    G2 --> C
    R -- "④ 要注意判定" --> C
    R -- "⑤ 変換・保存" --> GJ
    C -- "⑤" --> GJ
    GJ -- "⑥ API の応答（GET /api/route）" --> TS
    TS -- "⑦⑧ 描画" --> UI
```

丸数字は [機能一覧](01-features.md) の番号に対応します。
以下、各段階のデータを**実データ**で示します（城南線の区間と、六本松→天神のルート）。

---

## ① OpenStreetMap → 道路グラフ

### 変換前：OSM の way（概念図）

```
way 33040782
  形:   node A → node B → node C → node D   （点の並び）
  タグ: highway=tertiary, name=城南線, lanes=4, oneway=no, width=10
```

- 道路の性質（種別・車線数・名前）は、node ではなく **way（線）のタグ**に付いています。
- タグの値は、OSM 上ではすべて**文字列**です。

### 変換後：MultiDiGraph のノードとエッジ

**ノード（交差点）**
```python
{'y': 33.5771148, 'x': 130.3761001, 'highway': 'traffic_signals', 'street_count': 4}
```

**エッジ（道路区間）**　キー `(312506452, 312506498, 0)` ＝（始点ノード, 終点ノード, 番号）
```python
osmid:    33040782
highway:  'tertiary'
lanes:    '4'                  # 文字列のまま
name:     '城南線'
oneway:   False
reversed: False
length:   165.44...            # OSMnx が計算したメートル
geometry: LINESTRING (130.376 33.577, ..., 130.375 33.579)
```

### この段階で起きる変化

| 変化 | 内容 |
|---|---|
| way → エッジへ組み替え | 交差点から交差点までを1エッジにする（simplify）。1つの way が複数エッジに**分かれる**ことも、複数の way が1エッジに**まとまる**こともある |
| タグがリストになる | まとめた way 同士で値が違うと、`highway=['residential', 'unclassified']` のようなリストになる（4,737本中213本） |
| 双方向の道は2本になる | 対面通行の道は、往復の有向エッジ2本で表す |
| `length` が増える | OSMnx が球面上の距離を計算して追加する |
| 途中の node のタグは消える | 取り除かれた node のタグ（横断歩道など）は残らない |

詳しくは [features/01-fetch.md](features/01-fetch.md)。

---

## ② リスク付きグラフ

①のエッジに、2つの属性が**追加**されます（元の属性はそのまま）。

```python
# 城南線のエッジ（tertiary・合計4車線・対面通行）
risk:    0.30000000000000004       # 0.2（主な市道）+ 0.2 × 0.5（片側2車線）
reasons: ['主な市道(tertiary)', '片側2車線']
```

- `risk` は 0〜1 の小数です。`0.30000000000000004` は浮動小数点の誤差で、⑤で小数第2位に丸めます。
- `reasons` は、リスクの根拠を人が読める形で残したものです。画面のポップアップにそのまま表示されます。
- 文字列の `lanes='4'` は、計算のときに数値へ変換します（グラフ上の値は書き換えません）。

詳しくは [features/02-scoring.md](features/02-scoring.md)。

---

## ③ Route（ルート）

```python
Route(
    alpha=2.0,
    nodes=[1809619548, 1809619549, 1809619495, ...],              # 54個
    edges=[(1809619548, 1809619549, 0), (1809619549, 1809619495, 0), ...],  # 53本
    length_m=3299.0,             # 総距離
    mean_risk=0.28,              # 距離で重み付けした平均リスク
    high_risk_length_m=73.6,     # risk ≥ 0.7 の道を走る距離
)
```

- `nodes` だけでなく `edges`（3つ目の番号まで）を持つのは、同じ2交差点間に複数の道がありうるためです。「どの道を通ったか」を⑤で正しく描くのに必要です。
- 比較用に、α=0 の最短経路（`length_m=2910.2`, `mean_risk=0.60`）も同じ形で作ります。

詳しくは [features/03-routing.md](features/03-routing.md)。

---

## ④ Caution（要注意ポイント）

```python
Caution(
    node=1855642814,
    lat=33.5896693, lon=130.3932189,
    turn_angle_deg=91,                                   # +は右折
    kinds=['right_turn_major', 'merge_to_major'],
    messages=['右折：明治通り（片側2車線）の交差点',
              '合流：明治通り（片側2車線）に入ります'],
)
```

- 1地点に複数の種別が当てはまることがあるので、`kinds` と `messages` はリストです。
- 当てはまる種別がない交差点は、リストに含めません。

詳しくは [features/04-caution.md](features/04-caution.md)。

---

## ⑤ GeoJSON ファイル

`backend/data/output/` に出力します。

| ファイル | 中身 | Feature の種類 |
|---|---|---|
| `route.geojson` | このルート（区間ごと） | LineString × 53 |
| `baseline.geojson` | 最短経路（α=0） | LineString × 43 |
| `cautions.geojson` | 要注意ポイント | Point × 5 |
| `preview.geojson` | 上の3つ＋色指定（geojson.io での確認用） | — |

**route.geojson の1区間**
```json
{
  "type": "Feature",
  "geometry": { "type": "LineString", "coordinates": [[130.379512, 33.578202], [130.379712, 33.578133], ...] },
  "properties": {
    "layer": "route.segment",
    "risk": 0.3,
    "reasons": ["主な市道(tertiary)", "片側2車線"],
    "highway": "tertiary", "name": "城南線", "length_m": 45.1,
    "lanes": 4, "oneway": false
  }
}
```

FeatureCollection の直下には、ルート全体の集計値を `metadata` として入れます。
```json
"metadata": { "alpha": 2.0, "length_m": 3299.0, "mean_risk": 0.28, "high_risk_length_m": 73.6 }
```

**cautions.geojson の1地点**
```json
{
  "type": "Feature",
  "geometry": { "type": "Point", "coordinates": [130.393219, 33.589669] },
  "properties": {
    "layer": "caution.turn",
    "kinds": ["right_turn_major", "merge_to_major"],
    "messages": ["右折：明治通り（片側2車線）の交差点", "合流：明治通り（片側2車線）に入ります"],
    "turn_angle_deg": 91
  }
}
```

### この段階で起きる変化

| 変化 | 理由 |
|---|---|
| 座標が `[経度, 緯度]` の配列になる | GeoJSON の仕様 |
| 座標を小数第6位（約0.1m）、risk を第2位に丸める | ファイルサイズを抑え、誤差の表示を防ぐ |
| リストのタグは `"・"` でつないだ文字列にする | 表示しやすくするため（`"residential・unclassified"`） |
| `layer` が付く | frontend が描き方を切り替えるための目印 |
| グラフの情報（ノード ID・他の道路）は落ちる | 表示に必要なものだけを渡す |

詳しくは [features/05-export.md](features/05-export.md)。

---

## ⑥ GeoJSON → TypeScript の型付きオブジェクト

```
backend：plan_to_geojson() → {"route": …, "baseline": …, "cautions": …, "waypoints": …}
     │  HTTP（GET /api/route、JSON）
     ▼
frontend：fetch → response.json()
     ▼
RouteData = { route: RouteCollection, baseline: RouteCollection, cautions: CautionCollection, waypoints: WaypointCollection }
```

JSON の中身は同じまま、TypeScript の**型**が付きます（`types.ts`）。型は backend の `web/schemas.py` から OpenAPI を通じて自動で作ります（[データ読み込み](features/06-data-loading.md#型定義typests)）。次は、作られる型を読みやすく書いたものです。
```ts
type RouteSegmentProps = {
  layer: 'route.segment'
  risk: number
  reasons: string[]
  highway: string | null
  name: string | null
  length_m: number
}
```

- 型は⑤のスキーマに合わせて手で書いています。backend の出力を変えたら、ここも合わせる必要があります。
- 読み込みの状態は `loading` / `error` / `ready` のどれか1つとして表します。

詳しくは [features/06-data-loading.md](features/06-data-loading.md)。

---

## ⑦⑧ 画面への描画

| データ | 描画先 | 変換 |
|---|---|---|
| `route.features[i]` | 地図の線 | 座標 `[経度, 緯度]` → Leaflet 用の `[緯度, 経度]`、`risk` → 色（緑・黄・赤） |
| `baseline.features[i]` | 地図の灰色の点線 | 座標の変換のみ |
| `cautions.features[i]` | 地図の紫の丸、パネルの一覧 | `kinds` → 日本語ラベル（`right_turn_major` → 「右折」） |
| `route.metadata` / `baseline.metadata` | パネルの比較表 | m → km、遠回り率 = 距離の比 − 1 |

座標の順番が GeoJSON と Leaflet で逆なので、変換は `geo.ts` の `toLatLng` 1か所にまとめています。

詳しくは [features/07-map.md](features/07-map.md)、[features/08-side-panel.md](features/08-side-panel.md)。
