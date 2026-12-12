# frontend

ステップ1（backend）が出力した GeoJSON を地図に表示する React + TypeScript アプリ。
設計は [docs/design/step2.md](../docs/design/step2.md) を参照。

```bash
npm install
npm run data    # backend/data/output/*.geojson を public/data/ にコピー
npm run dev     # http://localhost:5173
npm run build   # 型チェック + 本番ビルド
npm run lint
```
