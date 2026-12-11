# bouhan-bousai

福岡市中央区（六本松〜天神・大濠周辺）を対象にした、初心者ドライバー向け練習ルート作成 MVP。
将来的に防犯・防災マップへ拡張することを前提に設計しています。

- `backend/` … Python：OSM 道路データ取得・リスクスコア算出・ルート探索・GeoJSON 出力
- `frontend/` … （ステップ2）React + TypeScript による地図 UI
- `docs/` … 設計ドキュメント（[ステップ1設計方針](docs/design-step1.md)）

## セットアップ（backend）

[uv](https://docs.astral.sh/uv/) を使います。

```bash
cd backend
uv sync                                   # 仮想環境の作成と依存関係のインストール
uv run python scripts/inspect_graph.py    # 道路グラフを取得し、属性の分布を表示
```

初回実行時に Overpass API から道路データを取得し、`backend/data/cache/` に保存します。
2回目以降はキャッシュを使います。

## データ出典

© OpenStreetMap contributors（ODbL）
