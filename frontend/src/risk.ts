/**
 * リスク値の見せ方（色・ラベル）。地図と凡例で同じ定義を使う。
 * しきい値は backend の HIGH_RISK_THRESHOLD（0.7）と preview.geojson の色分けに合わせている。
 */
import type { CautionKind, CautionProps, SceneKind, StepKind, WaypointProps } from './types'

export type RiskLevel = {
  min: number // この値以上ならこのレベル
  color: string
  label: string
}

// 高い順に並べ、最初に条件を満たしたものを使う
export const RISK_LEVELS: RiskLevel[] = [
  { min: 0.7, color: '#d73027', label: '高（幹線道路など）' },
  { min: 0.4, color: '#fdae61', label: '中' },
  { min: 0, color: '#1a9850', label: '低（生活道路・市道）' },
]

export function riskLevel(risk: number): RiskLevel {
  return RISK_LEVELS.find((level) => risk >= level.min) ?? RISK_LEVELS[RISK_LEVELS.length - 1]
}

export const BASELINE_COLOR = '#555555'
export const CAUTION_COLOR = '#7b3294'

export const CAUTION_KIND_LABEL: Record<CautionKind, string> = {
  sharp_turn: '鋭角カーブ',
  right_turn_major: '右折',
  merge_to_major: '合流',
  complex_junction: '複雑な交差点',
  accident_hotspot: '事故多発',
}

/**
 * 要注意ポイントに添える「この交差点の事故 ◯件」。
 * 「事故の多い交差点」の説明文にはすでに件数が入っているので、そのときは null（重ねて出さない）。
 */
export function accidentNote(props: CautionProps): string | null {
  if (props.accident_count === 0 || props.kinds.includes('accident_hotspot')) return null
  return `この交差点の事故 ${props.accident_count}件`
}

export const WAYPOINT_COLOR = '#1a7f64'

/** 練習シーンの名前（チェックボックスと経由地の表示で共通） */
export const SCENE_LABEL: Record<SceneKind, string> = {
  convenience: 'コンビニに駐車',
  turnaround: '駐車場で方向転換',
}

/** 経由地の呼び名。名前のない駐車場は広さで表す（例: "駐車場（約1,092m²）"） */
export function waypointTitle(props: WaypointProps): string {
  if (props.name) return props.name
  return props.area_m2 ? `駐車場（約${props.area_m2.toLocaleString()}m²）` : '駐車場'
}

// 案内の手順の種類ごとの印（矢印など）。案内リストと、走行のデモの案内で共通。文字なので画像を用意しなくてよい
export const STEP_ICON: Record<StepKind, string> = {
  start: '●',
  right_turn_signal: '↱',
  right_turn: '↱',
  left_turn: '↰',
  merge: '⤴',
  curve: '↪',
  straight: '↑',
  stop: 'P',
  arrive: '◎',
}

/**
 * 走行のデモで交差点に止まったとき、カードに出す「確認すること」（手順の種類ごと）。
 * 運転の注意を書く文なので、変えるときは利用者（作者）に確認する。出発・到着では出さない
 */
export const STEP_TIPS: Record<StepKind, string[]> = {
  start: [],
  right_turn_signal: ['対向車の直進・左折が途切れるのを待つ', '右折先の横断歩道の歩行者・自転車'],
  right_turn: ['左右から来る車（一時停止の標識があれば止まる）', '対向車と、右折先の横断歩道'],
  left_turn: ['左後ろから来る自転車・バイクの巻き込み', '左折先の横断歩道の歩行者'],
  merge: ['合流する道路の車の流れと速さ', '右後ろから来る車（ミラーと目視）'],
  curve: ['手前で速度を落とす', '対向車のはみ出し'],
  straight: ['信号・一時停止の標識', '左右から出てくる車・歩行者'],
  stop: ['駐車場の出入口の歩行者', '合図を出してから入る'],
  arrive: [],
}

/** 事故の多い交差点に止まったとき、上に足す一言 */
export const HOTSPOT_TIP = '事故が多い交差点。いつも以上にゆっくり、周りをよく見る'
