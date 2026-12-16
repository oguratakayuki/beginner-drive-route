# 機能一覧

このアプリは、地図で出発地と到着地を選ぶと、**初心者ドライバーにとって走りやすいルート**と、
ルート上の**要注意ポイント**（右折・合流など）を計算し、地図に表示します。

## 全体像

```mermaid
flowchart LR
    subgraph backend["backend（Python）"]
        F1[1. 道路グラフ取得] --> F2[2. リスクスコア]
        F9[9. ルート API] --> F3[3. ルート探索] --> F4[4. 要注意ポイント] --> F5[5. GeoJSON 変換]
        F2 -. "起動時に1回" .-> F9
        F11[11. 事故データ取り込み] --> F10[("10. DB<br/>PostgreSQL + PostGIS")]
        F1 -. "道路の写し" .-> F12[12. 事故の割り当て]
        F10 <--> F12
        F12 -. "件数" .-> F13[13. 事故件数の反映]
        F13 --> F2
        OSM2[(Overpass API)] --> F14[14. 練習シーンの候補地] --> F10
        F10 -. "候補地" .-> F15[15. 経由地の選択]
        F3 --> F15
        F3 --> F16[16. 練習できること]
        F4 --> F17[17. 案内リスト]
    end
    subgraph frontend["frontend（React + TypeScript）"]
        F6[6. データ読み込み] --> F7[7. 地図表示]
        F6 --> F8[8. サイドパネル]
        F7 -- "地点を置く・動かす" --> F6
        F8 -- "α を変える" --> F6
        F8 --> F18[18. 走行のデモ] --> F19[19. 車の目線]
        F8 --> F20[20. ストリートビューへのリンク]
    end
    F6 -- "GET /api/route" --> F9
    F5 -- "GeoJSON（JSON）" --> F6
```

ルートの計算はすべて backend で行い、frontend は地点・α・練習シーンを API に送って、返ってきた GeoJSON と案内リストを表示します。
走行のデモ・車の目線のための計算（車の位置・カメラの向き・車線の線・ストリートビューのリンク）は、見せ方のための計算なので frontend で行います（ルートを取得したときに1回だけ計算し、再生中は読むだけ）。
道路グラフの取得とスコア付与（機能1・2）は、API サーバーの起動時に1回だけ行います。

## 機能の一覧

| # | 機能 | 概要 | 入力 → 出力 | 主なファイル |
|---|---|---|---|---|
| 1 | [道路グラフ取得](features/01-fetch.md) | 福岡県の境界と、その中の車道を OpenStreetMap から取得し、交差点＝ノード、道路区間＝エッジのグラフにする。初回だけ取得し（約46分）、以降はキャッシュを読む | 地名 → 県境 `TargetArea`、`MultiDiGraph` | `config.py`, `fetch.py`, `area.py` |
| 2 | [リスクスコア](features/02-scoring.md) | 道路区間ごとに 0〜1 のリスクと理由文を付ける。3つのリスク要因の重み付き和 | グラフ → `risk`, `reasons` 付きグラフ | `scoring/factors.py`, `roads.py`, `scoring/score.py` |
| 3 | [ルート探索](features/03-routing.md) | `距離 × (1 + α × リスク)` が最小の経路を探す。α=0 なら普通の最短経路 | グラフ＋出発地・目的地 → `Route` | `routing.py` |
| 4 | [要注意ポイント](features/04-caution.md) | ルート上の交差点で曲がる角度を計算し、右折・合流・鋭角カーブ・複雑な交差点を判定する | グラフ＋`Route` → `Caution` のリスト | `caution.py`, `roads.py`, `geo.py` |
| 5 | [GeoJSON 出力](features/05-export.md) | ルート・最短経路・要注意ポイントを GeoJSON にする（API の応答、またはファイル） | `Route`, `Caution` → GeoJSON | `export.py`, `scripts/run_route.py` |
| 6 | [データ読み込み](features/06-data-loading.md) | 地点・α が変わるたびに API からルートを取り直す。古いリクエストは中止する | 地点・α → `RouteState` | `data.ts`, `types.ts`（型は backend から自動生成） |
| 7 | [地図表示](features/07-map.md) | ルートをリスクで色分けし、最短経路・要注意ポイント・出発/到着を描く。「出発地／到着地を変える」を押したときだけ、クリックで地点を置き、ドラッグで動かす（編集モード）。「全体を表示」ボタン | `RouteData` → 地図 | `components/RouteMap.tsx`, `geo.ts`, `risk.ts` |
| 8 | [サイドパネル](features/08-side-panel.md) | 地点の選択・α のスライダー・最短経路との比較表・凡例・ルートの案内（クリックで地図移動。[機能17](features/17-route-steps.md)） | `RouteState` → パネル | `components/SidePanel.tsx`, `App.tsx` |
| 9 | [ルート API](features/09-api.md) | `GET /api/route` で地点と α を受け取り、機能3〜5をその場で実行して返す。入力の誤りは日本語の理由付きで 400 | 地点・α → GeoJSON 4つと案内リスト | `api.py`, `schemas.py`, `service.py`, `network.py` |
| 10 | [データベースと開発環境](features/10-database.md) | Docker Compose で DB（PostgreSQL + PostGIS）と backend を起動する。テーブルは Alembic のマイグレーションで作る。記録・集計するデータ（事故データなど）の置き場所 | `DATABASE_URL` → テーブル `accidents` | `compose.yaml`, `db.py`, `migrations/` |
| 11 | [交通事故データの取り込み](features/11-accident-import.md) | 警察庁のオープンデータ（2019〜2025年）から福岡県の事故を読み取り、度分秒を10進数にして DB に保存する（144,368件）。取り込み直しても重複しない | CSV → `accidents` | `accidents.py`, `accident_store.py`, `scripts/import_accidents.py` |
| 12 | [事故の道路への割り当て](features/12-accident-assignment.md) | 道路グラフの写しを DB に置き、事故を PostGIS の最近傍検索で最寄りの交差点（30m・交差点付近は60m 以内）か道路区間（30m 以内）に割り当てる | `accidents` ＋ グラフ → `accident_assignments` | `road_store.py`, `scripts/assign_accidents.py` |
| 13 | [事故件数のスコアへの反映](features/13-accident-risk.md) | 件数を経験ベイズで平滑化し、区間は `AccidentFactor`、交差点はルートのコストへの負担と「事故多発」の要注意ポイントにする。画面に「事故の記録」と出典を表示 | `accident_assignments` → グラフの `accident_score` | `accident_risk.py`, `accident_store.py`, `scoring/`, `scripts/compare_accidents.py` |
| 14 | [練習シーンの候補地](features/14-practice-spots.md) | OSM から駐車場のあるコンビニ（366件）と、方向転換できる広い駐車場（2,359件）を集める | Overpass API → `practice_spots` | `spots.py`, `fetch.py`, `spot_store.py`, `scripts/fetch_spots.py` |
| 15 | [経由地の選択（練習シーン）](features/15-waypoints.md) | 出発地・到着地の近くの候補地から、総コストが最小になる経由地の組み合わせと順番を選び、それを通るルートを作る | 出発地・到着地・シーン → `StopPlan`（`WaypointRoute`）。API の `scenes` と画面の「練習したいこと」 | `waypoints.py`, `spot_store.py`, `service.py`, `api.py`, `SidePanel.tsx`, `RouteMap.tsx` |
| 16 | [このルートで練習できること](features/16-practice-skills.md) | ルートに含まれる右折（信号あり・なし）・左折・合流・車線変更ができる区間を数え、最短経路と並べて表示する | ルート → `SkillCount` の一覧（`metadata.skills`） | `practice.py`, `export.py`, `SidePanel.tsx` |
| 17 | [ルートの案内リスト](features/17-route-steps.md) | ルートを「出発 → 右折 → 合流 → 立ち寄る → 到着」の順番の手順にし、直進は距離にまとめる。要注意ポイントの一覧を統合し、どの行もクリックで地図が移動する | ルート・要注意ポイント・経由地 → `Step` の一覧（API の `steps`） | `guidance.py`, `service.py`, `export.py`, `schemas.py`, `SidePanel.tsx`, `App.tsx` |
| 18 | [走行のデモ](features/18-demo-drive.md) | ルートに沿って車のマークを進め、地図の上に「120m 先 右折」のような次の案内を出す（説明用のアニメーション）。速さは道路の種別ごとの目安（×1〜×40）。要注意の交差点などで5秒止まり、確認することを出す | ルート・案内リスト → 車の位置と次の案内 | `drive.ts`, `DriveLayer.tsx`, `SidePanel.tsx`, `App.tsx` |
| 19 | [車の目線のプレビュー（試作）](features/19-driver-view.md) | 上に車の目線の 3D の街（OSM の建物と道路、MapLibre）、下に地図を並べ、一緒に動かす。カメラの動きはルートを取得したときに事前に計算する。ルート上の道には、OSM の車線数から白線を目安として描く | ルート・要注意ポイント → 車の目線の映像 | `DriverView.tsx`, `camera.ts`, `tiles.ts`, `lanes.ts` |
| 20 | [ストリートビューへのリンク](features/20-streetview-link.md) | 案内リストで選んだ手順・要注意ポイントのポップアップ・交差点で止まったときのカードに、交差点の少し手前から交差点を見る向きで開く、ストリートビューのリンクを出す | 手順・道筋 → Google マップの URL | `streetview.ts`, `drive.ts`, `StreetViewLink.tsx` |

backend のファイルは `backend/src/saferoute/` の下の4つの層（`core/` 純粋な計算・`infra/` DB と OSM・`app/` 処理の流れ・`web/` API と GeoJSON）に分けて置いています（[ADR-001](design/adr-001-package-layout.md)）。frontend のファイルは `frontend/src/` の下にあります。

## 補助スクリプト（backend/scripts/）

| スクリプト | 用途 |
|---|---|
| `inspect_graph.py` | 道路属性の欠損率・値の分布を確認する（スコアの設計前に使用） |
| `compare_alpha.py` | α を変えたときの距離・リスクの変化を表で比較する |
| `compare_accidents.py` | 事故の重みを変えたときの距離・通る場所の事故件数を比較する |
| `try_waypoints.py` | 練習シーンの経由地つきルートを、いくつかの区間で作って距離と時間を確かめる |
| `run_route.py` | 出発地・目的地・α を指定して GeoJSON ファイルを出力する（API と同じ `service.py` を使う。geojson.io での確認用） |

## 実行例（六本松駅付近 → 天神駅付近、α=2）

| 指標 | このルート | 最短経路（α=0） |
|---|---|---|
| 距離 | 3,281m（+13%） | 2,910m |
| 平均リスク | 0.38 | 0.68 |
| 幹線道路（risk≥0.7）を走る距離 | 124m | 1,276m |
| 通る場所の事故（2019〜2025年） | 114件 | 336件 |
| 要注意ポイント | 11地点（うち事故多発 8） | — |

## テスト

| 対象 | 方法 |
|---|---|
| backend | pytest 279件（Factor、スコア合算、ルート探索、角度計算、判定ルール、GeoJSON の構造、対象エリアの判定、入力チェック、API、DB とマイグレーション、事故データの読み取り、事故の割り当て、平滑化、練習シーンの候補地、経由地の選択、練習できる動作の数え方、案内リスト、層の間の依存の向き、失敗したときの扱い）と ruff。DB のテスト10件は Docker の DB が必要 |
| frontend | TypeScript（strict）による型チェック、oxlint、`npm test`（node:test。走行のデモ・車の目線のカメラの計算・ストリートビューのリンク・車線の線） |
| 画面の動作 | Playwright で実際にクリックして確認（ポップアップ、一覧クリックでの地図移動、最短経路の切替、地点の選択・ドラッグ（編集モードのときだけ）、α、エリア外のエラー表示、県全域での長距離ルート・海の上のエラー、案内リスト、走行のデモ、交差点で止まる動き、車の目線の上下の表示、ストリートビューのリンク、車線の線） |
