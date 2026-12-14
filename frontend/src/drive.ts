/**
 * 走行のデモ（#23）の計算。ルートに沿って「何秒後にどこにいるか」「次の案内は何か」を求める。
 *
 * 画面（React・Leaflet）を知らない純粋な関数だけを置き、tests/drive.test.ts で確かめる。
 * Node のテストから直接読み込むので、型以外の import はしない（拡張子なしの import を Node が解決できないため）。
 *
 * 考え方：
 *   1. ルートの区間（道路1本ずつ）を、座標の点の列（Track）にする。各点に「出発からの距離」と
 *      「出発からの時間」を持たせる。時間は、道路の種別ごとの目安の速さで走ったときのもの。
 *   2. 再生中は、経過時間 t から、t をはさむ2点を二分探索で探し、その間を比例配分して位置を出す。
 *   3. 案内リストの手順（steps）は「前の手順からの距離」を持つので、足し合わせると
 *      「出発から何 m の地点か」になる。今の距離より先にある最初の手順が、次の案内。
 */

/** 選べる早送りの倍率（×20 なら、目安の速さで20秒かかる道を1秒で進む） */
export const DRIVE_RATES = [10, 20, 40]

/** ルートの区間のうち、走行に使う部分だけ（API の RouteSegment はこの形を満たす） */
export type DriveSegment = {
  geometry: { coordinates: number[][] } // [経度, 緯度] の列（GeoJSON の順番）
  properties: { highway: string | null; length_m: number }
}

/** 走る道筋の点1つ */
export type TrackPoint = {
  lat: number
  lon: number
  distance: number // 出発からの距離（m）
  time: number // 出発からの時間（秒。目安の速さで走ったとき）
}

/** ある時刻の車の位置 */
export type DrivePosition = {
  lat: number
  lon: number
  distance: number // 出発からの距離（m）
  bearing: number // 進む向き（北が 0°、時計回り。東が 90°）
}

/**
 * 道路の種別ごとの目安の速さ（km/h）。法定速度ではなく、アニメーションの緩急を付けるための値。
 * 書いていない種別（residential・unclassified・service など、住宅街の道）は DEFAULT_SPEED_KMH。
 */
export const SPEED_KMH: Record<string, number> = {
  motorway: 80,
  trunk: 60,
  primary: 50,
  secondary: 40,
  tertiary: 40,
  motorway_link: 40,
  trunk_link: 40,
  primary_link: 30,
  secondary_link: 30,
  tertiary_link: 30,
}
export const DEFAULT_SPEED_KMH = 30

/** 区間の目安の速さ（m/秒）。highway は "primary,secondary" のように複数のこともあるので、最初のものを使う */
export function speedOf(highway: string | null): number {
  const kind = highway?.split(',')[0] ?? ''
  return ((SPEED_KMH[kind] ?? DEFAULT_SPEED_KMH) * 1000) / 3600
}

/**
 * ルートの区間を、距離と時間つきの点の列にする。
 *
 * 区間の長さは backend の length_m（OSM のグラフの長さ）を正とし、区間の中の点の間は、
 * 座標から求めた長さの比で割り振る。こうすると、案内リストの距離（同じ length から作る）とずれない。
 */
export function buildTrack(segments: DriveSegment[]): TrackPoint[] {
  const track: TrackPoint[] = []
  for (const segment of segments) {
    // [経度, 緯度] → { lat, lon }
    const coords = segment.geometry.coordinates.map(([lon, lat]) => ({ lat, lon }))
    if (coords.length === 0) continue
    const pieces = coords.slice(1).map((point, i) => flatDistance(coords[i], point))
    const raw = pieces.reduce((sum, d) => sum + d, 0) // Ruby の pieces.sum
    const speed = speedOf(segment.properties.highway)

    if (track.length === 0) track.push({ ...coords[0], distance: 0, time: 0 })
    pieces.forEach((piece, i) => {
      // 座標の長さが 0（同じ点が続く）のときは、区間の長さを等分する
      const share = raw > 0 ? piece / raw : 1 / pieces.length
      const length = segment.properties.length_m * share
      const last = track[track.length - 1]
      track.push({
        ...coords[i + 1],
        distance: last.distance + length,
        time: last.time + length / speed,
      })
    })
  }
  return track
}

/** 走り終えるまでの時間（秒。早送りする前） */
export function durationOf(track: TrackPoint[]): number {
  return track.at(-1)?.time ?? 0
}

/** 経過時間 time（秒）のときの車の位置。範囲の外は、出発地・到着地に止める */
export function positionAt(track: TrackPoint[], time: number): DrivePosition {
  if (track.length === 1) return { ...track[0], bearing: 0 }
  // time をはさむ2点（track[i] と track[i + 1]）を探す
  const i = Math.max(0, Math.min(lastIndexAtOrBefore(track, time), track.length - 2))
  const a = track[i]
  const b = track[i + 1]
  const span = b.time - a.time
  const ratio = span > 0 ? Math.min(Math.max((time - a.time) / span, 0), 1) : 1
  return {
    lat: a.lat + (b.lat - a.lat) * ratio,
    lon: a.lon + (b.lon - a.lon) * ratio,
    distance: a.distance + (b.distance - a.distance) * ratio,
    bearing: bearingOf(a, b),
  }
}

/** 案内の手順が、出発から何 m の地点にあるか（前の手順からの距離を足し合わせる） */
export function stepDistances(steps: { distance_m: number }[]): number[] {
  let total = 0
  return steps.map((step) => (total += step.distance_m))
}

/**
 * 今の距離から見た、次の案内。index は steps の添字、remaining は残りの距離（m）。
 * すべて通り過ぎたら（到着したら）、最後の手順（到着）を残り 0 で返す。
 */
export function nextGuide(
  distances: number[],
  distance: number,
): { index: number; remaining: number } {
  const index = distances.findIndex((d) => d > distance)
  if (index < 0) return { index: distances.length - 1, remaining: 0 }
  return { index, remaining: distances[index] - distance }
}

/** track の中で、time 以下の最後の点の番号（二分探索。点が多い長いルートでも毎フレーム速く探せる） */
function lastIndexAtOrBefore(track: TrackPoint[], time: number): number {
  let low = 0
  let high = track.length - 1
  while (low < high) {
    const mid = Math.ceil((low + high) / 2)
    if (track[mid].time <= time) low = mid
    else high = mid - 1
  }
  return low
}

// 緯度1度あたりの長さ（m）。経度1度は、これに cos(緯度) を掛けた長さになる
const METERS_PER_DEGREE = 111_320

/** 2点の間の長さ（m）。数百 m の範囲なので、地球を平面とみなした近似で十分 */
function flatDistance(a: { lat: number; lon: number }, b: { lat: number; lon: number }): number {
  const dy = (b.lat - a.lat) * METERS_PER_DEGREE
  const dx = (b.lon - a.lon) * METERS_PER_DEGREE * Math.cos((a.lat * Math.PI) / 180)
  return Math.hypot(dx, dy)
}

/** a から b へ進む向き（北が 0°、時計回り） */
function bearingOf(a: { lat: number; lon: number }, b: { lat: number; lon: number }): number {
  const dy = b.lat - a.lat
  const dx = (b.lon - a.lon) * Math.cos((a.lat * Math.PI) / 180)
  const degrees = (Math.atan2(dx, dy) * 180) / Math.PI
  return (degrees + 360) % 360
}
