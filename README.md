# bouhan-bousai

福岡市中央区（六本松〜天神・大濠周辺）を対象にした、初心者ドライバー向け練習ルート作成 MVP。
将来的に防犯・防災マップへ拡張することを前提に設計しています。

- `backend/` … Python：OSM 道路データ取得・リスクスコア算出・ルート探索・GeoJSON 出力
- `frontend/` … React + TypeScript による地図 UI
- `docs/` … 設計ドキュメント（[ステップ1：道路データとルート計算](docs/design-step1.md)、[ステップ2：地図表示](docs/design-step2.md)）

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

## セットアップ（frontend）

backend で `run_route.py` を実行して GeoJSON を出力してから、次を実行します。

```bash
cd frontend
npm install
npm run data    # backend の出力を public/data/ にコピー
npm run dev     # http://localhost:5173 を開く
```

## データ出典

© OpenStreetMap contributors（ODbL）
