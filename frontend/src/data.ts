/**
 * backend の API（GET /api/route）からルートを取得する。
 * 開発中は Vite の proxy で /api を backend（localhost:8000）へ転送している（vite.config.ts）。
 */
import { useEffect, useState } from 'react'
import type { LatLng } from './geo'
import type { CautionCollection, RouteCollection } from './types'

export type RouteData = {
  route: RouteCollection // リスクを考慮したルート
  baseline: RouteCollection // 比較用の最短経路（α=0）
  cautions: CautionCollection // 要注意ポイント
}

export type RouteRequest = {
  origin: LatLng
  destination: LatLng
  alpha: number
}

/**
 * 取得の状態。
 * 地点を動かすたびに取り直すので、取得中も直前のルートを描いたままにできるよう、
 * 「データ」「取得中か」「エラー」を別々に持つ。
 */
export type RouteState = {
  data: RouteData | null // 最後に取得できたルート（エラーのときは null）
  loading: boolean
  error: string | null // 利用者に見せるメッセージ
}

export async function fetchRoute(request: RouteRequest, signal?: AbortSignal): Promise<RouteData> {
  const query = new URLSearchParams({
    from: request.origin.join(','),
    to: request.destination.join(','),
    alpha: String(request.alpha),
  })
  const response = await fetch(`/api/route?${query}`, { signal })
  if (!response.ok) {
    // 400 のときは backend が {"detail": "出発地が対象エリアの外です…"} の形で理由を返す。
    // 422（検証エラー）では detail が配列になるので、文字列のときだけそのまま使う。
    const body: unknown = await response.json().catch(() => null)
    const detail =
      typeof body === 'object' && body !== null && 'detail' in body ? body.detail : null
    throw new Error(
      typeof detail === 'string' ? detail : `ルートを取得できませんでした（${response.status}）`,
    )
  }
  return (await response.json()) as RouteData
}

/** 取得し終えた結果。どのリクエストに対する結果かを key で覚えておく */
type Result = { key: string; data: RouteData | null; error: string | null }

/** 地点や α が変わるたびにルートを取り直すフック */
export function useRoute({ origin, destination, alpha }: RouteRequest): RouteState {
  const [result, setResult] = useState<Result | null>(null)
  // 今のリクエストを表す文字列。最後の結果の key と違えば「取得中」とみなす
  // （取得中かどうかを別の state にすると、effect の中で同期的に更新することになるため）。
  const key = `${origin}|${destination}|${alpha}`

  useEffect(() => {
    // スライダーを動かすと短い間隔でリクエストが続く。新しいリクエストを出したら古い方を中止し、
    // 遅れて届いた古い結果で画面が上書きされないようにする。
    const controller = new AbortController()
    fetchRoute({ origin, destination, alpha }, controller.signal)
      .then((data) => setResult({ key, data, error: null }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return // 中止したリクエストは何もしない
        const message = error instanceof Error ? error.message : String(error)
        setResult({ key, data: null, error: message })
      })
    return () => controller.abort()
  }, [key, origin, destination, alpha])

  const loading = result?.key !== key
  return {
    data: result?.data ?? null, // 取得中は直前のルートを描いたままにする
    loading,
    error: loading ? null : (result?.error ?? null),
  }
}
