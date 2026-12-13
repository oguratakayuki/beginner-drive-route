/**
 * backend の API（GET /api/route, GET /api/area）からルートと対象エリアを取得する。
 * 開発中は Vite の proxy で /api を backend（localhost:8000）へ転送している（vite.config.ts）。
 */
import type { Feature, MultiPolygon, Polygon } from 'geojson'
import { useEffect, useState } from 'react'
import type { LatLng } from './geo'
import type { CautionCollection, RouteCollection, SceneKind, WaypointCollection } from './types'

export type RouteData = {
  route: RouteCollection // リスクを考慮したルート
  baseline: RouteCollection // 比較用の最短経路（α=0）
  cautions: CautionCollection // 要注意ポイント
  waypoints: WaypointCollection // 練習シーンで立ち寄る場所（シーンを選ばなければ空）
}

export type RouteRequest = {
  origin: LatLng
  destination: LatLng
  alpha: number
  scenes: SceneKind[] // 練習したいこと（空なら経由地なし）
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
  // 練習シーンは選んだときだけ付ける（?scenes=convenience,turnaround）
  if (request.scenes.length > 0) query.set('scenes', request.scenes.join(','))
  let response: Response
  try {
    response = await fetch(`/api/route?${query}`, { signal })
  } catch {
    // fetch は、サーバーに接続できないとき（API が止まっている・通信が切れた）に例外を投げる。
    // そのままだとブラウザの英語のメッセージ（"Failed to fetch"）になるので、日本語に置き換える。
    // 中止したリクエストもここに来るが、呼び出し側（useRoute）で無視している。
    throw new Error(CONNECTION_ERROR)
  }
  if (!response.ok) {
    // backend はエラーのとき {"detail": "出発地が対象エリアの外です…"} の形で理由を返す
    // （400・503 と、想定外のエラーの 500）。
    // 422（検証エラー）では detail が配列になるので、文字列のときだけそのまま使う。
    const body: unknown = await response.json().catch(() => null)
    const detail =
      typeof body === 'object' && body !== null && 'detail' in body ? body.detail : null
    if (typeof detail === 'string') throw new Error(detail)
    // detail のない 5xx は、開発サーバーの中継（proxy）が backend につながらなかったときなどに返る
    throw new Error(
      response.status >= 500
        ? `${CONNECTION_ERROR}（${response.status}）`
        : `ルートを取得できませんでした（${response.status}）`,
    )
  }
  return (await response.json()) as RouteData
}

const CONNECTION_ERROR = 'サーバーに接続できませんでした。時間をおいてやり直してください'

/** 取得し終えた結果。どのリクエストに対する結果かを key で覚えておく */
/** 対象エリア（福岡県）の境界線。backend が県境を簡略化して返す */
export type AreaOutline = Feature<Polygon | MultiPolygon>

/**
 * 対象エリアの境界線を1回だけ取得するフック（取得できるまでは null）。
 * 取得に失敗しても枠が出ないだけで、ルートの取得や表示には影響しないので、エラーは表示しない
 * （backend が止まっているときは、ルートの方でエラーが表示される）。
 */
export function useArea(): AreaOutline | null {
  const [area, setArea] = useState<AreaOutline | null>(null)
  useEffect(() => {
    const controller = new AbortController()
    fetch('/api/area', { signal: controller.signal })
      .then((response) => (response.ok ? (response.json() as Promise<AreaOutline>) : null))
      .then(setArea)
      .catch(() => {}) // 中止・通信エラーのときは枠を出さないだけ
    return () => controller.abort()
  }, []) // 依存配列が空なので、最初の描画のあとに1回だけ実行される
  return area
}

type Result = { key: string; data: RouteData | null; error: string | null }

/** 地点や α が変わるたびにルートを取り直すフック */
export function useRoute({ origin, destination, alpha, scenes }: RouteRequest): RouteState {
  const [result, setResult] = useState<Result | null>(null)
  // 今のリクエストを表す文字列。最後の結果の key と違えば「取得中」とみなす
  // （取得中かどうかを別の state にすると、effect の中で同期的に更新することになるため）。
  const key = `${origin}|${destination}|${alpha}|${scenes}`

  useEffect(() => {
    // スライダーを動かすと短い間隔でリクエストが続く。新しいリクエストを出したら古い方を中止し、
    // 遅れて届いた古い結果で画面が上書きされないようにする。
    const controller = new AbortController()
    fetchRoute({ origin, destination, alpha, scenes }, controller.signal)
      .then((data) => setResult({ key, data, error: null }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return // 中止したリクエストは何もしない
        const message = error instanceof Error ? error.message : String(error)
        setResult({ key, data: null, error: message })
      })
    return () => controller.abort()
  }, [key, origin, destination, alpha, scenes])

  const loading = result?.key !== key
  return {
    data: result?.data ?? null, // 取得中は直前のルートを描いたままにする
    loading,
    error: loading ? null : (result?.error ?? null),
  }
}
