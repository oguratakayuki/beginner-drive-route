/**
 * 地図。ルート（リスクで色分け）・最短経路・要注意ポイントを描画する。
 * 状態は持たず、App から受け取った props をそのまま描画する。
 */
import type { Position } from 'geojson'
import { useEffect } from 'react'
import {
  CircleMarker,
  MapContainer,
  Polyline,
  Popup,
  TileLayer,
  Tooltip,
  useMap,
} from 'react-leaflet'
import { routeBounds, toLatLng } from '../geo'
import { BASELINE_COLOR, CAUTION_COLOR, CAUTION_KIND_LABEL, riskLevel } from '../risk'
import type { Caution, CautionCollection, RouteCollection, RouteSegment } from '../types'

type Props = {
  route: RouteCollection
  baseline: RouteCollection
  cautions: CautionCollection
  showBaseline: boolean
  selectedCaution: number | null // cautions.features の添字
  onSelectCaution: (index: number) => void
}

export function RouteMap({
  route,
  baseline,
  cautions,
  showBaseline,
  selectedCaution,
  onSelectCaution,
}: Props) {
  return (
    // zoomSnap=0.5：縮尺を 0.5 段階で合わせ、ルートが画面にちょうど収まるようにする
    <MapContainer
      bounds={routeBounds(route, baseline)}
      boundsOptions={{ padding: [40, 40] }}
      zoomSnap={0.5}
    >
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
        url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
      />

      {/* 下に描いたものほど上に重なるので、最短経路 → ルート → 要注意ポイントの順 */}
      {showBaseline &&
        baseline.features.map((segment, i) => (
          <Polyline
            key={`baseline-${i}`}
            positions={segment.geometry.coordinates.map(toLatLng)}
            pathOptions={{ color: BASELINE_COLOR, weight: 5, opacity: 0.85, dashArray: '8 8' }}
          />
        ))}

      {route.features.map((segment, i) => (
        <RouteSegmentLine key={`route-${i}`} segment={segment} />
      ))}

      <EndpointMarker position={route.features[0].geometry.coordinates[0]} label="出発" />
      <EndpointMarker position={route.features.at(-1)!.geometry.coordinates.at(-1)!} label="到着" />

      {cautions.features.map((caution, i) => (
        <CautionMarker
          key={`caution-${i}`}
          caution={caution}
          selected={i === selectedCaution}
          onClick={() => onSelectCaution(i)}
        />
      ))}

      <FlyToCaution caution={selectedCaution === null ? null : cautions.features[selectedCaution]} />
    </MapContainer>
  )
}

function RouteSegmentLine({ segment }: { segment: RouteSegment }) {
  const { risk, reasons, name, length_m } = segment.properties
  return (
    <Polyline
      positions={segment.geometry.coordinates.map(toLatLng)}
      pathOptions={{ color: riskLevel(risk).color, weight: 6, opacity: 0.9 }}
    >
      {/* <Popup> の中身は React が描画するので、道路名などの文字列は自動でエスケープされる */}
      <Popup>
        <strong>{name ?? '名称なし'}</strong>
        <div>
          リスク {risk.toFixed(2)}（{length_m.toFixed(0)}m）
        </div>
        <ul className="popup-reasons">
          {reasons.map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
      </Popup>
    </Polyline>
  )
}

function CautionMarker({
  caution,
  selected,
  onClick,
}: {
  caution: Caution
  selected: boolean
  onClick: () => void
}) {
  const { kinds, messages } = caution.properties
  return (
    <CircleMarker
      center={toLatLng(caution.geometry.coordinates)}
      radius={selected ? 12 : 8}
      pathOptions={{ color: '#ffffff', weight: 2, fillColor: CAUTION_COLOR, fillOpacity: 1 }}
      eventHandlers={{ click: onClick }}
    >
      <Popup>
        <strong>{kinds.map((kind) => CAUTION_KIND_LABEL[kind]).join('・')}</strong>
        <ul className="popup-reasons">
          {messages.map((message) => (
            <li key={message}>{message}</li>
          ))}
        </ul>
      </Popup>
    </CircleMarker>
  )
}

/** 出発地・到着地。ラベルを常に表示する */
function EndpointMarker({ position, label }: { position: Position; label: string }) {
  return (
    <CircleMarker
      center={toLatLng(position)}
      radius={7}
      pathOptions={{ color: '#222222', weight: 3, fillColor: '#ffffff', fillOpacity: 1 }}
    >
      <Tooltip permanent direction="top" offset={[0, -8]}>
        {label}
      </Tooltip>
    </CircleMarker>
  )
}

/** 要注意ポイントが選ばれたら、その地点へ地図を移動する（描画するものは無い） */
function FlyToCaution({ caution }: { caution: Caution | null }) {
  const map = useMap()
  useEffect(() => {
    if (caution) {
      map.flyTo(toLatLng(caution.geometry.coordinates), 18, { duration: 0.8 })
    }
  }, [map, caution])
  return null
}
