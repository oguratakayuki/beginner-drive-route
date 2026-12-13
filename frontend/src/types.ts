/**
 * backend が出力する GeoJSON の型。
 * docs/design/step1.md §5 のスキーマと対応させている。backend 側を変えたらここも合わせる。
 */
import type { Feature, FeatureCollection, LineString, Point } from 'geojson'

/** ルートの1区間（道路区間）の属性 */
export type RouteSegmentProps = {
  layer: 'route.segment'
  risk: number // 0〜1
  reasons: string[] // リスクの理由（例: "主要地方道(primary)"）
  highway: string | null
  name: string | null
  length_m: number
}

/** ルート全体の集計値（FeatureCollection の metadata） */
export type RouteSummary = {
  alpha: number
  length_m: number
  mean_risk: number
  high_risk_length_m: number
  accident_count: number // 通る交差点・区間で記録された事故の合計
  accident_period: string | null // 事故データの期間（例: "2019〜2025年"）。読み込んでいなければ null
  skills: SkillCount[] // このルートで練習できる動作（回数 0 のものは入らない）
}

/** 練習できる動作1種類と回数（backend の practice.SKILLS） */
export type SkillCount = {
  kind: string // 例: "right_turn_signal"
  label: string // 例: "信号のある交差点で右折"
  count: number
}

export type RouteSegment = Feature<LineString, RouteSegmentProps>

export type RouteCollection = FeatureCollection<LineString, RouteSegmentProps> & {
  metadata: RouteSummary
}

/** 要注意ポイントの種別 */
export type CautionKind =
  | 'sharp_turn'
  | 'right_turn_major'
  | 'merge_to_major'
  | 'complex_junction'
  | 'accident_hotspot'

export type CautionProps = {
  layer: 'caution.turn'
  kinds: CautionKind[]
  messages: string[]
  turn_angle_deg: number
  accident_count: number // この交差点で記録された事故の件数
}

export type Caution = Feature<Point, CautionProps>

export type CautionCollection = FeatureCollection<Point, CautionProps>

/** 練習シーンの種類（backend の waypoints.SCENES と同じ） */
export type SceneKind = 'convenience' | 'turnaround'

/** 経由地（練習シーンで立ち寄る場所）の属性 */
export type WaypointProps = {
  layer: 'waypoint'
  order: number // 立ち寄る順（1 から）
  scene: SceneKind
  name: string | null // OSM の名前（名前のない駐車場は null）
  area_m2: number | null // 駐車場の広さ
}

export type Waypoint = Feature<Point, WaypointProps>

export type WaypointCollection = FeatureCollection<Point, WaypointProps> & {
  metadata: { unavailable: SceneKind[] } // 近くに寄れる候補がなかったシーン
}
