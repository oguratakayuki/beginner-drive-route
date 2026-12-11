/**
 * リスク値の見せ方（色・ラベル）。地図と凡例で同じ定義を使う。
 * しきい値は backend の HIGH_RISK_THRESHOLD（0.7）と preview.geojson の色分けに合わせている。
 */
import type { CautionKind } from './types'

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
}
