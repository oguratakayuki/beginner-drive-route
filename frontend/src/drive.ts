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

/**
 * 選べる早送りの倍率（×20 なら、目安の速さで20秒かかる道を1秒で進む）。
 * ×1 は目安の速さそのまま（六本松→天神で約7分）。車の目線では ×1〜×5 が見やすい
 */
export const DRIVE_RATES = [1, 2, 5, 10, 20, 40]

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

/**
 * 今の位置から ahead m 先の道筋の上の点を見る向き（車の目線のカメラの向き）。
 * 今の区間の向きをそのまま使うと、曲がり角でカメラが一瞬で回ってしまう。少し先を見ると、
 * 曲がる手前から自然に向きが変わる（人が運転するときも、曲がる先を見る）。
 */
export function lookBearing(track: TrackPoint[], position: DrivePosition, ahead: number): number {
  const target = pointAtDistance(track, position.distance + ahead)
  if (Math.abs(target.lat - position.lat) + Math.abs(target.lon - position.lon) < 1e-9) {
    return position.bearing // 到着地の先には点がないので、今の向きのまま
  }
  return bearingOf(position, target)
}

/** 出発から distance m の道筋の上の点（範囲の外は、出発地・到着地） */
export function pointAtDistance(track: TrackPoint[], distance: number): { lat: number; lon: number } {
  if (track.length === 1) return track[0]
  const i = Math.max(0, Math.min(lastIndexAtOrBefore(track, distance, 'distance'), track.length - 2))
  const a = track[i]
  const b = track[i + 1]
  const span = b.distance - a.distance
  const ratio = span > 0 ? Math.min(Math.max((distance - a.distance) / span, 0), 1) : 1
  return { lat: a.lat + (b.lat - a.lat) * ratio, lon: a.lon + (b.lon - a.lon) * ratio }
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

/**
 * 向き current を、目標の向き target へ ratio の割合だけ近づける（カメラの向きをなめらかにする）。
 * 350° → 10° のように 0° をまたぐときは、遠回り（-340°）ではなく近い方（+20°）へ回る。
 */
export function turnToward(current: number, target: number, ratio: number): number {
  const diff = ((target - current + 540) % 360) - 180 // -180〜180 の差にそろえる
  return (current + diff * ratio + 360) % 360
}

/**
 * track の中で、key（時間か距離）が value 以下の最後の点の番号。
 * 二分探索なので、点が多い長いルートでも毎フレーム速く探せる。
 */
function lastIndexAtOrBefore(
  track: TrackPoint[],
  value: number,
  key: 'time' | 'distance' = 'time',
): number {
  let low = 0
  let high = track.length - 1
  while (low < high) {
    const mid = Math.ceil((low + high) / 2)
    if (track[mid][key] <= value) low = mid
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

// ===========================================================================
// 交差点で止まる（車の目線のデモで、交差点の手前で数秒止まって説明を厚く出す）
// ===========================================================================

/** 交差点で止まる時間（ミリ秒。早送りの倍率に関係なく、実際の時間） */
export const HOLD_MS = 5000

/**
 * どの手順で止まるか。
 * - caution：要注意ポイントのある交差点と、立ち寄る場所（既定）
 * - turns：右左折・合流のすべて（と、要注意・立ち寄る場所）
 * - none：止まらない
 */
export type HoldMode = 'caution' | 'turns' | 'none'

const TURN_KINDS = new Set(['right_turn_signal', 'right_turn', 'left_turn', 'merge'])

/** 手順ごとに、止まるかどうか（steps と同じ順番の true / false の配列）。出発・到着では止まらない */
export function holdFlags(
  steps: { kind: string; caution_index: number | null }[],
  mode: HoldMode,
): boolean[] {
  return steps.map((step) => {
    if (mode === 'none' || step.kind === 'start' || step.kind === 'arrive') return false
    const important = step.caution_index !== null || step.kind === 'stop'
    return mode === 'turns' ? important || TURN_KINDS.has(step.kind) : important
  })
}

/**
 * from m から to m まで進むあいだに通る、止まる手順の番号（なければ -1）。
 * from ちょうどの手順は含めない（止まったあと、同じ交差点でもう一度止まらないように）。
 */
export function nextHold(distances: number[], flags: boolean[], from: number, to: number): number {
  return distances.findIndex((d, i) => flags[i] && d > from && d <= to)
}

/** 出発から distance m の地点に着く時刻（秒）。止まる交差点の位置に、車をぴったり止めるのに使う */
export function timeAtDistance(track: TrackPoint[], distance: number): number {
  if (track.length === 1) return 0
  const i = Math.max(0, Math.min(lastIndexAtOrBefore(track, distance, 'distance'), track.length - 2))
  const a = track[i]
  const b = track[i + 1]
  const span = b.distance - a.distance
  const ratio = span > 0 ? Math.min(Math.max((distance - a.distance) / span, 0), 1) : 1
  return a.time + (b.time - a.time) * ratio
}

/** distance m の地点に、手前から入ってくる向き（交差点を見下ろすカメラの向き） */
export function approachBearing(track: TrackPoint[], distance: number, back = 20): number {
  return bearingOf(pointAtDistance(track, distance - back), pointAtDistance(track, distance))
}

/** ストリートビューを開く位置と向き（北が 0°、時計回り） */
export type Viewpoint = { lat: number; lon: number; heading: number }

/**
 * ストリートビューを開くとき、交差点からどれだけ手前に下がるか（m）。
 * 交差点の真上からだと、足元しか見えず、交差する道や横断歩道の全体が分からない。
 * 手前に下がって交差点の方を向くと、運転席から交差点に近づくときの景色になる
 */
export const VIEW_BACK_M = 25

/**
 * 案内の手順ごとに、ストリートビューを開く位置と向き。
 * 位置は、道筋に沿って手順の地点から back m 手前。向きは、そこから手順の地点（交差点）を見る向き。
 * ただし、ひとつ前の手順（前の交差点）より手前には下がらない（曲がる前の、別の道から見てしまうため）。
 * 出発は手前に道筋がないので、その地点から進んでいく向き。道筋が空なら空の配列。
 */
export function stepViewpoints(track: TrackPoint[], steps: { distance_m: number }[], back = VIEW_BACK_M): Viewpoint[] {
  if (track.length < 2) return []
  const distances = stepDistances(steps)
  return distances.map((distance, i) => {
    const target = pointAtDistance(track, distance)
    if (i === 0) {
      return { ...target, heading: bearingOf(target, pointAtDistance(track, distance + 20)) }
    }
    const shift = Math.min(back, distance - distances[i - 1])
    if (shift < 1) {
      // 前の手順がすぐ手前（同じ交差点など）：下がらずに、進んでくる向きで見る
      return { ...target, heading: approachBearing(track, distance) }
    }
    const from = pointAtDistance(track, distance - shift)
    return { ...from, heading: bearingOf(from, target) }
  })
}

/**
 * 交差点で曲がる方向を示す矢印の形（GeoJSON の座標。[経度, 緯度]）。
 * 道筋に沿って、交差点の before m 手前から after m 先までを矢印の軸にし、先端に三角形を付ける。
 */
export function arrowGeometry(
  track: TrackPoint[],
  distance: number,
  before = 25,
  after = 20,
): { shaft: number[][]; head: number[][] } {
  const shaft: number[][] = []
  for (let d = distance - before; d <= distance + after; d += 2) {
    const p = pointAtDistance(track, d)
    shaft.push([p.lon, p.lat])
  }
  const end = pointAtDistance(track, distance + after)
  const bearing = bearingOf(pointAtDistance(track, distance + after - 4), end)
  // 先端（4m 先）と、根元の左右（3m ずつ）
  const tip = offset(end, bearing, 4)
  const left = offset(end, bearing - 90, 3)
  const right = offset(end, bearing + 90, 3)
  const head = [left, tip, right, left].map((p) => [p.lon, p.lat])
  return { shaft, head }
}

/** 点から、向き bearing（北が 0°、時計回り）へ meters m 進んだ点 */
function offset(
  point: { lat: number; lon: number },
  bearing: number,
  meters: number,
): { lat: number; lon: number } {
  const radians = (bearing * Math.PI) / 180
  const north = Math.cos(radians) * meters
  const east = Math.sin(radians) * meters
  return {
    lat: point.lat + north / METERS_PER_DEGREE,
    lon: point.lon + east / (METERS_PER_DEGREE * Math.cos((point.lat * Math.PI) / 180)),
  }
}
