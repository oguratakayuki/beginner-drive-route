/**
 * アプリ全体。画面全体で共有する状態（地点・α・選択・表示切替）を持ち、ルートを API から取得する。
 * 子コンポーネントには props で渡し、データの流れを「App → 子」の一方向にする。
 */
import { useCallback, useEffect, useMemo, useState } from 'react'
import { RouteMap } from './components/RouteMap'
import { SidePanel } from './components/SidePanel'
import { type RouteData, useArea, useRoute } from './data'
import { bearingProfile } from './camera'
import { buildTrack, holdFlags, stepViewpoints, type HoldMode } from './drive'
import { streetViewUrl } from './streetview'
import { prefetchTiles, tilesAlongTrack, tileTemplate } from './tiles'
import type { LatLng } from './geo'
import type { SceneKind } from './types'

/** 変える地点（編集モードで、地図のクリック・ドラッグで動かせる地点） */
export type PickTarget = 'origin' | 'destination'

/** 走行のデモの状態（再生中・一時停止・走り終えた）。デモをしていないときは null */
export type DriveStatus = 'playing' | 'paused' | 'ended'
/** 走行のデモの見え方：地図の上の車のマーク／車の目線（3D の街。試作） */
export type DriveView = 'map' | 'driver'

const DEFAULT_ORIGIN: LatLng = [33.5806, 130.3776] // 六本松駅付近
const DEFAULT_DESTINATION: LatLng = [33.5916, 130.3988] // 天神駅付近
const DEFAULT_ALPHA = 2
const DEFAULT_DRIVE_RATE = 1 // 走行のデモの速さ（倍）。実際の速さの目安で走る

export default function App() {
  const [origin, setOrigin] = useState<LatLng>(DEFAULT_ORIGIN)
  const [destination, setDestination] = useState<LatLng>(DEFAULT_DESTINATION)
  const [alpha, setAlpha] = useState(DEFAULT_ALPHA)
  // 編集モード：変えようとしている地点。null のときは「見るだけ」で、地図をクリックしても地点は動かない
  // （ポップアップを閉じる・地図を動かすつもりのクリックで、ルートが変わってしまわないように。#26）
  const [editing, setEditing] = useState<PickTarget | null>(null)
  const [showBaseline, setShowBaseline] = useState(true)
  const [scenes, setScenes] = useState<SceneKind[]>([]) // 練習したいこと
  // 選択中の案内の手順は「どのルートの何番目か」で持つ。
  // ルートを取り直すと番号の意味が変わるので、別のルートの選択は無効として扱う。
  const [selected, setSelected] = useState<{ data: RouteData; step: number } | null>(null)

  // 走行のデモ（#23）。選択と同じく「どのルートのデモか」で持ち、ルートが変わったら止まった扱いにする
  const [drive, setDrive] = useState<{ data: RouteData; status: DriveStatus } | null>(null)
  const [driveRate, setDriveRate] = useState(DEFAULT_DRIVE_RATE)
  const [driveView, setDriveView] = useState<DriveView>('map')
  const [holdMode, setHoldMode] = useState<HoldMode>('caution') // どの交差点で止まるか
  // 車の目線を出す上の区画（DOM の要素）。DriveLayer がここに portal で描く
  const [driverPane, setDriverPane] = useState<HTMLDivElement | null>(null)
  const [driveStep, setDriveStep] = useState<number | null>(null) // デモで次に案内する手順

  const area = useArea()
  const { data, loading, error } = useRoute({ origin, destination, alpha, scenes })
  const selectedStep = data && selected?.data === data ? selected.step : null
  // 選んだ手順が要注意ポイントなら、地図の紫の丸も大きくする
  const selectedCaution =
    data && selectedStep !== null ? (data.steps[selectedStep]?.caution_index ?? null) : null
  const selectStep = (step: number) => data && setSelected({ data, step })

  const driveStatus = data && drive?.data === data ? drive.status : null
  // 車の目線でデモ中は、地図の区画を上下に分ける（上：車の目線のプレビュー、下：地図と現在地）
  const split = driveStatus !== null && driveView === 'driver'
  // 走る道筋（座標・距離・時間の列）。ルートが変わったときだけ作り直す（useMemo は計算結果を覚えておく）
  const track = useMemo(() => (data ? buildTrack(data.route.features) : []), [data])
  // 車の目線のカメラの向きも、ルートが変わったときに1回だけ計算しておく（再生中は読むだけ。camera.ts）
  const cameraProfile = useMemo(() => bearingProfile(track), [track])
  // 案内の手順ごとの、ストリートビューを開くリンク（#33）。
  // 交差点の少し手前から、交差点の方を向いて開く（交差する道・横断歩道の全体が見えるように）
  const streetViews = useMemo(() => {
    if (!data) return []
    const views = stepViewpoints(track, data.steps)
    return data.steps.map((step, i) => {
      const view = views[i] ?? { lat: step.lat, lon: step.lon, heading: 0 }
      return streetViewUrl(view.lat, view.lon, view.heading)
    })
  }, [data, track])

  // 車の目線を選んでいるときは、ルート沿いの地図タイルを裏で先に読み込んでおく（tiles.ts）。
  // ルートが変わったら、前のルートの読み込みはやめる（AbortController）
  useEffect(() => {
    if (driveView !== 'driver' || track.length === 0) return
    const controller = new AbortController()
    // 道筋の点を 50m ごとに間引いてから、通るタイルと周りのタイルを求める
    const points = track.filter((p, i) => i === 0 || Math.floor(p.distance / 50) !== Math.floor(track[i - 1].distance / 50))
    tileTemplate()
      .then((url) => prefetchTiles(url, tilesAlongTrack(points, 14, 1), controller.signal))
      .catch(() => undefined) // 先読みに失敗しても、表示のときに取得するので困らない
    return () => controller.abort()
  }, [track, driveView])
  const changeDrive = (status: DriveStatus | null) =>
    setDrive(data && status ? { data, status } : null)
  // 止まる交差点の数（パネルの所要時間の目安に使う）
  const holdCount = useMemo(
    () => (data ? holdFlags(data.steps, holdMode).filter(Boolean).length : 0),
    [data, holdMode],
  )
  // DriveLayer の effect の依存に入るので、useCallback で毎回同じ関数にする（再生のループが作り直されないように）
  const endDrive = useCallback(
    () => setDrive((prev) => prev && { ...prev, status: 'ended' }),
    [],
  )
  /** 地図の紫の丸をクリック：その要注意ポイントに当たる手順を選ぶ（案内の行も強調される） */
  const selectCaution = (index: number) => {
    // findIndex は条件に合う最初の要素の番号（なければ -1。Ruby の find_index）
    const step = data?.steps.findIndex((s) => s.caution_index === index) ?? -1
    if (step >= 0) selectStep(step)
  }

  /** 編集モードで地点を置く（クリックでもドラッグでも）。置いたら編集モードを終える */
  const placePoint = (point: LatLng) => {
    if (editing === 'origin') setOrigin(point)
    if (editing === 'destination') setDestination(point)
    setEditing(null)
  }

  // 編集モードのあいだは、Esc キーでやめられるようにする
  useEffect(() => {
    if (!editing) return
    const cancel = (event: KeyboardEvent) => event.key === 'Escape' && setEditing(null)
    window.addEventListener('keydown', cancel)
    // 後片付け：編集モードが終わったら（editing が変わったら）、キーの監視をやめる
    return () => window.removeEventListener('keydown', cancel)
  }, [editing])

  return (
    <div className="layout">
      <main className={split ? 'map-area split' : 'map-area'}>
        {/* ref に関数を渡すと、要素ができたとき（なくなったとき）に呼ばれる。ここでは要素を状態に入れる */}
        {split && <div className="driver-pane" ref={setDriverPane} />}
        <div className="map-pane">
          <RouteMap
            area={area}
            data={data}
            origin={origin}
            destination={destination}
            editing={editing}
            onPlace={placePoint}
            showBaseline={showBaseline}
            selectedCaution={selectedCaution}
            onSelectCaution={selectCaution}
            focusStep={data && selectedStep !== null ? data.steps[selectedStep] : null}
            driveStatus={driveStatus}
            driveRate={driveRate}
            driveView={driveView}
            track={track}
            cameraProfile={cameraProfile}
            streetViews={streetViews}
            onDriveStep={setDriveStep}
            onDriveEnd={endDrive}
            driverPane={split ? driverPane : null}
            holdMode={holdMode}
            // プレビューの右上のボタン：再生中なら一時停止、それ以外なら再生
            onDrivePlayPause={() => changeDrive(driveStatus === 'playing' ? 'paused' : 'playing')}
          />
        </div>
      </main>
      <SidePanel
        data={data}
        loading={loading}
        error={error}
        editing={editing}
        // 同じボタンをもう一度押したら、編集モードをやめる。デモの途中なら止める（地図の上の案内が重ならないように）
        onEdit={(target) => {
          setEditing(editing === target ? null : target)
          changeDrive(null)
        }}
        alpha={alpha}
        onChangeAlpha={setAlpha}
        scenes={scenes}
        onChangeScenes={setScenes}
        showBaseline={showBaseline}
        onToggleBaseline={setShowBaseline}
        selectedStep={selectedStep}
        onSelectStep={selectStep}
        driveStatus={driveStatus}
        onChangeDrive={changeDrive}
        driveRate={driveRate}
        onChangeDriveRate={setDriveRate}
        driveView={driveView}
        onChangeDriveView={setDriveView}
        driveDuration={track.at(-1)?.time ?? 0}
        holdMode={holdMode}
        onChangeHoldMode={setHoldMode}
        holdCount={holdCount}
        driveStep={driveStatus ? driveStep : null}
        streetViews={streetViews}
      />
    </div>
  )
}
