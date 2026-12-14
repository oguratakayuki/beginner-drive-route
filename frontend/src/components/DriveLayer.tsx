/**
 * 走行のデモ（#23）。ルートに沿って車のマークを進め、地図の上に次の案内を出す。
 * RouteMap（MapContainer）の中に置く。再生・一時停止・速さは App が持ち、ここは描くことだけを担当する。
 *
 * 毎フレーム（1秒に約60回）位置が変わるので、車のマークと地図の移動は React の状態を通さずに
 * Leaflet を直接動かす（React の再描画は、案内の文が変わったときだけにする）。
 */
import L from 'leaflet'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Marker, useMap } from 'react-leaflet'
import { boundsOf } from '../geo'
import { STEP_ICON } from '../risk'
import type { CautionCollection, Step } from '../types'
import {
  type DrivePosition,
  durationOf,
  nextGuide,
  positionAt,
  stepDistances,
  type TrackPoint,
} from '../drive'

// 再生を始めたときの縮尺。交差点の形が分かり、少し先の道も見える大きさ
const DRIVE_ZOOM = 17
// 残りがこれより短くなったら「まもなく」と出す（m）
const SOON_M = 30

// 車のマーク。➤ は右（東）向きの矢印なので、進む向き − 90° だけ回す（rotateCar）
const CAR_ICON = L.divIcon({
  className: 'car-icon',
  html: '<span class="car-arrow">➤</span>',
  iconSize: [26, 26],
  iconAnchor: [13, 13],
})

type Props = {
  track: TrackPoint[] // 走る道筋（drive.buildTrack）
  steps: Step[]
  cautions: CautionCollection
  playing: boolean // false のときは止まったまま（一時停止・走り終えた）
  rate: number // 早送りの倍率（×20 なら、目安の速さで20秒かかる道を1秒で進む）
  onStep: (index: number) => void // 次の案内（steps の添字）が変わった
  onEnd: () => void // 到着した
}

export function DriveLayer({ track, steps, cautions, playing, rate, onStep, onEnd }: Props) {
  const map = useMap()
  const marker = useRef<L.Marker>(null)
  // 経過時間（秒。早送りする前の、目安の速さでの時間）。一時停止しても残るよう、状態ではなく ref に持つ
  const elapsed = useRef(0)
  const distances = useMemo(() => stepDistances(steps), [steps])
  // 次の案内。変わったときだけ再描画する
  const [guide, setGuide] = useState(() => nextGuide(distances, 0))

  useEffect(() => {
    if (!playing) return
    const total = durationOf(track)
    // 最初の再生・走り終えたあとの再生：出発地から、拡大して始める（一時停止からの再開ではそのまま）
    if (elapsed.current === 0 || elapsed.current >= total) {
      elapsed.current = 0
      map.setView([track[0].lat, track[0].lon], DRIVE_ZOOM, { animate: false })
    }

    let frame = 0
    let last: number | null = null // 前のフレームの時刻（ミリ秒）
    // requestAnimationFrame は、ブラウザが次に画面を描く直前に関数を呼ぶ（1秒に約60回）
    const tick = (now: number) => {
      if (last !== null) elapsed.current = Math.min(elapsed.current + ((now - last) / 1000) * rate, total)
      last = now
      const position = positionAt(track, elapsed.current)
      moveCar(marker.current, position)
      map.panTo([position.lat, position.lon], { animate: false }) // 車を地図の真ん中に保つ
      const next = nextGuide(distances, position.distance)
      // 残りの距離は 10m 単位で変わったときだけ更新する（同じ値なら prev を返し、再描画しない）
      setGuide((prev) =>
        prev.index === next.index && Math.round(prev.remaining / 10) === Math.round(next.remaining / 10)
          ? prev
          : next,
      )
      if (elapsed.current >= total) {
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
  }, [map, track, distances, playing, rate, onEnd])

  // パネルの案内リストで、次の手順の行を強調するため App に伝える
  useEffect(() => onStep(guide.index), [guide.index, onStep])

  const step = steps[guide.index]
  const caution = step.caution_index !== null ? cautions.features[step.caution_index] : null
  const arrived = step.kind === 'arrive' && guide.remaining === 0

  return (
    <>
      <Marker
        ref={marker}
        position={[track[0].lat, track[0].lon]}
        icon={CAR_ICON}
        interactive={false}
        zIndexOffset={1000}
      />
      <div className={`drive-banner${caution ? ' caution' : ''}`} role="status">
        <div className="drive-next">
          {!arrived && <span className="drive-distance">{distanceText(guide.remaining)}</span>}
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
    </>
  )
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
