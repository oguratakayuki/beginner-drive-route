# 機能一覧

このアプリは、出発地と目的地を与えると、**初心者ドライバーにとって走りやすいルート**と、
ルート上の**要注意ポイント**（右折・合流など）を計算し、地図に表示します。

## 全体像

```mermaid
flowchart LR
    subgraph backend["backend（Python）"]
        F1[1. 道路グラフ取得] --> F2[2. リスクスコア] --> F3[3. ルート探索] --> F4[4. 要注意ポイント] --> F5[5. GeoJSON 出力]
    end
    subgraph frontend["frontend（React + TypeScript）"]
        F6[6. データ読み込み] --> F7[7. 地図表示]
        F6 --> F8[8. サイドパネル]
    end
    F5 -- "GeoJSON ファイル<br/>（npm run data でコピー）" --> F6
```

計算はすべて backend で済ませ、frontend は結果の GeoJSON を読んで表示するだけにしています。

## 機能の一覧

| # | 機能 | 概要 | 入力 → 出力 | 主なファイル |
|---|---|---|---|---|
| 1 | [道路グラフ取得](features/01-fetch.md) | OpenStreetMap から車道を取得し、交差点＝ノード、道路区間＝エッジのグラフにする。初回だけ取得し、以降はキャッシュを読む | 範囲（bbox）→ `MultiDiGraph` | `config.py`, `fetch.py` |
| 2 | [リスクスコア](features/02-scoring.md) | 道路区間ごとに 0〜1 のリスクと理由文を付ける。3つのリスク要因の重み付き和 | グラフ → `risk`, `reasons` 付きグラフ | `scoring/factors.py`, `scoring/score.py` |
| 3 | [ルート探索](features/03-routing.md) | `距離 × (1 + α × リスク)` が最小の経路を探す。α=0 なら普通の最短経路 | グラフ＋出発地・目的地 → `Route` | `routing.py` |
| 4 | [要注意ポイント](features/04-caution.md) | ルート上の交差点で曲がる角度を計算し、右折・合流・鋭角カーブ・複雑な交差点を判定する | グラフ＋`Route` → `Caution` のリスト | `caution.py`, `geo.py` |
| 5 | [GeoJSON 出力](features/05-export.md) | ルート・最短経路・要注意ポイントを GeoJSON ファイルにする | `Route`, `Caution` → `*.geojson` | `export.py`, `scripts/run_route.py` |
| 6 | [データ読み込み](features/06-data-loading.md) | GeoJSON を fetch し、読み込み中・失敗・成功の状態を管理する | `*.geojson` → `RouteData` | `data.ts`, `types.ts` |
| 7 | [地図表示](features/07-map.md) | ルートをリスクで色分けし、最短経路・要注意ポイント・出発/到着を描く。クリックで理由をポップアップ表示 | `RouteData` → 地図 | `components/RouteMap.tsx`, `geo.ts`, `risk.ts` |
| 8 | [サイドパネル](features/08-side-panel.md) | 最短経路との比較表・凡例・要注意ポイント一覧（クリックで地図移動）を表示する | `RouteData` → パネル | `components/SidePanel.tsx`, `App.tsx` |

backend のファイルは `backend/src/saferoute/`、frontend のファイルは `frontend/src/` の下にあります。

## 補助スクリプト（backend/scripts/）

| スクリプト | 用途 |
|---|---|
| `inspect_graph.py` | 道路属性の欠損率・値の分布を確認する（スコアの設計前に使用） |
| `compare_alpha.py` | α を変えたときの距離・リスクの変化を表で比較する |
| `run_route.py` | 出発地・目的地・α を指定して GeoJSON を出力する（機能1〜5をまとめて実行） |

## 実行例（六本松駅付近 → 天神駅付近、α=2）

| 指標 | このルート | 最短経路（α=0） |
|---|---|---|
| 距離 | 3,299m（+13%） | 2,910m |
| 平均リスク | 0.28 | 0.60 |
| 幹線道路（risk≥0.7）を走る距離 | 74m | 1,276m |
| 要注意ポイント | 5地点 | — |

## テスト

| 対象 | 方法 |
|---|---|
| backend | pytest 65件（Factor、スコア合算、ルート探索、角度計算、判定ルール、GeoJSON の構造）と ruff |
| frontend | TypeScript（strict）による型チェック、oxlint |
| 画面の動作 | Playwright で実際にクリックして確認（ポップアップ、一覧クリックでの地図移動、最短経路の切替） |
