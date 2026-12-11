/**
 * サイドパネル。ルートの概要・凡例・要注意ポイント一覧を表示する。
 */
import { BASELINE_COLOR, CAUTION_COLOR, CAUTION_KIND_LABEL, RISK_LEVELS } from '../risk'
import type { CautionCollection, RouteSummary } from '../types'

type Props = {
  summary: RouteSummary
  baselineSummary: RouteSummary
  cautions: CautionCollection
  showBaseline: boolean
  onToggleBaseline: (show: boolean) => void
  selectedCaution: number | null
  onSelectCaution: (index: number) => void
}

export function SidePanel({
  summary,
  baselineSummary,
  cautions,
  showBaseline,
  onToggleBaseline,
  selectedCaution,
  onSelectCaution,
}: Props) {
  const detour = summary.length_m / baselineSummary.length_m - 1

  return (
    <aside className="side-panel">
      <h1>初心者ドライバー練習ルート</h1>
      <p className="subtitle">福岡市中央区・六本松 → 天神</p>

      <section>
        <h2>ルートの概要</h2>
        <table className="summary">
          <thead>
            <tr>
              <th />
              <th>このルート</th>
              <th>最短経路</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <th>距離</th>
              <td>
                {formatKm(summary.length_m)}
                <span className="detour">（{formatPercent(detour)}）</span>
              </td>
              <td>{formatKm(baselineSummary.length_m)}</td>
            </tr>
            <tr>
              <th>平均リスク</th>
              <td>{summary.mean_risk.toFixed(2)}</td>
              <td>{baselineSummary.mean_risk.toFixed(2)}</td>
            </tr>
            <tr>
              <th>幹線道路</th>
              <td>{summary.high_risk_length_m.toFixed(0)}m</td>
              <td>{baselineSummary.high_risk_length_m.toFixed(0)}m</td>
            </tr>
          </tbody>
        </table>
        <label className="toggle">
          <input
            type="checkbox"
            checked={showBaseline}
            onChange={(e) => onToggleBaseline(e.target.checked)}
          />
          最短経路を重ねて表示
        </label>
      </section>

      <section>
        <h2>凡例</h2>
        <ul className="legend">
          {RISK_LEVELS.map((level) => (
            <li key={level.label}>
              <span className="swatch line" style={{ background: level.color }} />
              リスク{level.label}
            </li>
          ))}
          <li>
            <span className="swatch line dashed" style={{ borderColor: BASELINE_COLOR }} />
            最短経路（比較用）
          </li>
          <li>
            <span className="swatch dot" style={{ background: CAUTION_COLOR }} />
            要注意ポイント
          </li>
        </ul>
      </section>

      <section>
        <h2>要注意ポイント（{cautions.features.length}）</h2>
        <ol className="caution-list">
          {cautions.features.map((caution, i) => (
            <li key={i}>
              <button
                type="button"
                className={i === selectedCaution ? 'selected' : undefined}
                onClick={() => onSelectCaution(i)}
              >
                <span className="kinds">
                  {caution.properties.kinds.map((kind) => CAUTION_KIND_LABEL[kind]).join('・')}
                </span>
                {caution.properties.messages.map((message) => (
                  <span key={message} className="message">
                    {message}
                  </span>
                ))}
              </button>
            </li>
          ))}
        </ol>
      </section>

      <footer>
        地図・道路データ © OpenStreetMap contributors（ODbL）
        <br />
        リスク評価は道路種別・車線数による目安です。実際の運転では周囲の状況を優先してください。
      </footer>
    </aside>
  )
}

function formatKm(meters: number): string {
  return `${(meters / 1000).toFixed(2)}km`
}

function formatPercent(ratio: number): string {
  const sign = ratio >= 0 ? '+' : ''
  return `${sign}${Math.round(ratio * 100)}%`
}
