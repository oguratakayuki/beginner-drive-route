# ステップ1 設計方針：道路データ取得・リスクスコア・ルート探索

## 1. ゴール

出発地・目的地を与えると、**初心者ドライバーにとって走りやすいルート**を計算し、
ルート上の **要注意ポイント（曲がり角・交差点）** と合わせて GeoJSON で出力する。
ステップ2の React 地図はこの GeoJSON を読むだけにし、計算ロジックは Python 側に閉じ込める。

## 2. 処理の流れ

```
[OSM / Overpass API]
      │  fetch.py      … bbox で道路グラフ取得 → GraphML キャッシュ
      ▼
[道路グラフ (MultiDiGraph)]
      │  scoring/      … 各エッジに risk(0〜1) と内訳 reasons を付与
      ▼
[スコア付きグラフ]
      │  routing.py    … cost = length × (1 + α·risk) で最短経路
      ▼
[ノード列（ルート）]
      │  caution.py    … 曲がる角度・道路種別の変化から要注意ポイント抽出
      ▼
[GeoJSON]  export.py  → data/output/*.geojson → (ステップ2) React
```

各モジュールは「グラフを受け取ってグラフ（または結果）を返す」だけの関数にし、
1ファイル1責務で上から順に読めば処理が追えるようにする。

## 3. 実データの確認結果（2026-12-11 取得、`scripts/inspect_graph.py`）

| 項目 | 値 |
|---|---|
| ノード数 | 1,706 |
| 有向エッジ数 | 4,737 |
| `highway` 欠損率 | 0%（residential / tertiary / unclassified が大半） |
| `lanes` 欠損率 | 66% |
| `oneway` 欠損率 | 0%（True は 637 本） |
| `maxspeed` 欠損率 | 99% |
| `lit`（街灯） 欠損率 | 96% |

**設計への影響**

- 欠損のない **`highway`（道路種別）をスコアの主軸**にする。
- `lanes` は存在すれば使い、欠損時は道路種別から推定する。推定値を使ったことは
  `reasons` に記録し、結果の根拠を透明にする。
- `maxspeed` は事実上使えないので、MVP では採用しない。
- `lit` は OSM だけでは防犯レイヤーに足りない → **外部データ（福岡市オープンデータ等）を
  後から結合する前提**でデータ構造を設計する（§6）。

## 4. リスクスコアの算出ロジック

### 4.1 エッジ（道路区間）のリスク

リスクは **独立した「リスク要因（Factor）」の重み付き和**として定義する。

```
risk(edge) = min(1, Σ_i  w_i · f_i(edge))     f_i ∈ [0, 1]
```

各 Factor は「0〜1 のスコア」と「人が読める理由文」を返す小さなクラスにする。
新しい観点（街灯なし・浸水想定区域など）は **Factor を1つ追加するだけ**で済み、
既存のコードは変更しない（開放閉鎖原則）。

MVP の初期 Factor と根拠（重みは仮説値。ルートを見ながら調整し、記事で調整過程も示す）:

| Factor | 判定内容 | 初心者にとっての根拠 |
|---|---|---|
| `RoadClassFactor` | trunk=1.0, primary=0.8, secondary=0.5, tertiary=0.2, residential/unclassified=0.3 | 幹線道路は速度・交通量が多く車線変更や合流の判断が多い。一方、生活道路は狭く歩行者・対向車とのすれ違いがあるため 0 にはしない |
| `MultiLaneFactor` | 片側車線数が多いほど高い（合計4車線以上） | 車線変更・右折レーンへの移動が必要になる |
| `NarrowRoadFactor` | 対面通行かつ合計1車線 | すれ違い時に寄せる・待つといった判断が必要 |

**Factor の重み（`scoring/score.py` の `DEFAULT_FACTORS`、仮説値）**

| Factor | 重み | 考え方 |
|---|---|---|
| `RoadClassFactor` | 1.0 | 値そのものを 0〜1 で調整済みなので、そのまま効かせる |
| `MultiLaneFactor` | 0.2 | 道路種別への上乗せ。片側1車線→0、2車線→0.5、3車線以上→1.0 |
| `NarrowRoadFactor` | 0.2 | 道路種別への上乗せ |

例: 片側2車線の primary = 0.8 + 0.2×0.5 = **0.9**、対面1車線の生活道路 = 0.3 + 0.2×1.0 = **0.5**（secondary と同程度）

**OSM タグのゆれへの対処**

- 複数の way をまとめた区間は `highway` / `lanes` がリストになる → リスクが高い方（車線数は最大値）を採用する。
- `*_link`（ランプ）は本線と同じ種別として扱う。表にない種別は生活道路と同じ 0.3 とする。
- `lanes` が欠損しているときは、実データの傾向から**片側の車線数**を推定する（trunk/primary=2、
  secondary/tertiary=1）。「合計」ではなく「片側」で持つのは、上下線が分かれた幹線道路
  （一方通行2本で表現される）にも同じ表を使うため。生活道路は推定しない
  （1車線か2車線か根拠がないため、`NarrowRoadFactor` も判定しない）。

**実データへの適用結果（4,737 エッジ）**: risk=0.2: 924 / 0.3: 3,341 / 0.4〜0.7: 289 / 0.9: 66 / 1.0: 117

### 4.2 経路コスト

```
cost(edge) = length_m × (1 + α · risk(edge))
```

- `α`（リスク回避度）は「risk=1 の道を何倍の距離に感じるか」を決めるパラメータ。
  α=3 なら幹線道路 100m を 400m 相当として扱う。
- **距離とリスクを同じ単位（メートル）で比較できる**ため、
  「何 m の遠回りなら許容するか」と直感的に説明できる。
- α=0 にすると通常の最短経路になるので、比較用のベースラインとして使える。

### 4.3 交差点・曲がり角（要注意ポイント）

ルート上の連続する 3 ノード (A→B→C) について、B での進行方向の変化を
方位角（bearing）の差から計算する。日本は左側通行なので **右折＝対向車線を横切る**点を重視する。

| 種別 | 判定条件 | 根拠 |
|---|---|---|
| `sharp_turn` | 方向変化 ≥ 120° | 鋭角の曲がり角はハンドル操作量が大きく、見通しも悪い |
| `right_turn_major` | 右折、かつ交差道路が secondary 以上 | 対向車の切れ目を判断する必要がある |
| `merge_to_major` | 道路種別ランクが上がる方向への進入（例：residential → primary） | 流れの速い道への合流 |
| `complex_junction` | 接続道路数 `street_count` ≥ 5 | 五差路以上は進行方向の判断が難しい |

**MVP の割り切り**: NetworkX の最短経路はノード上の右左折コストを直接扱えない。
そのため MVP では、ルートを決めた後に要注意ポイントを**抽出・表示する**ところまでにとどめる。
右折回避まで経路探索に組み込む場合は、グラフを「エッジ間の遷移」に変換する
line graph 方式で実装する（拡張課題として記事のネタにする）。

## 5. 出力 GeoJSON のスキーマ

すべての Feature は共通の `properties` を持たせ、フロントエンドは `layer` で描画を切り替える。

```jsonc
// route.geojson … ルート（区間ごとに分割して色分けできるようにする）
{ "type": "Feature",
  "geometry": { "type": "LineString", "coordinates": [...] },
  "properties": {
    "layer": "route.segment",
    "risk": 0.62,
    "reasons": ["幹線道路(primary)", "片側2車線以上（推定）"],
    "highway": "primary", "length_m": 184.3 } }

// cautions.geojson … 要注意ポイント
{ "type": "Feature",
  "geometry": { "type": "Point", "coordinates": [130.39, 33.58] },
  "properties": {
    "layer": "caution.turn",
    "kind": "right_turn_major",
    "message": "右折：幹線道路(secondary)を横切ります",
    "turn_angle_deg": 88 } }
```

## 6. 防犯・防災レイヤーへの拡張方針

拡張は次の 2 つの経路で行い、どちらも既存コードを変更せずに追加できるようにする。

1. **ルート計算に影響させる**（例：街灯のない道・浸水想定区域を避ける）
   → 外部データをエッジに空間結合し、新しい Factor（`UnlitFactor`, `FloodZoneFactor`）を追加する。
2. **地図に表示するだけ**（例：避難所・防犯カメラ・交番）
   → `layers/` に「外部データを読み込み、共通スキーマの GeoJSON を返す」ローダーを追加する。
   `layer` 名は `safety.streetlight` / `disaster.shelter` / `disaster.flood_zone` のように
   名前空間で区切る。

想定データソース: 福岡市オープンデータ（避難所・街路灯など）、国土数値情報（浸水想定区域）、
ハザードマップポータルサイト。

## 7. ディレクトリ構成（ステップ1）

```
backend/
  pyproject.toml
  src/saferoute/
    config.py        # 対象エリア・パスなどの前提条件
    fetch.py         # OSM 取得とキャッシュ
    scoring/
      factors.py     # RiskFactor の定義（ここを増やして拡張する）
      score.py       # グラフ全エッジにスコアを付与
    routing.py       # 重み付き最短経路
    caution.py       # 要注意ポイント抽出（角度計算など）
    export.py        # GeoJSON 出力
    layers/          # （将来）防犯・防災データのローダー
  scripts/
    inspect_graph.py # 道路属性の分布確認
    run_route.py     # 出発地・目的地を指定して GeoJSON を出力
  tests/             # 角度計算・Factor など純粋関数のテスト
  data/cache, data/output   # git 管理外
```

## 8. 実装の順番

1. ✅ 環境構築・OSM 取得・属性分布の確認
2. ✅ `scoring/`：Factor とスコア付与 ＋ テスト
3. `routing.py`：α を変えたルートの比較（α=0 との差を確認）
4. `caution.py`：角度計算 ＋ テスト
5. `export.py` と `run_route.py`：GeoJSON 出力 → geojson.io で目視確認
