/**
 * 走行のデモ（#23）。ルートに沿って車のマークを進め、次の案内を出す。
 * RouteMap（MapContainer）の中に置く。再生・一時停止・速さは App が持ち、ここは描くことだけを担当する。
 *
 * 毎フレーム（1秒に約60回）位置が変わるので、車のマークと地図の移動は React の状態を通さずに
 * Leaflet を直接動かす（React の再描画は、案内の文が変わったとき・止まる秒数が変わったときだけにする）。
 *
 * 車の目線（pane がある）のときは、地図の区画の上半分に DriverView を portal で描き、案内もそちらに出す。
 * 要注意の交差点などでは数秒止まり（HOLD_MS）、案内を「説明のカード」に広げる。
 */
import L from 'leaflet'
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Marker, useMap } from 'react-leaflet'
import type { DriveStatus } from '../App'
import { type BearingProfile, easeInOut } from '../camera'
import {
  type DrivePosition,
  durationOf,
  HOLD_MS,
  holdFlags,
  type HoldMode,
  nextGuide,
  nextHold,
  positionAt,
  stepDistances,
  timeAtDistance,
  type TrackPoint,
} from '../drive'
import { boundsOf } from '../geo'
import { accidentNote, CAUTION_KIND_LABEL, HOTSPOT_TIP, STEP_ICON, STEP_TIPS } from '../risk'
import type { CautionCollection, RouteCollection, Step } from '../types'
import type { DriverViewHandle } from './DriverView'
import { StreetViewLink } from './StreetViewLink'

// 車の目線の表示は、MapLibre（約1MB）を使うので、「車の目線」を選んだときに初めて読み込む。
// lazy は、import() で後から読み込む部品を作る（Ruby の autoload のように、使うときに読む）。
// 読み込みが終わるまでは、下の Suspense の fallback を表示する
const DriverView = lazy(() => import('./DriverView').then((module) => ({ default: module.DriverView })))

// 再生を始めたときの縮尺。交差点の形が分かり、少し先の道も見える大きさ
const DRIVE_ZOOM = 17
// 残りがこれより短くなったら「まもなく」と出す（m）
const SOON_M = 30
// 交差点で止まったとき、カメラを見下ろす位置まで動かす時間（ミリ秒）
const LIFT_MS = 1200

// 車のマーク。➤ は右（東）向きの矢印なので、進む向き − 90° だけ回す（rotateCar）
const CAR_ICON = L.divIcon({
  className: 'car-icon',
  html: '<span class="car-arrow">➤</span>',
  iconSize: [26, 26],
  iconAnchor: [13, 13],
})

type Props = {
  track: TrackPoint[] // 走る道筋（drive.buildTrack）
  profile: BearingProfile // 車の目線のカメラの向き（camera.bearingProfile。事前に計算したもの）
  steps: Step[]
  streetViews: string[] // 手順ごとの、ストリートビューを開くリンク（steps と同じ順）
  cautions: CautionCollection
  status: DriveStatus // 再生中・一時停止・走り終えた
  rate: number // 早送りの倍率（×20 なら、目安の速さで20秒かかる道を1秒で進む）
  holdMode: HoldMode // どの交差点で止まるか
  // 車の目線を出す区画（地図の上の区画）。null なら車の目線は出さず、案内の帯は地図の上に出す
  pane: HTMLElement | null
  route: RouteCollection // 車の目線の表示で、ルートの線を描くのに使う
  onStep: (index: number) => void // 次の案内（steps の添字）が変わった
  onEnd: () => void // 到着した
  onPlayPause: () => void // プレビューの右上のボタン（再生 ⇔ 一時停止）
}

/** 止まっている交差点（steps の添字）と、残りの時間 */
type Hold = { index: number; remaining: number }

export function DriveLayer({
  track,
  profile,
  steps,
  streetViews,
  cautions,
  status,
  rate,
  holdMode,
  pane,
  route,
  onStep,
  onEnd,
  onPlayPause,
}: Props) {
  const map = useMap()
  const marker = useRef<L.Marker>(null)
  const driver = useRef<DriverViewHandle>(null) // 車の目線の表示（pane があるときだけある）
  // 経過時間（秒。早送りする前の、目安の速さでの時間）。一時停止しても残るよう、状態ではなく ref に持つ
  const elapsed = useRef(0)
  const hold = useRef<Hold | null>(null) // 止まっている交差点（毎フレーム変わる残り時間は ref に持つ）
  // カメラの見下ろし具合の進み（0〜1。時間に比例して進め、ゆっくり始まりゆっくり終わる曲線にしてから使う）
  const lift = useRef(0)
  // 見下ろしている交差点（距離 m）。動き出してカメラが運転席の目線に戻りきるまで残す（向きが急に変わらないように）
  const focus = useRef<number | null>(null)
  const distances = useMemo(() => stepDistances(steps), [steps])
  const flags = useMemo(() => holdFlags(steps, holdMode), [steps, holdMode])
  // 次の案内。変わったときだけ再描画する
  const [guide, setGuide] = useState(() => nextGuide(distances, 0))
  // 止まっている交差点と、残りの秒数（カードの表示用。秒が変わったときだけ再描画する）
  const [holding, setHolding] = useState<{ index: number; seconds: number } | null>(null)
  const playing = status === 'playing'

  useEffect(() => {
    if (!playing) return
    const total = durationOf(track)
    // 最初の再生・走り終えたあとの再生：出発地から、拡大して始める（一時停止からの再開ではそのまま）
    if (elapsed.current === 0 || elapsed.current >= total) {
      elapsed.current = 0
      hold.current = null
      lift.current = 0
      focus.current = null
      setHolding(null)
      map.setView([track[0].lat, track[0].lon], DRIVE_ZOOM, { animate: false })
    }

    let frame = 0
    let last: number | null = null // 前のフレームの時刻（ミリ秒）
    // requestAnimationFrame は、ブラウザが次に画面を描く直前に関数を呼ぶ（1秒に約60回）
    const tick = (now: number) => {
      const dt = last === null ? 0 : now - last // 前のフレームからの実際の時間（ミリ秒）
      last = now

      if (hold.current) {
        // 交差点で止まっている：進まずに、残り時間だけ減らす（早送りの倍率は関係ない）
        hold.current.remaining -= dt
        if (hold.current.remaining <= 0) {
          hold.current = null
          setHolding(null)
        } else {
          const { index, remaining } = hold.current
          const seconds = Math.ceil(remaining / 1000)
          setHolding((prev) => (prev?.index === index && prev.seconds === seconds ? prev : { index, seconds }))
        }
      } else {
        const from = positionAt(track, elapsed.current).distance
        let next = Math.min(elapsed.current + (dt / 1000) * rate, total)
        // このフレームで止まる交差点を通り過ぎるなら、ちょうどその位置で止める
        const index = nextHold(distances, flags, from, positionAt(track, next).distance)
        if (index >= 0) {
          next = timeAtDistance(track, distances[index])
          hold.current = { index, remaining: HOLD_MS }
          focus.current = distances[index]
          setHolding({ index, seconds: HOLD_MS / 1000 })
        }
        elapsed.current = next
      }

      // 止まっているあいだは見下ろす位置へ、動き出したら運転席の目線へ、LIFT_MS かけて動かす
      const target = hold.current ? 1 : 0
      const step = dt / LIFT_MS
      lift.current = target > lift.current ? Math.min(lift.current + step, 1) : Math.max(lift.current - step, 0)
      if (lift.current === 0) focus.current = null // 運転席の目線に戻りきったら、矢印も消す

      const position = positionAt(track, elapsed.current)
      moveCar(marker.current, position)
      driver.current?.update(position, { lift: easeInOut(lift.current), focus: focus.current })
      map.panTo([position.lat, position.lon], { animate: false }) // 車を地図の真ん中に保つ
      const nextStep = nextGuide(distances, position.distance)
      // 残りの距離は 10m 単位で変わったときだけ更新する（同じ値なら prev を返し、再描画しない）
      setGuide((prev) =>
        prev.index === nextStep.index && Math.round(prev.remaining / 10) === Math.round(nextStep.remaining / 10)
          ? prev
          : nextStep,
      )
      if (elapsed.current >= total && !hold.current) {
        // 到着。上の更新は 10m 単位なので、最後の「残り 0」が反映されないことがある。ここで確実に到着にする
        setGuide({ index: distances.length - 1, remaining: 0 })
        // ルート全体が見える縮尺に戻す
        map.flyToBounds(
          boundsOf(track.map((p) => [p.lat, p.lon])),
          { paddingTopLeft: [40, 120], paddingBottomRight: [40, 40], duration: 1.5 },
        )
        onEnd()
        return
      }
      frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    // 後片付け：一時停止・速さの変更・画面を離れたとき、次のフレームの予約を取り消す
    return () => cancelAnimationFrame(frame)
  }, [map, track, distances, flags, playing, rate, onEnd])

  // 区画の大きさが変わったら（上下に分けた・戻した）、Leaflet に地図の大きさを測り直させる。
  // 測り直さないと、地図の画像が欠けたり、車が真ん中からずれたりする
  useEffect(() => {
    map.invalidateSize()
    return () => {
      map.invalidateSize()
    }
  }, [map, pane])

  // パネルの案内リストで強調する行：止まっているならその交差点、走っているなら次の手順
  const current = holding ? holding.index : guide.index
  useEffect(() => onStep(current), [current, onStep])

  /** 「すぐ進む」：止まっている残り時間をなくす（次のフレームで動き出す） */
  const skip = () => {
    if (hold.current) hold.current.remaining = 0
  }

  return (
    <>
      {/* createPortal(中身, 要素)：中身を、この部品の場所ではなく、指定した DOM の要素の中に描く */}
      {pane &&
        createPortal(
          <>
            <Suspense fallback={<div className="driver-view driver-view-loading">3D の街を読み込んでいます…</div>}>
              <DriverView
                ref={driver}
                route={route}
                track={track}
                profile={profile}
                cautions={cautions}
                getInitial={() => positionAt(track, elapsed.current)}
              />
            </Suspense>
            <button type="button" className="preview-pause" onClick={onPlayPause}>
              {playing ? '⏸ 一時停止' : status === 'ended' ? '▶ もう一度' : '▶ 再生'}
            </button>
          </>,
          pane,
        )}
      <Marker
        ref={marker}
        position={[track[0].lat, track[0].lon]}
        icon={CAR_ICON}
        interactive={false}
        zIndexOffset={1000}
      />
      {/* 案内は、車の目線があればその上に、なければ地図の上に出す */}
      {holding ? (
        <HoldCard
          step={steps[holding.index]}
          streetView={streetViews[holding.index]}
          cautions={cautions}
          seconds={holding.seconds}
          paused={!playing}
          onSkip={skip}
          target={pane}
        />
      ) : (
        <Banner step={steps[guide.index]} remaining={guide.remaining} cautions={cautions} target={pane} />
      )}
    </>
  )
}

/** 走っているあいだの案内の帯（「120m 先 ↱ 信号のない交差点で右折」） */
function Banner({
  step,
  remaining,
  cautions,
  target,
}: {
  step: Step
  remaining: number
  cautions: CautionCollection
  target: HTMLElement | null
}) {
  const caution = step.caution_index !== null ? cautions.features[step.caution_index] : null
  const arrived = step.kind === 'arrive' && remaining === 0
  const element = (
    <div className={`drive-banner${caution ? ' caution' : ''}`} role="status">
      <div className="drive-next">
        {!arrived && <span className="drive-distance">{distanceText(remaining)}</span>}
        <span className="step-icon" aria-hidden="true">
          {STEP_ICON[step.kind]}
        </span>
        {arrived ? '到着しました' : step.label}
        {step.road && !arrived && <span className="road"> → {step.road}</span>}
      </div>
      {!arrived &&
        caution?.properties.messages.map((message) => (
          <div key={message} className="drive-message">
            {message}
          </div>
        ))}
      <div className="drive-note">説明用のアニメーション（実際の運転映像ではありません）</div>
    </div>
  )
  return target ? createPortal(element, target) : element
}

/**
 * 交差点で止まっているあいだの説明のカード。手順・要注意の種別と説明・事故の件数・確認すること、
 * 動き出すまでの残り時間（棒）と「すぐ進む」ボタン。
 */
function HoldCard({
  step,
  streetView,
  cautions,
  seconds,
  paused,
  onSkip,
  target,
}: {
  step: Step
  streetView: string | undefined
  cautions: CautionCollection
  seconds: number
  paused: boolean
  onSkip: () => void
  target: HTMLElement | null
}) {
  const caution = step.caution_index !== null ? cautions.features[step.caution_index] : null
  const note = caution && accidentNote(caution.properties)
  const tips = [...(caution?.properties.kinds.includes('accident_hotspot') ? [HOTSPOT_TIP] : []), ...STEP_TIPS[step.kind]]
  const element = (
    <div className={`drive-banner hold-card${caution ? ' caution' : ''}`} role="status">
      <div className="drive-next">
        <span className="step-icon" aria-hidden="true">
          {STEP_ICON[step.kind]}
        </span>
        {step.label}
        {step.road && <span className="road"> → {step.road}</span>}
      </div>
      {caution && (
        <div className="hold-kinds">
          {caution.properties.kinds.map((kind) => CAUTION_KIND_LABEL[kind]).join('・')}
        </div>
      )}
      {caution?.properties.messages.map((message) => (
        <div key={message} className="drive-message">
          {message}
        </div>
      ))}
      {note && <div className="drive-message">{note}</div>}
      {tips.length > 0 && (
        <div className="hold-tips">
          <div className="hold-tips-title">確認すること</div>
          <ul>
            {tips.map((tip) => (
              <li key={tip}>{tip}</li>
            ))}
          </ul>
        </div>
      )}
      {/* 説明用のアニメーションでは分からない実際の景色を、写真で確かめられるようにする */}
      <StreetViewLink url={streetView} />
      <div className="hold-footer">
        {/* 棒は CSS のアニメーションで縮める（交差点が変わるたびに key で作り直して最初から） */}
        <div className="hold-progress">
          <div
            key={step.lat + step.lon}
            className="hold-progress-bar"
            style={{ animationDuration: `${HOLD_MS}ms`, animationPlayState: paused ? 'paused' : 'running' }}
          />
        </div>
        <span className="hold-seconds">{paused ? '一時停止中' : `あと${seconds}秒で発進`}</span>
        <button type="button" onClick={onSkip}>
          すぐ進む ▶
        </button>
      </div>
      <div className="drive-note">説明用のアニメーション（実際の運転映像ではありません）</div>
    </div>
  )
  return target ? createPortal(element, target) : element
}

/** 車のマークを動かし、進む向きに回す（React を通さず Leaflet の DOM を直接動かす） */
function moveCar(marker: L.Marker | null, position: DrivePosition) {
  if (!marker) return
  marker.setLatLng([position.lat, position.lon])
  const arrow = marker.getElement()?.querySelector<HTMLElement>('.car-arrow')
  if (arrow) arrow.style.transform = `rotate(${position.bearing - 90}deg)`
}

/** 「120m 先」「1.2km 先」「まもなく」 */
function distanceText(meters: number): string {
  if (meters < SOON_M) return 'まもなく'
  if (meters >= 1000) return `${(meters / 1000).toFixed(1)}km 先`
  return `${Math.round(meters / 10) * 10}m 先`
}
