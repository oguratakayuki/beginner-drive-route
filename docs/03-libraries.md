# ライブラリと用途

「直接」はコードで import しているもの、「間接」は他のライブラリの内部で使われているものです。
機能番号は [機能一覧](01-features.md) に対応します。バージョンは 2026-12-12 時点でインストールされているものです。

## backend（Python 3.12）

### 外部ライブラリ

| ライブラリ | バージョン | 直接/間接 | 用途 | 使う機能 |
|---|---|---|---|---|
| **OSMnx** | 2.2.0 | 直接 | OSM からの道路取得とグラフ化、simplify、GraphML の保存と読み込み、球面上の距離（`great_circle`）と方位角（`calculate_bearing`）の計算 | 1, 3, 4 |
| **NetworkX** | 3.7 | 直接 | グラフ構造（`MultiDiGraph`）、最短経路探索（`shortest_path` → 双方向ダイクストラ法）、1つの始点から全ノードへのコスト（`single_source_dijkstra_path_length`）、逆向きのビュー（`reverse`） | 1〜5, 15 |
| **NumPy** | 2.5.5 | 直接 | 最寄りノード探索で、全ノードとの距離をまとめて計算する（`np.array`, `np.argmin`） | 3 |
| **Shapely** | 2.2.0 | 直接 | 県境のポリゴンの中か外かの判定（`covers`, `prepare`）と、画面に送る境界線の簡略化（`simplify`）。道路の曲がった形（`geometry` の `LineString`）も表す。駐車場の面積、近くの駐車場の検索（`STRtree`） | 1, 4, 5, 9, 14 |
| **GeoPandas / pandas** | 1.2.1 / 3.1.2 | 直接 / 間接 | 県境の GeoJSON の保存と読み込み（`read_file`）。OSMnx もグラフを作るときに内部で使う | 1 |
| **requests** | 2.34.2 | 直接 | Overpass API との HTTP 通信（練習シーンの候補地の取得）。OSMnx も内部で使う | 1, 14 |
| **pyproj** | 3.8.0 | 直接 | 緯度経度を平面直角座標系（メートル）に変換し、駐車場の面積と距離を測る | 14 |
| **FastAPI** | 0.168.0 | 直接 | Web API。型ヒントからリクエストの検証と API の説明ページ（`/docs`）を自動で作る | 9 |
| **uvicorn** | 0.56.0 | 直接（起動コマンド） | FastAPI のアプリを動かすサーバー | 9 |
| **Pydantic** | 2.14 | 間接（FastAPI に付いてくる） | API の応答の型（`web/schemas.py`）。FastAPI が応答をこの型で検証し、OpenAPI に載せる | 6, 9 |
| **Starlette** | — | 間接 | FastAPI が内部で使う（HTTP の処理） | 9 |
| **SQLAlchemy** | 2.1.10 | 直接 | DB への接続とテーブルの定義（モデル）、SQL の組み立て（Rails の ActiveRecord に相当） | 10 |
| **GeoAlchemy2** | 0.21.0 | 直接 | PostGIS の図形の列（`Geometry`）と、shapely の図形との変換（`from_shape`） | 10 |
| **Alembic** | 1.20.1 | 直接 | テーブルの作成・変更の履歴（マイグレーション。`rails db:migrate` に相当） | 10 |
| **psycopg** | 3.3.10 | 間接 | SQLAlchemy が PostgreSQL に接続するときに使うドライバ（Ruby の pg gem） | 10 |

### 標準ライブラリ

| モジュール | 用途 | 使う場所 |
|---|---|---|
| `dataclasses` | 書き換えできない値・結果の型（`TargetArea`, `RoadNetwork`, `Route`, `Caution`, `FactorResult` など） | area, network, service, routing, caution, scoring |
| `pickle` | 道路グラフを速く読み込むための写しの保存（GraphML 15秒 → pickle 2秒） | fetch |
| `abc` | リスク要因の基底クラス `RiskFactor`（抽象メソッド `evaluate`） | scoring |
| `pathlib` | 保存先パスの組み立て、ディレクトリ作成 | config, export |
| `json` | GeoJSON の書き出し（`ensure_ascii=False` で日本語をそのまま保存） | export |
| `typing` | 型ヒント（`Any`、`Annotated`） | 各所、api |
| `os` | 環境変数 `DATABASE_URL` の読み取り | db |
| `zoneinfo` | 日本時間（`Asia/Tokyo`）の日時 | accidents |
| `csv` | 事故データ（Shift-JIS の CSV）を見出しの名前で読む（`DictReader`） | accidents |
| `urllib.request` | 事故データの CSV のダウンロード | scripts |
| `itertools` | 2,000件ずつに区切って DB に送る（`batched`、Python 3.12 から） | scripts |
| `contextlib` | サーバーの起動時の処理（`asynccontextmanager` で lifespan を作る） | api |
| `argparse` | `run_route.py` のコマンドライン引数 | scripts |
| `collections` | 値の件数を数える（`Counter`） | scripts |

### 開発ツール

| ツール | 用途 |
|---|---|
| **uv** | Python のバージョン管理・仮想環境・依存関係の管理（`uv sync`, `uv run`） |
| **pytest** | テスト（279件。`db` の印が付いた10件は Docker の DB が必要） |
| **Docker Compose** | DB（PostgreSQL 17 + PostGIS 3.5、`imresamu/postgis`）と backend の起動 |
| **httpx2** | FastAPI の `TestClient` が内部で使う HTTP クライアント（テストのときだけ） |
| **ruff** | lint とフォーマット |

### 使わなかったもの

| ライブラリ | 理由 |
|---|---|
| scikit-learn | OSMnx の `nearest_nodes` は、緯度経度のグラフだと scikit-learn（BallTree）を必要とする。NumPy の全探索で代わりにした（県全域の約25万ノードでも1回約5ms） |
| データベースでのルート探索（pgRouting） | 県全域に広げるときに検討したが、グラフはメモリに約1.4GB で収まり、起動も約8秒だったので、探索用のグラフはファイルとメモリのままにした（[設計書 step3 §4.6](design/step3.md)）。DB は記録・集計するデータに使う（機能10） |

## frontend（TypeScript）

### 外部ライブラリ

| ライブラリ | バージョン | 用途 | 使う機能 |
|---|---|---|---|
| **React** / react-dom | 19.3 | 画面をコンポーネントで組み立てる。状態管理（`useState`）、副作用（`useEffect`） | 6〜8 |
| **Leaflet** | 1.9 | 地図の描画（タイル表示、線・円の描画、ズーム、Webメルカトル図法での座標変換） | 7 |
| **react-leaflet** | 5.0 | Leaflet を React コンポーネントとして使う（`MapContainer`, `Polyline`, `CircleMarker`, `Popup`, `Tooltip`, `useMap`） | 7 |
| **MapLibre GL JS**（maplibre-gl） | 6.22 | ベクタータイルの地図を WebGL で描く。建物の 3D の箱、カメラを位置・高さ・向き・傾きで置く（`calculateCameraOptionsFromCameraLngLatAltRotation`）。「車の目線」を選んだときだけ読み込む | 19 |

### 型定義（開発時のみ）

| パッケージ | 用途 |
|---|---|
| `@types/geojson` | GeoJSON の型（`Position`）。`geo.ts` で使う |
| `@types/leaflet` | Leaflet の型（`LatLngTuple` など） |
| `@types/react`, `@types/react-dom`, `@types/node` | React・Node.js の型 |
| `openapi-typescript`（7.13） | OpenAPI（`openapi.json`）から TypeScript の型（`src/api/schema.ts`）を作る（`npm run gen:api`）。TypeScript 5 を必要とするので、`package.json` には入れず、`npx` で TypeScript 5.9 と一緒にその場で実行する（このリポジトリは TypeScript 7） |

### 開発ツール

| ツール | 用途 |
|---|---|
| **Vite** | 開発サーバーと本番ビルド |
| **TypeScript** | 型チェック（`strict` 有効） |
| **oxlint** | lint |
| `node:test` | テスト（Node 標準。ライブラリは足していない。`npm test`） |
| `@vitejs/plugin-react` | Vite で React（JSX）を扱う |

## 外部サービス

| サービス | 用途 | 注意点 |
|---|---|---|
| **Overpass API** | OSM データの取得（機能1、14） | 無料の公共サービス。負荷をかけないよう、初回だけ取得してキャッシュする |
| **OpenStreetMap タイルサーバー** | 地図の背景画像（機能7） | 帰属表示（© OpenStreetMap contributors）が必須。大量アクセスは利用規約で制限されている |
| **OpenFreeMap** | 車の目線の地図（ベクタータイル・スタイル。機能19） | 無料・キー不要。帰属表示（OpenFreeMap © OpenMapTiles Data from OpenStreetMap）は MapLibre が地図の右下に出す。先読みは同時4本・ルート沿いだけにして、負担をかけすぎない |
| **Google マップ（Maps URLs）** | ストリートビューを開くリンク（機能20） | URL の形式を使うだけで、API キー・画像の取得・保存はない。Google への通信は、利用者がリンクを押したときだけ |

## 動作確認でのみ使ったもの（リポジトリには含まない）

| ツール | 用途 |
|---|---|
| Playwright（playwright-core） | 手元の Chrome を自動操作して、クリック操作を確認した |
| geojson.io | 出力した GeoJSON を地図上で目視確認した |
| Pillow（Python） | Playwright で撮ったスクリーンショットから、README の動画（アニメーション WebP）を作った |

## 機能ごとの対応表

| 機能 | 主なライブラリ |
|---|---|
| 1. 道路グラフ取得 | OSMnx（＋ requests, GeoPandas, Shapely）, NetworkX |
| 2. リスクスコア | NetworkX（エッジの走査のみ）。計算はすべて自作 |
| 3. ルート探索 | NetworkX（`shortest_path`）, OSMnx（`great_circle`）, NumPy |
| 4. 要注意ポイント | OSMnx（`calculate_bearing`）, NetworkX |
| 5. GeoJSON 出力 | `json`（標準ライブラリ）。変換は自作 |
| 6. データ読み込み | React（`useState`, `useEffect`）, ブラウザの `fetch` |
| 7. 地図表示 | Leaflet, react-leaflet |
| 8. サイドパネル | React |
| 18. 走行のデモ | React, Leaflet（車のマーク）。位置の計算は自作 |
| 19. 車の目線のプレビュー | MapLibre GL JS, OpenFreeMap。カメラの向き・車線の線の計算は自作 |
| 20. ストリートビューへのリンク | なし（Google の Maps URLs の形式で URL を作るだけ） |

各ライブラリが「どの順番で呼ばれるか」は [処理の流れ](04-processing-flow.md) を参照してください。
