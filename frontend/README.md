# frontend

backend の API（`GET /api/route`）から取得したルートを地図に表示する React + TypeScript アプリ。
設計は [docs/design/step2.md](../docs/design/step2.md)・[step3.md](../docs/design/step3.md) を参照。

先に backend で API を起動しておきます（`uv run uvicorn saferoute.web.api:app --reload --port 8000`）。
開発サーバーは `/api` へのリクエストを `localhost:8000` へ転送します（`vite.config.ts`）。

```bash
npm install
npm run dev     # http://localhost:5173
npm run build   # 型チェック + 本番ビルド
npm run lint
```
