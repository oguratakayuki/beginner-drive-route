/**
 * 車の目線で描く、ルート上の道の車線の線（#34）。ルートを取得したときに1回だけ計算する。
 *
 * 地図タイルの道路には車線数がないので、自分のルートの道だけ、backend から受け取った OSM の lanes タグで描く。
 * 道の中心線（OSM の道の線）を左右にずらして、端の線・中央線・車線の境の線を作る。
 *
 *   lanes タグがある道：車線の数で道幅を等分し、境に線を引く（対面通行の真ん中は中央線）
 *   lanes タグがない道：端の線だけ（日本の住宅街の細い道は、もともと中央線がないことが多い）
 *
 * 道幅は、車の目線の地図で道路を描いている幅（DriverView の ROAD_WIDTHS_M と同じ、道路の種類ごとの目安）を使う。
 * こうすると、線は必ず灰色の道路の上に乗る（OSM の width タグを使うと、道路の帯からはみ出すことがある）。
 *
 * 線の形は、ここで座標をずらして作っておく。MapLibre の line-offset を区間ごとの値で使うと、
 * 「地物の値 × ズーム」の式になり、近くの線がずれて描かれる（近くの道路が広がりすぎた問題と同じ。機能19）。
 *
 * Node のテストから直接読み込むので、型以外の import はしない。
 */

/** ルートの区間（backend の RouteSegment のうち、ここで使う部分） */
export type LaneSegment = {
  geometry: { coordinates: number[][] } // [経度, 緯度] の列
  properties: { highway: string | null; lanes: number | null; oneway: boolean }
}

/** 線の種類：端の線・中央線（対面通行の真ん中）・車線の境の線（点線） */
export type MarkingKind = 'edge' | 'center' | 'lane'

export type Marking = { kind: MarkingKind; coordinates: number[][] }

// 道路の種類（OSM の highway）ごとの道幅（m）。DriverView の ROAD_WIDTHS_M（地図タイルのレイヤーごとの幅）と同じ値
const ROAD_WIDTH_M: Record<string, number> = {
  motorway: 13,
  trunk: 13,
  primary: 13,
  secondary: 8,
  tertiary: 8,
  residential: 4,
  unclassified: 4,
  living_street: 4,
  service: 3,
}
const LINK_WIDTH_M = 7 // ランプ（trunk_link など）
const DEFAULT_WIDTH_M = 4
export const EDGE_INSET_M = 0.5 // 端の線を、道路の縁からどれだけ内側に引くか
const METERS_PER_DEGREE = 111_320 // 緯度1度の長さ（m）。経度1度は、これに cos(緯度) を掛けた長さ
const MAX_MITER = 3 // 鋭い角で、ずらした点が遠くへ飛ばないようにする上限（何倍まで）

/** 道路の種類から、道幅（m）。highway は「residential・unclassified」のように結合されていることがあるので、最初のもの */
export function roadWidthOf(highway: string | null): number {
  const first = highway?.split('・')[0] ?? ''
  if (first.endsWith('_link')) return LINK_WIDTH_M
  return ROAD_WIDTH_M[first] ?? DEFAULT_WIDTH_M
}

/**
 * ルートの区間から、車線の線を作る。
 * 道幅・車線数・一方通行が同じ区間が続くところは1本につないでからずらす（区間の境目で線が切れないように）。
 */
export function laneMarkings(segments: LaneSegment[]): Marking[] {
  const markings: Marking[] = []
  for (const run of joinRuns(segments)) {
    const { width, lanes, oneway } = run
    const edge = width / 2 - EDGE_INSET_M // 中心から端の線までの距離
    // 端の線（左右）
    markings.push({ kind: 'edge', coordinates: offsetLine(run.coordinates, -edge) })
    markings.push({ kind: 'edge', coordinates: offsetLine(run.coordinates, edge) })
    if (lanes === null || lanes < 2) continue
    // 端の線の間を車線の数で等分し、境に線を引く。対面通行の真ん中の境は中央線
    for (let i = 1; i < lanes; i++) {
      const kind: MarkingKind = !oneway && i * 2 === lanes ? 'center' : 'lane'
      markings.push({ kind, coordinates: offsetLine(run.coordinates, -edge + (2 * edge * i) / lanes) })
    }
  }
  return markings
}

type Run = { width: number; lanes: number | null; oneway: boolean; coordinates: number[][] }

/** 道幅・車線数・一方通行が同じで、つながっている区間を1本にまとめる */
function joinRuns(segments: LaneSegment[]): Run[] {
  const runs: Run[] = []
  for (const segment of segments) {
    const coords = segment.geometry.coordinates
    if (coords.length < 2) continue
    const width = roadWidthOf(segment.properties.highway)
    const { lanes, oneway } = segment.properties
    const last = runs.at(-1)
    const tail = last?.coordinates.at(-1)
    const connected = tail !== undefined && tail[0] === coords[0][0] && tail[1] === coords[0][1]
    if (last && connected && last.width === width && last.lanes === lanes && last.oneway === oneway) {
      last.coordinates.push(...coords.slice(1)) // つなぎ目の点は重ねない
    } else {
      runs.push({ width, lanes, oneway, coordinates: [...coords] })
    }
  }
  return runs
}

/**
 * 線を、進む向きの右へ offset m ずらす（負なら左）。
 * 各点で、前後の辺の「右向きの垂線」の平均の方向へずらす。角では、辺から offset m 離れるように長めにずらす（マイター）。
 * 短い距離なので、緯度経度をそのまま平面（m）とみなして計算する。
 */
export function offsetLine(coordinates: number[][], offset: number): number[][] {
  if (coordinates.length < 2 || offset === 0) return coordinates.map((c) => [...c])
  const [lon0, lat0] = coordinates[0]
  const kx = METERS_PER_DEGREE * Math.cos((lat0 * Math.PI) / 180) // 経度1度の長さ（m）
  const points = coordinates.map(([lon, lat]) => [(lon - lon0) * kx, (lat - lat0) * METERS_PER_DEGREE])
  // 辺ごとの、右向きの単位の垂線（進む向き (dx, dy) を時計回りに90°回した (dy, -dx)）。長さ0の辺は null
  const normals = points.slice(1).map((p, i) => {
    const dx = p[0] - points[i][0]
    const dy = p[1] - points[i][1]
    const length = Math.hypot(dx, dy)
    return length > 0 ? [dy / length, -dx / length] : null
  })
  return points.map((p, i) => {
    const before = nearest(normals, i - 1, -1)
    const after = nearest(normals, i, 1)
    const a = before ?? after
    const b = after ?? before
    if (!a || !b) return coordinates[i].map((c) => c) // 全部の辺の長さが0（ずらす向きがない）
    let nx = a[0] + b[0]
    let ny = a[1] + b[1]
    const length = Math.hypot(nx, ny)
    if (length < 1e-9) {
      // 折り返し（180°の角）：前の辺の垂線のまま
      nx = a[0]
      ny = a[1]
    } else {
      nx /= length
      ny /= length
    }
    // 角の半分の cos で割ると、両側の辺から offset m 離れた点になる（鋭い角では上限をかける）
    const scale = Math.min(1 / Math.max(nx * a[0] + ny * a[1], 1e-9), MAX_MITER)
    const x = p[0] + nx * offset * scale
    const y = p[1] + ny * offset * scale
    return [lon0 + x / kx, lat0 + y / METERS_PER_DEGREE]
  })
}

/** normals の i から step の向きに探して、最初の null でない垂線 */
function nearest(normals: (number[] | null)[], i: number, step: number): number[] | null {
  for (let j = i; j >= 0 && j < normals.length; j += step) {
    if (normals[j]) return normals[j]
  }
  return null
}
