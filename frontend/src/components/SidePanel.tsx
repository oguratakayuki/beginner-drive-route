/**
 * サイドパネル。地点・α・練習シーンの選択、ルートの概要・立ち寄る場所・凡例・案内リストを表示する。
 */
import type { DriveStatus, DriveView, PickTarget } from '../App'
import { type ReactNode, useEffect, useRef, useState } from 'react'
import type { RouteData } from '../data'
import { DRIVE_RATES, HOLD_MS, type HoldMode } from '../drive'
import {
  accidentNote,
  BASELINE_COLOR,
  CAUTION_COLOR,
  CAUTION_KIND_LABEL,
  RISK_LEVELS,
  SCENE_LABEL,
  STEP_ICON,
  WAYPOINT_COLOR,
  waypointTitle,
} from '../risk'
import type {
  Caution,
  CautionCollection,
  RouteSummary,
  SceneKind,
  Step,
  WaypointCollection,
} from '../types'
import { StreetViewLink } from './StreetViewLink'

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
  selectedStep: number | null // 案内リストで選んでいる手順（data.steps の添字）
  onSelectStep: (index: number) => void
  driveStatus: DriveStatus | null // 走行のデモ（null はデモをしていない）
  onChangeDrive: (status: DriveStatus | null) => void
  driveRate: number
  onChangeDriveRate: (rate: number) => void
  driveView: DriveView
  onChangeDriveView: (view: DriveView) => void
  driveDuration: number // 走り終えるまでの時間（秒。早送りする前）
  holdMode: HoldMode // どの交差点で止まるか
  onChangeHoldMode: (mode: HoldMode) => void
  holdCount: number // 止まる交差点の数
  driveStep: number | null // デモで次に案内する手順（案内リストの行を強調する）
  streetViews: string[] // 手順ごとの、ストリートビューを開くリンク（data.steps と同じ順）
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
  selectedStep,
  onSelectStep,
  driveStatus,
  onChangeDrive,
  driveRate,
  onChangeDriveRate,
  driveView,
  onChangeDriveView,
  driveDuration,
  holdMode,
  onChangeHoldMode,
  holdCount,
  driveStep,
  streetViews,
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
          steps={data.steps}
          streetViews={streetViews}
          showBaseline={showBaseline}
          onToggleBaseline={onToggleBaseline}
          selectedStep={selectedStep}
          onSelectStep={onSelectStep}
          drive={
            <DriveControls
              status={driveStatus}
              onChange={onChangeDrive}
              rate={driveRate}
              onChangeRate={onChangeDriveRate}
              view={driveView}
              onChangeView={onChangeDriveView}
              duration={driveDuration}
              holdMode={holdMode}
              onChangeHoldMode={onChangeHoldMode}
              holdCount={holdCount}
            />
          }
          driveStep={driveStep}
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

/** ルートを取得できたときに表示する部分（概要・凡例・案内リスト） */
function RouteDetails({
  summary,
  baselineSummary,
  cautions,
  waypoints,
  steps,
  streetViews,
  showBaseline,
  onToggleBaseline,
  selectedStep,
  onSelectStep,
  drive,
  driveStep,
}: {
  summary: RouteSummary
  baselineSummary: RouteSummary
  cautions: CautionCollection
  waypoints: WaypointCollection
  steps: Step[]
  streetViews: string[]
  showBaseline: boolean
  onToggleBaseline: (show: boolean) => void
  selectedStep: number | null
  onSelectStep: (index: number) => void
  drive: ReactNode // 走行のデモの操作（案内リストのすぐ上に置く）
  driveStep: number | null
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

      {drive}

      <Steps
        steps={steps}
        streetViews={streetViews}
        cautions={cautions}
        selectedStep={selectedStep}
        onSelectStep={onSelectStep}
        currentStep={driveStep}
      />
    </>
  )
}

/**
 * ルートの案内リスト（#27）。出発から到着までの手順を順に並べ、手順の間に距離を出す。
 * 要注意ポイントの手順は紫で強調し、種別と説明を下に出す（以前の「要注意ポイント」の一覧を統合）。
 * どの行もクリックすると、地図がその地点へ移動する。
 */
function Steps({
  steps,
  streetViews,
  cautions,
  selectedStep,
  onSelectStep,
  currentStep,
}: {
  steps: Step[]
  streetViews: string[]
  cautions: CautionCollection
  selectedStep: number | null
  onSelectStep: (index: number) => void
  currentStep: number | null // 走行のデモで次に案内する手順
}) {
  // 「要注意だけ表示」のチェック。このリストの中だけで使う状態なので、App ではなくここに持つ
  const [cautionOnly, setCautionOnly] = useState(false)
  // 地図の紫の丸をクリックして手順が選ばれたとき、その行がパネルの外にあっても見えるようにする
  const list = useRef<HTMLOListElement>(null)
  // 走行のデモで次の手順が変わったときも、その行が見えるようにする（デモ中はそちらを優先）
  useEffect(() => {
    const row = list.current?.querySelector('button.current') ?? list.current?.querySelector('button.selected')
    // block: 'nearest'：すでに見えていれば動かさない（行をクリックしたときに画面が跳ねない）
    row?.scrollIntoView({ block: 'nearest' })
  }, [selectedStep, currentStep])
  // 添字（i）は data.steps の番号のまま使うので、絞り込む前に組にしておく
  const rows = steps
    .map((step, i) => ({ step, i }))
    .filter(({ step }) => !cautionOnly || step.caution_index !== null)

  return (
    <section>
      <h2>
        ルートの案内（{steps.length}）<span className="count-note">要注意 {cautions.features.length}</span>
      </h2>
      <label className="toggle">
        <input
          type="checkbox"
          checked={cautionOnly}
          onChange={(e) => setCautionOnly(e.target.checked)}
        />
        要注意だけ表示
      </label>
      <ol className="step-list" ref={list}>
        {rows.map(({ step, i }) => {
          const caution = step.caution_index !== null ? cautions.features[step.caution_index] : null
          return (
            <li key={i}>
              {/* 前の手順からの距離（直進の部分）。絞り込み中は前後がつながらないので出さない */}
              {!cautionOnly && step.distance_m > 0 && (
                <span className="step-distance">{formatMeters(step.distance_m)}</span>
              )}
              <button
                type="button"
                className={[caution && 'caution', i === selectedStep && 'selected', i === currentStep && 'current']
                  .filter(Boolean)
                  .join(' ')}
                onClick={() => onSelectStep(i)}
              >
                <span className="step-title">
                  <span className="step-icon" aria-hidden="true">
                    {STEP_ICON[step.kind]}
                  </span>
                  {step.label}
                  {step.road && <span className="road"> → {step.road}</span>}
                  {caution && (
                    <span className="kinds">
                      {caution.properties.kinds.map((kind) => CAUTION_KIND_LABEL[kind]).join('・')}
                    </span>
                  )}
                </span>
                {caution?.properties.messages.map((message) => (
                  <span key={message} className="message">
                    {message}
                  </span>
                ))}
                {caution && <AccidentNote caution={caution} />}
              </button>
              {/* 選んだ手順だけ、ストリートビューへのリンクを出す（ボタンの中にリンクは入れられないので、外に置く） */}
              {i === selectedStep && <StreetViewLink url={streetViews[i]} />}
            </li>
          )
        })}
      </ol>
    </section>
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

// 交差点で止まる場所の選択肢
const HOLD_MODES: [HoldMode, string][] = [
  ['caution', '要注意と立ち寄る場所'],
  ['turns', '右左折・合流のすべて'],
  ['none', '止まらない'],
]

// 走行のデモの見え方の選択肢
const DRIVE_VIEWS: [DriveView, string][] = [
  ['map', '地図'],
  ['driver', '車の目線（試作）'],
]

/**
 * 走行のデモの操作（#23）。再生・一時停止・停止・早送りの倍率。
 * 実際の運転の映像ではないことを、ここと地図の上の両方に書いておく。
 */
function DriveControls({
  status,
  onChange,
  rate,
  onChangeRate,
  view,
  onChangeView,
  duration,
  holdMode,
  onChangeHoldMode,
  holdCount,
}: {
  status: DriveStatus | null
  onChange: (status: DriveStatus | null) => void
  rate: number
  onChangeRate: (rate: number) => void
  view: DriveView
  onChangeView: (view: DriveView) => void
  duration: number
  holdMode: HoldMode
  onChangeHoldMode: (mode: HoldMode) => void
  holdCount: number
}) {
  // 所要時間の目安：走る時間を早送りした分と、交差点で止まる時間
  const seconds = Math.round(duration / rate + (holdCount * HOLD_MS) / 1000)
  const playLabel = status === 'paused' ? '続きから再生' : status === 'ended' ? 'もう一度再生' : '再生'
  return (
    <section>
      <h2>走行のデモ</h2>
      <div className="drive-controls">
        {status === 'playing' ? (
          <button type="button" onClick={() => onChange('paused')}>
            ⏸ 一時停止
          </button>
        ) : (
          <button type="button" onClick={() => onChange('playing')}>
            ▶ {playLabel}
          </button>
        )}
        <button type="button" disabled={status === null} onClick={() => onChange(null)}>
          ■ 停止
        </button>
        <label>
          速さ
          <select value={rate} onChange={(e) => onChangeRate(Number(e.target.value))}>
            {DRIVE_RATES.map((r) => (
              <option key={r} value={r}>
                ×{r}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="drive-view-switch" role="group" aria-label="見え方">
        {DRIVE_VIEWS.map(([value, label]) => (
          <label key={value}>
            <input
              type="radio"
              name="drive-view"
              checked={view === value}
              onChange={() => onChangeView(value)}
            />
            {label}
          </label>
        ))}
      </div>
      <label className="hold-mode">
        交差点で止まる
        <select value={holdMode} onChange={(e) => onChangeHoldMode(e.target.value as HoldMode)}>
          {HOLD_MODES.map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <p className="note">
        ルートの説明用のアニメーションです（実際の運転の映像ではありません）。道路の種別ごとの目安の速さ（住宅街の道
        30km/h、幹線 50km/h など）で走った時間を、×{rate} で早送りします。
        {holdCount > 0 && `交差点では${HOLD_MS / 1000}秒ずつ止まり、説明を出します（${holdCount}か所）。`}
        所要時間は約{seconds >= 60 ? `${Math.floor(seconds / 60)}分${seconds % 60}秒` : `${seconds}秒`}です。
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

function formatMeters(meters: number): string {
  return meters >= 1000 ? formatKm(meters) : `${meters}m`
}

function formatKm(meters: number): string {
  return `${(meters / 1000).toFixed(2)}km`
}

function formatPercent(ratio: number): string {
  const sign = ratio >= 0 ? '+' : ''
  return `${sign}${Math.round(ratio * 100)}%`
}
