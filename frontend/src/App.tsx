/**
 * アプリ全体。データの読み込みと、画面全体で共有する状態（選択・表示切替）を持つ。
 * 子コンポーネントには props で渡し、データの流れを「App → 子」の一方向にする。
 */
import { useState } from 'react'
import { RouteMap } from './components/RouteMap'
import { SidePanel } from './components/SidePanel'
import { type RouteData, useRouteData } from './data'

export default function App() {
  const state = useRouteData()

  if (state.status === 'loading') {
    return <p className="message-screen">読み込み中…</p>
  }
  if (state.status === 'error') {
    return (
      <div className="message-screen">
        <p>ルートデータを読み込めませんでした。</p>
        <p>
          <code>backend</code> で <code>uv run python scripts/run_route.py</code> を実行してから、
          <code>frontend</code> で <code>npm run data</code> を実行してください。
        </p>
        <pre>{state.message}</pre>
      </div>
    )
  }
  return <RouteView data={state.data} />
}

/** データ読み込み後の画面。状態（useState）はここで持つ */
function RouteView({ data }: { data: RouteData }) {
  const [showBaseline, setShowBaseline] = useState(true)
  const [selectedCaution, setSelectedCaution] = useState<number | null>(null)

  return (
    <div className="layout">
      <main className="map-area">
        <RouteMap
          route={data.route}
          baseline={data.baseline}
          cautions={data.cautions}
          showBaseline={showBaseline}
          selectedCaution={selectedCaution}
          onSelectCaution={setSelectedCaution}
        />
      </main>
      <SidePanel
        summary={data.route.metadata}
        baselineSummary={data.baseline.metadata}
        cautions={data.cautions}
        showBaseline={showBaseline}
        onToggleBaseline={setShowBaseline}
        selectedCaution={selectedCaution}
        onSelectCaution={setSelectedCaution}
      />
    </div>
  )
}
