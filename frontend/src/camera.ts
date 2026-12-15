/**
 * 車の目線のカメラの動きを、ルートを取得したときに事前に計算する（#23）。
 *
 * 以前は「1フレームでこれだけ向きを近づける」という方法で毎フレームなめらかにしていたため、
 * フレームの間隔によって動きが均一にならず、交差点で止まったときに画面がブレていた。
 * ここでは、カメラの向きを「出発からの距離」の関数として、ルート全体について先に計算しておく。
 * 再生中は、今の距離と見下ろし具合（lift）から、カメラの位置・高さ・傾き・向きを読むだけにする。
 * 同じ距離なら必ず同じカメラになるので、何度再生しても同じ動きになる。
 *
 * drive.ts と同じく、Node のテストから読み込むので、型以外は拡張子つきで import する。
 */
import {
  approachBearing,
  type DrivePosition,
  lookBearing,
  pointAtDistance,
  positionAt,
  type TrackPoint,
  turnToward,
} from './drive.ts'

// 運転席の目線のカメラ。目の高さ（約1.2m）より少し上げ、交差点の先が見えるようにする
export const CAMERA_ALTITUDE_M = 4
export const CAMERA_PITCH = 80 // 0° は真下、90° は水平
// カメラは、道筋の上の少し先（m）を見る。曲がる手前から向きが変わり始める
const LOOK_AHEAD_M = 20
// 向きをなめらかにする距離（m）。曲がり角で、この距離ほどかけて向きを変える。
// 実際のルート（約3.3km）を ×5 で再生して測り、1フレームの向きの変化が 3° 以下になり、
// 直線で道路の向きとのずれ（中央値）が 3〜4° に収まる値にした（4m だと最大 7°／フレームでカクついた）
const SMOOTHING_M = 12
// 交差点で止まったときのカメラ（lift = 1）。交差点の 40m 手前・高さ 35m に引き、
// 視線がちょうど交差点に当たる傾き（atan(40 / 35) ≒ 49°）で見下ろす
const LIFT_BACK_M = 40
const LIFT_ALTITUDE_M = 35
const LIFT_PITCH = (Math.atan2(LIFT_BACK_M, LIFT_ALTITUDE_M) * 180) / Math.PI

/** 距離ごとのカメラの向き（step m おき） */
export type BearingProfile = { step: number; bearings: number[] }

/** カメラの置き方（MapLibre の calculateCameraOptionsFromCameraLngLatAltRotation に渡す） */
export type CameraPose = { lat: number; lon: number; altitude: number; pitch: number; bearing: number }

/**
 * ルート全体について、距離ごとのカメラの向きを計算する。
 *
 * 1. 各地点で「少し先（LOOK_AHEAD_M）を見る向き」を求める
 * 2. 前から順に、なめらかにする（曲がり角で急に回らないように）
 * 3. 後ろから順にも同じことをする（前からだけだと、曲がったあとに向きが遅れてついてくるため。
 *    前後の両方からならすと、曲がり角の前後で対称な、遅れのない動きになる）
 */
export function bearingProfile(track: TrackPoint[]): BearingProfile {
  // ルートを取得する前（道筋が空）は、向きもない。bearingAt は 0°（北）を返す
  if (track.length === 0) return { step: 1, bearings: [] }
  const total = track.at(-1)?.distance ?? 0
  // 長いルートでも点の数が増えすぎないよう、間隔を広げる（20,000点まで）
  const step = Math.max(1, total / 20000)
  const count = Math.floor(total / step) + 1
  const raw: number[] = []
  for (let i = 0; i < count; i++) {
    const distance = i * step
    const point = pointAtDistance(track, distance)
    // 到着地の先には点がないので、そこでは一つ前の向きを使う
    const fallback = raw.at(-1) ?? positionAt(track, 0).bearing
    raw.push(lookBearing(track, { ...point, distance, bearing: fallback }, LOOK_AHEAD_M))
  }
  const ratio = 1 - Math.exp(-step / SMOOTHING_M) // 1 step 進むごとに近づける割合
  const forward = [...raw]
  for (let i = 1; i < count; i++) forward[i] = turnToward(forward[i - 1], raw[i], ratio)
  const bearings = [...forward]
  for (let i = count - 2; i >= 0; i--) bearings[i] = turnToward(bearings[i + 1], forward[i], ratio)
  return { step, bearings }
}

/** 距離 distance m でのカメラの向き（前後の点の間を、0° をまたぐ向きも考えて補間する） */
export function bearingAt(profile: BearingProfile, distance: number): number {
  const { step, bearings } = profile
  if (bearings.length === 0) return 0
  const x = Math.min(Math.max(distance / step, 0), bearings.length - 1)
  const i = Math.floor(x)
  if (i >= bearings.length - 1) return bearings[bearings.length - 1]
  return turnToward(bearings[i], bearings[i + 1], x - i)
}

/** ゆっくり始まり、ゆっくり終わる曲線（0〜1 → 0〜1）。止まるときのカメラの上下に使う */
export function easeInOut(t: number): number {
  const x = Math.min(Math.max(t, 0), 1)
  return x * x * (3 - 2 * x)
}

/**
 * 今の位置・見下ろし具合（lift、0〜1）・止まっている交差点（focus、距離 m）から、カメラの置き方を決める。
 * lift = 0 は運転席の目線、1 は交差点の手前上から見下ろす。その間は比例でつなぐ。
 */
export function cameraPose(
  track: TrackPoint[],
  profile: BearingProfile,
  position: DrivePosition,
  lift: number,
  focus: number | null,
): CameraPose {
  const driving = bearingAt(profile, position.distance)
  // 見下ろすときは、交差点に入ってくる向きから見る（矢印で曲がる先が分かるように）
  const bearing = focus === null ? driving : turnToward(driving, approachBearing(track, focus), lift)
  const camera = pointAtDistance(track, position.distance - LIFT_BACK_M * lift)
  return {
    ...camera,
    bearing,
    altitude: CAMERA_ALTITUDE_M + (LIFT_ALTITUDE_M - CAMERA_ALTITUDE_M) * lift,
    pitch: CAMERA_PITCH + (LIFT_PITCH - CAMERA_PITCH) * lift,
  }
}
