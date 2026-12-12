import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // 開発中は /api で始まるリクエストを backend（uvicorn, ポート 8000）へ転送する。
    // ブラウザからは同じオリジン（localhost:5173）に見えるので、CORS の設定が要らない。
    proxy: { '/api': 'http://localhost:8000' },
  },
})
