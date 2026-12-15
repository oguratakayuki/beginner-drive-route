import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  // MapLibre GL（車の目線の表示）は、地図の処理を別のファイル（worker）で動かし、その場所を
  // 自分のファイルの位置から探す。Vite の事前バンドルに含めると位置が変わり worker を読めないので、外す
  optimizeDeps: { exclude: ['maplibre-gl'] },
  build: {
    // ビルドしたファイルが 500kB を超えると警告が出る。MapLibre を含む車の目線の部分（約1.1MB）は、
    // 「車の目線」を選んだときに後から読み込み、最初の表示には影響しないので、上限を上げる
    chunkSizeWarningLimit: 1200,
  },
  server: {
    // 開発中は /api で始まるリクエストを backend（uvicorn, ポート 8000）へ転送する。
    // ブラウザからは同じオリジン（localhost:5173）に見えるので、CORS の設定が要らない。
    proxy: { '/api': 'http://localhost:8000' },
  },
})
