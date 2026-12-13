/**
 * アプリ全体。画面全体で共有する状態（地点・α・選択・表示切替）を持ち、ルートを API から取得する。
 * 子コンポーネントには props で渡し、データの流れを「App → 子」の一方向にする。
 */
import { useState } from 'react'
import { RouteMap } from './components/RouteMap'
import { SidePanel } from './components/SidePanel'
import { type RouteData, useArea, useRoute } from './data'
import type { LatLng } from './geo'
import type { SceneKind } from './types'

/** 地図のクリックでどちらの地点を置くか */
export type PickTarget = 'origin' | 'destination'

const DEFAULT_ORIGIN: LatLng = [33.5806, 130.3776] // 六本松駅付近
const DEFAULT_DESTINATION: LatLng = [33.5916, 130.3988] // 天神駅付近
const DEFAULT_ALPHA = 2

export default function App() {
  const [origin, setOrigin] = useState<LatLng>(DEFAULT_ORIGIN)
  const [destination, setDestination] = useState<LatLng>(DEFAULT_DESTINATION)
  const [alpha, setAlpha] = useState(DEFAULT_ALPHA)
  const [pickTarget, setPickTarget] = useState<PickTarget>('origin')
  const [showBaseline, setShowBaseline] = useState(true)
  const [scenes, setScenes] = useState<SceneKind[]>([]) // 練習したいこと
  // 選択中の要注意ポイントは「どのルートの何番目か」で持つ。
  // ルートを取り直すと番号の意味が変わるので、別のルートの選択は無効として扱う。
  const [selected, setSelected] = useState<{ data: RouteData; index: number } | null>(null)

  const area = useArea()
  const { data, loading, error } = useRoute({ origin, destination, alpha, scenes })
  const selectedCaution = data && selected?.data === data ? selected.index : null
  const selectCaution = (index: number) => data && setSelected({ data, index })

  /** 地図のクリック：選択中の地点を置き、出発地を置いたら次は到着地を選ぶ状態にする */
  const placePoint = (point: LatLng) => {
    if (pickTarget === 'origin') {
      setOrigin(point)
      setPickTarget('destination')
    } else {
      setDestination(point)
    }
  }

  return (
    <div className="layout">
      <main className="map-area">
        <RouteMap
          area={area}
          data={data}
          origin={origin}
          destination={destination}
          onMoveOrigin={setOrigin}
          onMoveDestination={setDestination}
          onClickMap={placePoint}
          showBaseline={showBaseline}
          selectedCaution={selectedCaution}
          onSelectCaution={selectCaution}
        />
      </main>
      <SidePanel
        data={data}
        loading={loading}
        error={error}
        pickTarget={pickTarget}
        onPickTarget={setPickTarget}
        alpha={alpha}
        onChangeAlpha={setAlpha}
        scenes={scenes}
        onChangeScenes={setScenes}
        showBaseline={showBaseline}
        onToggleBaseline={setShowBaseline}
        selectedCaution={selectedCaution}
        onSelectCaution={selectCaution}
      />
    </div>
  )
}
