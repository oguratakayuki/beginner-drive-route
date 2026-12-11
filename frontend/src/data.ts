/**
 * backend が出力した GeoJSON を読み込む。
 * ファイルは `npm run data` で public/data/ にコピーしておく。
 */
import { useEffect, useState } from 'react'
import type { CautionCollection, RouteCollection } from './types'

export type RouteData = {
  route: RouteCollection // リスクを考慮したルート
  baseline: RouteCollection // 比較用の最短経路（α=0）
  cautions: CautionCollection // 要注意ポイント
}

/** 読み込み中・失敗・成功の3状態。どれか1つだけが成り立つように union 型にする */
export type LoadState =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | { status: 'ready'; data: RouteData }

async function fetchJson<T>(path: string): Promise<T> {
  const response = await fetch(path)
  if (!response.ok) {
    throw new Error(`${path} を読み込めませんでした（${response.status}）`)
  }
  return (await response.json()) as T
}

export async function loadRouteData(): Promise<RouteData> {
  const base = `${import.meta.env.BASE_URL}data`
  const [route, baseline, cautions] = await Promise.all([
    fetchJson<RouteCollection>(`${base}/route.geojson`),
    fetchJson<RouteCollection>(`${base}/baseline.geojson`),
    fetchJson<CautionCollection>(`${base}/cautions.geojson`),
  ])
  return { route, baseline, cautions }
}

/** コンポーネントから使う読み込み用フック */
export function useRouteData(): LoadState {
  const [state, setState] = useState<LoadState>({ status: 'loading' })

  useEffect(() => {
    // 読み込み完了前にコンポーネントが消えた場合に、古い結果で state を更新しないためのフラグ
    let cancelled = false
    loadRouteData()
      .then((data) => {
        if (!cancelled) setState({ status: 'ready', data })
      })
      .catch((error: unknown) => {
        if (!cancelled) setState({ status: 'error', message: String(error) })
      })
    return () => {
      cancelled = true
    }
  }, [])

  return state
}
