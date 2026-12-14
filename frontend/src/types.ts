/**
 * backend の API が返す型。
 *
 * 型そのものは書かない。backend の応答の型（backend/src/saferoute/web/schemas.py）から
 * 自動で作った src/api/schema.ts の型に、画面のコードで使う名前を付けるだけにする。
 * こうすると、backend と画面で型が食い違わない（backend を変えたら作り直す）:
 *   cd backend && uv run python scripts/export_openapi.py   … OpenAPI（frontend/openapi.json）を書き出す
 *   cd frontend && npm run gen:api                         … そこから src/api/schema.ts を作る
 * 作り直し忘れは CI が見つける。
 */
import type { components } from './api/schema'

// components['schemas']['X'] は、OpenAPI の components.schemas.X（backend の class X）の型
type Schemas = components['schemas']

/** GET /api/route の応答 */
export type RouteData = Schemas['RouteResponse']

/** ルートの1区間（道路区間）の属性 */
export type RouteSegmentProps = Schemas['RouteSegmentProps']
/** ルート全体の集計値（FeatureCollection の metadata） */
export type RouteSummary = Schemas['RouteSummary']
/** 練習できる動作1種類と回数 */
export type SkillCount = Schemas['SkillCount']
export type RouteSegment = Schemas['RouteSegment']
export type RouteCollection = Schemas['RouteCollection']

/** 要注意ポイントの種別（配列の要素の型を [number] で取り出す） */
export type CautionKind = Schemas['CautionProps']['kinds'][number]
export type CautionProps = Schemas['CautionProps']
export type Caution = Schemas['Caution']
export type CautionCollection = Schemas['CautionCollection']

/** 練習シーンの種類 */
export type SceneKind = Schemas['WaypointProps']['scene']
/** 経由地（練習シーンで立ち寄る場所）の属性 */
export type WaypointProps = Schemas['WaypointProps']
export type Waypoint = Schemas['Waypoint']
export type WaypointCollection = Schemas['WaypointCollection']

/** 案内リストの手順1つ（出発・右左折・合流・要注意・立ち寄る場所・到着） */
export type Step = Schemas['Step']
export type StepKind = Step['kind']

/** GET /api/area の応答。対象エリア（福岡県）の境界線 */
export type AreaOutline = Schemas['AreaOutline']

/** エラーの応答（400・503・500）。detail は利用者向けの日本語の理由 */
export type ErrorResponse = Schemas['ErrorResponse']
