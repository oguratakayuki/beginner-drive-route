# beginner-drive-route

福岡市中央区（六本松〜天神・大濠周辺）を対象にした、初心者ドライバー向け練習ルート作成 MVP。
将来的に防犯・防災マップへ拡張することを前提に設計しています。

- `backend/` … Python：OSM 道路データ取得・リスクスコア算出・ルート探索・要注意ポイント・ルート API（FastAPI）
- `frontend/` … React + TypeScript による地図 UI（地図をクリックして出発地・到着地を選ぶ）
- `docs/` … ドキュメント（[目次](docs/README.md)：機能一覧・データフロー・ライブラリ・処理の流れ・数学・機能別の詳細・設計書）

## セットアップ（backend）

[uv](https://docs.astral.sh/uv/) を使います。

```bash
cd backend
uv sync                                   # 仮想環境の作成と依存関係のインストール
uv run python scripts/inspect_graph.py    # 道路グラフを取得し、属性の分布を表示
uv run python scripts/compare_alpha.py    # α（リスク回避度）を変えたルートの比較
uv run python scripts/run_route.py        # ルートと要注意ポイントを GeoJSON で出力
uv run pytest                             # テスト
```

`run_route.py` は `--from 緯度,経度 --to 緯度,経度 --alpha 2` で条件を変えられます。
出力された `backend/data/output/preview.geojson` を [geojson.io](https://geojson.io) にドラッグすると、
リスクで色分けしたルート・最短経路（灰色）・要注意ポイントを地図で確認できます。

初回実行時に Overpass API から道路データを取得し、`backend/data/cache/` に保存します。
2回目以降はキャッシュを使います。

## 起動（API ＋ 画面）

ターミナルを2つ使い、backend の API と frontend の開発サーバーを両方起動します。

```bash
# ターミナル1：API（http://localhost:8000/docs で API の説明ページを見られる）
cd backend
uv run uvicorn saferoute.api:app --reload --port 8000
```

```bash
# ターミナル2：画面
cd frontend
npm install
npm run dev     # http://localhost:5173 を開く
```

画面からの `/api` へのリクエストは、Vite の proxy で backend（ポート 8000）へ転送されます。
地図をクリックすると出発地・到着地を置けます（点線の枠の中）。

## データ出典

© OpenStreetMap contributors（ODbL）
