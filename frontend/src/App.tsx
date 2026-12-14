/**
 * アプリ全体。画面全体で共有する状態（地点・α・選択・表示切替）を持ち、ルートを API から取得する。
 * 子コンポーネントには props で渡し、データの流れを「App → 子」の一方向にする。
 */
import { useEffect, useState } from 'react'
import { RouteMap } from './components/RouteMap'
import { SidePanel } from './components/SidePanel'
import { type RouteData, useArea, useRoute } from './data'
import type { LatLng } from './geo'
import type { SceneKind } from './types'

/** 変える地点（編集モードで、地図のクリック・ドラッグで動かせる地点） */
export type PickTarget = 'origin' | 'destination'

const DEFAULT_ORIGIN: LatLng = [33.5806, 130.3776] // 六本松駅付近
const DEFAULT_DESTINATION: LatLng = [33.5916, 130.3988] // 天神駅付近
const DEFAULT_ALPHA = 2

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

  const area = useArea()
  const { data, loading, error } = useRoute({ origin, destination, alpha, scenes })
  const selectedStep = data && selected?.data === data ? selected.step : null
  // 選んだ手順が要注意ポイントなら、地図の紫の丸も大きくする
  const selectedCaution =
    data && selectedStep !== null ? (data.steps[selectedStep]?.caution_index ?? null) : null
  const selectStep = (step: number) => data && setSelected({ data, step })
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
      <main className="map-area">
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
        />
      </main>
      <SidePanel
        data={data}
        loading={loading}
        error={error}
        editing={editing}
        // 同じボタンをもう一度押したら、編集モードをやめる
        onEdit={(target) => setEditing(editing === target ? null : target)}
        alpha={alpha}
        onChangeAlpha={setAlpha}
        scenes={scenes}
        onChangeScenes={setScenes}
        showBaseline={showBaseline}
        onToggleBaseline={setShowBaseline}
        selectedStep={selectedStep}
        onSelectStep={selectStep}
      />
    </div>
  )
}
