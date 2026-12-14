/**
 * サイドパネル。地点・α・練習シーンの選択、ルートの概要・立ち寄る場所・凡例・要注意ポイント一覧を表示する。
 */
import type { PickTarget } from '../App'
import type { RouteData } from '../data'
import {
  accidentNote,
  BASELINE_COLOR,
  CAUTION_COLOR,
  CAUTION_KIND_LABEL,
  RISK_LEVELS,
  SCENE_LABEL,
  WAYPOINT_COLOR,
  waypointTitle,
} from '../risk'
import type {
  Caution,
  CautionCollection,
  RouteSummary,
  SceneKind,
  WaypointCollection,
} from '../types'

type Props = {
  data: RouteData | null
  loading: boolean
  error: string | null
  editing: PickTarget | null // 編集モードで変えようとしている地点（null は見るだけ）
  onEdit: (target: PickTarget) => void
  alpha: number
  onChangeAlpha: (alpha: number) => void
  scenes: SceneKind[]
  onChangeScenes: (scenes: SceneKind[]) => void
  showBaseline: boolean
  onToggleBaseline: (show: boolean) => void
  selectedCaution: number | null
  onSelectCaution: (index: number) => void
}

const PICK_LABEL: Record<PickTarget, string> = { origin: '出発地', destination: '到着地' }
const SCENE_KINDS: SceneKind[] = ['convenience', 'turnaround']

export function SidePanel({
  data,
  loading,
  error,
  editing,
  onEdit,
  alpha,
  onChangeAlpha,
  scenes,
  onChangeScenes,
  showBaseline,
  onToggleBaseline,
  selectedCaution,
  onSelectCaution,
}: Props) {
  /** チェックボックスの切り替え。並び順は SCENE_KINDS の順にそろえる（URL が毎回同じになるように） */
  const toggleScene = (kind: SceneKind, checked: boolean) =>
    onChangeScenes(SCENE_KINDS.filter((k) => (k === kind ? checked : scenes.includes(k))))

  return (
    <aside className="side-panel">
      <h1>初心者ドライバー練習ルート</h1>
      <p className="subtitle">福岡県全域</p>

      <section>
        <h2>地点を変える</h2>
        <div className="pick-buttons" role="group" aria-label="変える地点">
          {(['origin', 'destination'] as const).map((target) => (
            <button
              key={target}
              type="button"
              className={target === editing ? 'selected' : undefined}
              aria-pressed={target === editing}
              onClick={() => onEdit(target)}
            >
              {target === editing ? 'やめる' : `${PICK_LABEL[target]}を変える`}
            </button>
          ))}
        </div>
        <p className="hint">
          {editing ? (
            <>
              地図をクリックすると<strong>{PICK_LABEL[editing]}</strong>
              を置きます。マーカーのドラッグでも動かせます（Esc でやめる）。
            </>
          ) : (
            'ボタンを押してから、地図をクリックして地点を置きます（福岡県内。点線は県境）。'
          )}
        </p>

        <label className="alpha">
          <span>
            リスク回避度 α = <strong>{alpha.toFixed(1)}</strong>
          </span>
          <input
            type="range"
            min={0}
            max={5}
            step={0.5}
            value={alpha}
            onChange={(e) => onChangeAlpha(Number(e.target.value))}
          />
          <span className="alpha-scale">
            <span>距離を優先</span>
            <span>安全を優先</span>
          </span>
        </label>
      </section>

      <section>
        <h2>練習したいこと</h2>
        {SCENE_KINDS.map((kind) => (
          <label key={kind} className="toggle">
            <input
              type="checkbox"
              checked={scenes.includes(kind)}
              onChange={(e) => toggleScene(kind, e.target.checked)}
            />
            {SCENE_LABEL[kind]}
          </label>
        ))}
        <p className="hint">
          寄り道が小さくなる場所を選んで、ルートに組み込みます（OpenStreetMap
          に登録されている駐車場のみ）。
        </p>
      </section>

      {/* aria-live：内容が変わったときにスクリーンリーダーが読み上げる */}
      <p className="status" aria-live="polite">
        {loading ? 'ルートを計算中…' : ''}
      </p>
      {error && <p className="error">{error}</p>}
      {data && (
        <RouteDetails
          summary={data.route.metadata}
          baselineSummary={data.baseline.metadata}
          cautions={data.cautions}
          waypoints={data.waypoints}
          showBaseline={showBaseline}
          onToggleBaseline={onToggleBaseline}
          selectedCaution={selectedCaution}
          onSelectCaution={onSelectCaution}
        />
      )}

      <footer>
        地図・道路データ © OpenStreetMap contributors（ODbL）
        <br />
        出典：警察庁「
        <a
          href="https://www.npa.go.jp/publications/statistics/koutsuu/opendata/index_opendata.html"
          target="_blank"
          rel="noreferrer"
        >
          交通事故統計情報のオープンデータ
        </a>
        」を加工して作成
        <br />
        リスク評価は道路種別・車線数・過去の事故件数による目安です。実際の運転では周囲の状況を優先してください。
      </footer>
    </aside>
  )
}

/** ルートを取得できたときに表示する部分（概要・凡例・要注意ポイント） */
function RouteDetails({
  summary,
  baselineSummary,
  cautions,
  waypoints,
  showBaseline,
  onToggleBaseline,
  selectedCaution,
  onSelectCaution,
}: {
  summary: RouteSummary
  baselineSummary: RouteSummary
  cautions: CautionCollection
  waypoints: WaypointCollection
  showBaseline: boolean
  onToggleBaseline: (show: boolean) => void
  selectedCaution: number | null
  onSelectCaution: (index: number) => void
}) {
  const detour = summary.length_m / baselineSummary.length_m - 1

  return (
    <>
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
            {/* 事故データを読み込めていない（period が null）ときは行ごと出さない */}
            {summary.accident_period && (
              <tr>
                <th>事故の記録</th>
                <td>{summary.accident_count}件</td>
                <td>{baselineSummary.accident_count}件</td>
              </tr>
            )}
          </tbody>
        </table>
        {summary.accident_period ? (
          <p className="note">
            事故の記録：通る交差点・道路区間で {summary.accident_period} に起きた人身事故の件数
          </p>
        ) : (
          // 事故データを読み込めずに backend が起動したとき。安全のための案内なので、
          // 「事故を考慮していない」ことを黙らずに知らせる
          <p className="note warning">
            ※ 事故データを読み込めていないため、事故の多い場所は考慮していません
          </p>
        )}
        <label className="toggle">
          <input
            type="checkbox"
            checked={showBaseline}
            onChange={(e) => onToggleBaseline(e.target.checked)}
          />
          最短経路を重ねて表示
        </label>
      </section>

      <Waypoints waypoints={waypoints} />

      <Skills route={summary} baseline={baselineSummary} />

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
          {waypoints.features.length > 0 && (
            <li>
              <span className="swatch square" style={{ background: WAYPOINT_COLOR }} />
              立ち寄る場所（練習）
            </li>
          )}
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
                <AccidentNote caution={caution} />
              </button>
            </li>
          ))}
        </ol>
      </section>
    </>
  )
}

/**
 * 「このルートで練習できること」。動作ごとの回数を、最短経路と並べて表にする。
 * 片方にしか出てこない動作もあるので、両方の動作を合わせた一覧を作ってから回数を引く。
 */
function Skills({ route, baseline }: { route: RouteSummary; baseline: RouteSummary }) {
  // Map は「キー → 値」の入れ物（Ruby の Hash）。動作の種類ごとに [名前, このルート, 最短経路]
  const rows = new Map<string, { label: string; route: number; baseline: number }>()
  for (const skill of route.skills) {
    rows.set(skill.kind, { label: skill.label, route: skill.count, baseline: 0 })
  }
  for (const skill of baseline.skills) {
    const row = rows.get(skill.kind) ?? { label: skill.label, route: 0, baseline: 0 }
    rows.set(skill.kind, { ...row, baseline: skill.count })
  }
  if (rows.size === 0) return null
  return (
    <section>
      <h2>このルートで練習できること</h2>
      <table className="summary skills">
        <thead>
          <tr>
            <th />
            <th>このルート</th>
            <th>最短経路</th>
          </tr>
        </thead>
        <tbody>
          {[...rows].map(([kind, row]) => (
            <tr key={kind}>
              <th>{row.label}</th>
              <td>{row.route}回</td>
              <td>{row.baseline}回</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="note">
        回数はルートの形から数えた目安です（車線変更ができる区間：片側2車線以上が300m以上続く区間）。
      </p>
    </section>
  )
}

/** 練習シーンで立ち寄る場所の一覧と、寄れなかったシーンのお知らせ（どちらもなければ何も描かない） */
function Waypoints({ waypoints }: { waypoints: WaypointCollection }) {
  const { unavailable } = waypoints.metadata
  if (waypoints.features.length === 0 && unavailable.length === 0) return null
  return (
    <section>
      <h2>立ち寄る場所（{waypoints.features.length}）</h2>
      <ol className="waypoint-list">
        {waypoints.features.map((waypoint) => (
          <li key={waypoint.properties.order}>
            <span className="kinds">{SCENE_LABEL[waypoint.properties.scene]}</span>
            <span className="message">{waypointTitle(waypoint.properties)}</span>
          </li>
        ))}
      </ol>
      {unavailable.map((kind) => (
        <p key={kind} className="note">
          {SCENE_LABEL[kind]}：寄り道の小さい候補が見つかりませんでした
        </p>
      ))}
    </section>
  )
}

/** 「この交差点の事故 ◯件」の1行（出すものがなければ何も描かない） */
function AccidentNote({ caution }: { caution: Caution }) {
  const note = accidentNote(caution.properties)
  return note && <span className="message">{note}</span>
}

function formatKm(meters: number): string {
  return `${(meters / 1000).toFixed(2)}km`
}

function formatPercent(ratio: number): string {
  const sign = ratio >= 0 ? '+' : ''
  return `${sign}${Math.round(ratio * 100)}%`
}
