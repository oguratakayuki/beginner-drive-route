# beginner-drive-route

[![CI](https://github.com/oguratakayuki/beginner-drive-route/actions/workflows/ci.yml/badge.svg)](https://github.com/oguratakayuki/beginner-drive-route/actions/workflows/ci.yml)

福岡県全域を対象にした、初心者ドライバー向け練習ルート作成 MVP（ステップ3a までは福岡市中央区の六本松〜天神で作り、県全域に広げた）。
将来的に防犯・防災マップへ拡張することを前提に設計しています。

- `backend/` … Python：OSM 道路データ取得・リスクスコア算出・ルート探索・要注意ポイント・ルート API（FastAPI）
  - `src/saferoute/` は4層：`core/`（純粋な計算）・`infra/`（DB・OSM）・`app/`（処理の流れ）・`web/`（API・GeoJSON）。依存の向きは web → app → core ← infra で、テストで守っています（[ADR-001](docs/design/adr-001-package-layout.md)）
- `frontend/` … React + TypeScript による地図 UI。ボタンを押してから地図をクリックし、出発地・到着地を選ぶ。ルートの案内リスト、走行のデモ（地図の上・車の目線の 3D）、要注意の交差点のストリートビューへのリンク
- `docs/` … ドキュメント（[目次](docs/README.md)：機能一覧・データフロー・ライブラリ・処理の流れ・数学・機能別の詳細・設計書）

## デモ

![走行のデモ（説明用のアニメーション）](docs/images/demo-driver-view.webp)

六本松→天神のルートを、「車の目線（試作）」で再生したところ（×5）。上に OSM の建物と道路から組み立てた 3D の街、下に地図と現在地を出します。
要注意の交差点では5秒止まり、上から見下ろして曲がる方向の矢印と「確認すること」を出します。
ルートの説明用のアニメーションで、実際の街並みや運転の映像ではありません（[機能18](docs/features/18-demo-drive.md)・[機能19](docs/features/19-driver-view.md)）。

## セットアップ（backend）

[uv](https://docs.astral.sh/uv/) を使います。

```bash
cd backend
uv sync                                   # 仮想環境の作成と依存関係のインストール
uv run python scripts/inspect_graph.py    # 道路グラフを取得し、属性の分布を表示
uv run python scripts/compare_alpha.py    # α（リスク回避度）を変えたルートの比較
uv run python scripts/run_route.py        # ルートと要注意ポイントを GeoJSON で出力
uv run python scripts/import_accidents.py # 交通事故データ（2019〜2025年）を DB に取り込む（DB の起動が必要）
uv run python scripts/assign_accidents.py # 事故を最寄りの交差点・道路区間に割り当てる
uv run python scripts/fetch_spots.py      # 練習シーンの候補地（コンビニ・駐車場）を OSM から集める
uv run python scripts/try_waypoints.py    # 練習シーンの経由地つきルートを試す
uv run pytest                             # テスト
```

`run_route.py` は `--from 緯度,経度 --to 緯度,経度 --alpha 2` で条件を変えられます。
出力された `backend/data/output/preview.geojson` を [geojson.io](https://geojson.io) にドラッグすると、
リスクで色分けしたルート・最短経路（灰色）・要注意ポイントを地図で確認できます。

初回実行時に Overpass API から福岡県全域の道路データを取得し、`backend/data/cache/` に保存します。
**初回は約46分かかります**（約25万交差点・約68万区間。Overpass API への12回の問い合わせと混雑による待ち時間）。
2回目以降はキャッシュから数秒で読み込みます。メモリは約1.4GB 使います。

## CI（GitHub Actions）

push と PR のたびに [`.github/workflows/ci.yml`](.github/workflows/ci.yml) が次を実行します。

| ジョブ | 内容 |
|---|---|
| backend | `ruff check`・`ruff format --check`・`pytest`（PostGIS のサービスコンテナを立て、DB のテストも skip せずに実行） |
| frontend | `npm run lint`（oxlint）・`npm test`（node:test）・`npm run build`（型チェックとビルド） |
| api-types | backend の応答の型から OpenAPI と frontend の型を作り直し、コミットされたものと違えば失敗（作り直し忘れを防ぐ） |

CI では環境変数 `REQUIRE_TEST_DB=1` を付けるので、DB に接続できないときは skip ではなく失敗になります。

## 起動（API ＋ 画面）

DB（PostgreSQL + PostGIS）と backend の API は Docker Compose で、frontend の開発サーバーは手元で起動します。

```bash
# ターミナル1：DB と API（http://localhost:8000/docs で API の説明ページを見られる）
docker compose up -d                                                  # 初回はイメージの作成に数分
docker compose exec backend uv run --no-sync alembic upgrade head     # テーブルを最新の状態に
docker compose logs -f backend                                        # 受け付け開始まで約20秒
```

Docker を使わずに API だけ動かすこともできます（DB を使う機能とテストは、`docker compose up -d db` で DB だけ起動しておく）。

```bash
cd backend
uv run uvicorn saferoute.web.api:app --reload --port 8000   # 受け付け開始まで約8秒
```

```bash
# ターミナル2：画面
cd frontend
npm install
npm run dev     # http://localhost:5173 を開く
```

画面からの `/api` へのリクエストは、Vite の proxy で backend（ポート 8000）へ転送されます。
「出発地を変える」「到着地を変える」を押してから地図をクリックすると、地点を置けます（福岡県内。点線は県境）。
`--reload` はファイルを保存するたびに再起動し、そのたびに道路グラフを読み込み直します。

## 今後の課題

ここまでで MVP として一区切りにしています。残っている課題は Issue にあります。

| Issue | 内容 |
|---|---|
| [#7](https://github.com/oguratakayuki/beginner-drive-route/issues/7) | 長距離（天神→小倉）で練習シーンを2つ選ぶと、経由地の計算に約14秒かかる |
| [#8](https://github.com/oguratakayuki/beginner-drive-route/issues/8) | 練習したい動作（右折など）がルートにないとき、経由地で組み込む |
| [#9](https://github.com/oguratakayuki/beginner-drive-route/issues/9) | 公開（ホスティング）の準備 |
| [#35](https://github.com/oguratakayuki/beginner-drive-route/issues/35) | 要注意ポイント・交差点に Mapillary の路上写真を出す（保留） |

## データ出典

© OpenStreetMap contributors（ODbL）

車の目線の地図：OpenFreeMap © OpenMapTiles Data from OpenStreetMap

出典：警察庁「交通事故統計情報のオープンデータ」（https://www.npa.go.jp/publications/statistics/koutsuu/opendata/index_opendata.html）を加工して作成
