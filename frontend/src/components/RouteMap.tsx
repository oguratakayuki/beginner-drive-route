/**
 * 地図。ルート（リスクで色分け）・最短経路・要注意ポイントと、出発地・到着地を描画する。
 * 状態は持たず、App から受け取った props を描画し、操作（クリック・ドラッグ）を App に伝える。
 */
import L, { type LatLngBoundsExpression, type PathOptions } from 'leaflet'
import { useEffect, useRef } from 'react'
import {
  CircleMarker,
  GeoJSON,
  MapContainer,
  Marker,
  Polyline,
  Popup,
  TileLayer,
  useMap,
  useMapEvents,
} from 'react-leaflet'
import type { AreaOutline, RouteData } from '../data'
import { boundsOf, type LatLng, roundLatLng, toLatLng } from '../geo'
import {
  accidentNote,
  BASELINE_COLOR,
  CAUTION_COLOR,
  CAUTION_KIND_LABEL,
  riskLevel,
  SCENE_LABEL,
  waypointTitle,
} from '../risk'
import type { Caution, RouteSegment, Waypoint } from '../types'

type Props = {
  area: AreaOutline | null // 対象エリアの境界線（取得できるまでは null）
  data: RouteData | null
  origin: LatLng
  destination: LatLng
  onMoveOrigin: (point: LatLng) => void
  onMoveDestination: (point: LatLng) => void
  onClickMap: (point: LatLng) => void
  showBaseline: boolean
  selectedCaution: number | null // data.cautions.features の添字
  onSelectCaution: (index: number) => void
}

// 線やマーカーをクリックしたときに、地図そのもののクリック（地点を置く操作）まで
// 伝わらないようにする。これがないと、区間の説明を見ようとしただけで出発地が動いてしまう。
const NO_BUBBLE: PathOptions = { bubblingMouseEvents: false }

// 対象エリアの枠の色（地図のタイルに埋もれないよう、濃いめの色にする）
const AREA_COLOR = '#1f4e79'

// 全体を表示するときの余白。右上の「全体を表示」ボタンに地点が隠れないよう、上を広めにとる
const FIT_OPTIONS: L.FitBoundsOptions = { paddingTopLeft: [40, 64], paddingBottomRight: [40, 40] }

// 拡大できる上限。OpenStreetMap の地図の画像は 19 までしかないので、
// それより先（20）は 19 の画像を引き伸ばして表示する（少しぼやけるが、交差点の形は見やすくなる）
const MAX_ZOOM = 20
const TILE_MAX_NATIVE_ZOOM = 19

// 要注意ポイントへ移動するときの縮尺。交差点の周りの道も見えるよう、上限より少し引いておく
const CAUTION_ZOOM = 18

export function RouteMap({
  area,
  data,
  origin,
  destination,
  onMoveOrigin,
  onMoveDestination,
  onClickMap,
  showBaseline,
  selectedCaution,
  onSelectCaution,
}: Props) {
  // 「全体を表示」の範囲：ルート・最短経路・出発地・到着地がすべて収まるようにする
  const routePoints = data
    ? [data.route, data.baseline].flatMap((r) =>
        r.features.flatMap((f) => f.geometry.coordinates.map(toLatLng)),
      )
    : []
  const bounds = boundsOf([origin, destination, ...routePoints])

  return (
    // bounds は最初の表示範囲だけに使われる（あとから props が変わっても地図は動かない）。
    // zoomSnap=0.5：縮尺を 0.5 段階で合わせ、ルートが画面にちょうど収まるようにする
    <MapContainer
      bounds={boundsOf([origin, destination])}
      boundsOptions={FIT_OPTIONS}
      zoomSnap={0.5}
      maxZoom={MAX_ZOOM}
    >
      {/* maxZoom を指定しないと、地図の画像の上限（18）で止まってしまう */}
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
        url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
        maxZoom={MAX_ZOOM}
        maxNativeZoom={TILE_MAX_NATIVE_ZOOM}
      />

      {/*
        対象エリア（県境）の枠。interactive=false でクリックを地図に通す（枠の中をクリックして地点を置ける）。
        react-leaflet の GeoJSON は data が変わっても描き直さないが、境界線は1回しか取得しないので問題ない。
      */}
      {area && (
        <GeoJSON
          data={area}
          style={{ color: AREA_COLOR, weight: 2.5, dashArray: '10 6', fill: false }}
          interactive={false}
        />
      )}

      {/* 下に描いたものほど上に重なるので、最短経路 → ルート → 要注意ポイント → 地点の順 */}
      {data && showBaseline &&
        data.baseline.features.map((segment, i) => (
          <Polyline
            key={`baseline-${i}`}
            positions={segment.geometry.coordinates.map(toLatLng)}
            pathOptions={{
              ...NO_BUBBLE,
              color: BASELINE_COLOR,
              weight: 5,
              opacity: 0.85,
              dashArray: '8 8',
            }}
          />
        ))}

      {data?.route.features.map((segment, i) => (
        <RouteSegmentLine key={`route-${i}`} segment={segment} />
      ))}

      {data?.cautions.features.map((caution, i) => (
        <CautionMarker
          key={`caution-${i}`}
          caution={caution}
          selected={i === selectedCaution}
          onClick={() => onSelectCaution(i)}
        />
      ))}

      {data?.waypoints.features.map((waypoint) => (
        <WaypointMarker key={`waypoint-${waypoint.properties.order}`} waypoint={waypoint} />
      ))}

      <EndpointMarker position={origin} icon={ORIGIN_ICON} onMove={onMoveOrigin} />
      <EndpointMarker position={destination} icon={DESTINATION_ICON} onMove={onMoveDestination} />

      <ClickToPlace onClick={onClickMap} />
      <FitBoundsControl bounds={bounds} fitOnFirstRoute={data !== null} />
      <FlyToCaution
        caution={data && selectedCaution !== null ? data.cautions.features[selectedCaution] : null}
      />
    </MapContainer>
  )
}

function RouteSegmentLine({ segment }: { segment: RouteSegment }) {
  const { risk, reasons, name, length_m } = segment.properties
  return (
    <Polyline
      positions={segment.geometry.coordinates.map(toLatLng)}
      pathOptions={{ ...NO_BUBBLE, color: riskLevel(risk).color, weight: 6, opacity: 0.9 }}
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
  const note = accidentNote(caution.properties)
  return (
    <CircleMarker
      center={toLatLng(caution.geometry.coordinates)}
      radius={selected ? 12 : 8}
      pathOptions={{
        ...NO_BUBBLE,
        color: '#ffffff',
        weight: 2,
        fillColor: CAUTION_COLOR,
        fillOpacity: 1,
      }}
      eventHandlers={{ click: onClick }}
    >
      <Popup>
        <strong>{kinds.map((kind) => CAUTION_KIND_LABEL[kind]).join('・')}</strong>
        <ul className="popup-reasons">
          {messages.map((message) => (
            <li key={message}>{message}</li>
          ))}
          {note && <li>{note}</li>}
        </ul>
      </Popup>
    </CircleMarker>
  )
}

/**
 * 出発地・到着地のアイコン。
 * Leaflet 標準のピン画像は Vite のビルドで画像のパスが崩れやすいので、HTML と CSS で描く（divIcon）。
 * html に入れるのは固定の文字列だけ（利用者の入力は入れない）なので、エスケープは不要。
 */
function endpointIcon(label: string, className: string): L.DivIcon {
  return L.divIcon({
    className: `endpoint-icon ${className}`,
    html: `<span>${label}</span>`,
    iconSize: [44, 26],
    iconAnchor: [22, 26], // アイコンの下端中央が地点を指す
  })
}
const ORIGIN_ICON = endpointIcon('出発', 'origin')

/**
 * 立ち寄る場所（練習シーン）のマーカー。立ち寄る順の番号を四角で表示する。
 * html に入れるのは数値（order）だけなので、エスケープは不要。名前は Popup（React が描画）に出す。
 */
function WaypointMarker({ waypoint }: { waypoint: Waypoint }) {
  const { order, scene, name, area_m2 } = waypoint.properties
  const icon = L.divIcon({
    className: 'waypoint-icon',
    html: `<span>${order}</span>`,
    iconSize: [24, 24],
    iconAnchor: [12, 12],
  })
  return (
    <Marker position={toLatLng(waypoint.geometry.coordinates)} icon={icon}>
      <Popup>
        <strong>
          {order}. {SCENE_LABEL[scene]}
        </strong>
        <div>{waypointTitle(waypoint.properties)}</div>
        {/* 名前のない駐車場は、呼び名（waypointTitle）にすでに広さが入っている */}
        {name && area_m2 !== null && <div>駐車場の広さ：約{area_m2.toLocaleString()}m²</div>}
      </Popup>
    </Marker>
  )
}
const DESTINATION_ICON = endpointIcon('到着', 'destination')

/** ドラッグで動かせる地点のマーカー。離したときに新しい位置を App に伝える */
function EndpointMarker({
  position,
  icon,
  onMove,
}: {
  position: LatLng
  icon: L.DivIcon
  onMove: (point: LatLng) => void
}) {
  return (
    <Marker
      position={position}
      icon={icon}
      draggable
      eventHandlers={{
        dragend: (event) => {
          const { lat, lng } = (event.target as L.Marker).getLatLng()
          onMove(roundLatLng([lat, lng]))
        },
      }}
    />
  )
}

/** 地図のクリックを受け取る（描画するものは無い） */
function ClickToPlace({ onClick }: { onClick: (point: LatLng) => void }) {
  useMapEvents({
    click: (event) => onClick(roundLatLng([event.latlng.lat, event.latlng.lng])),
  })
  return null
}

/**
 * 地図の右上に「全体を表示」ボタンを置く。最初にルートが届いたときも、自動で全体を表示する。
 * （地点を動かすたびに縮尺が変わると操作しにくいので、自動で合わせるのは最初の1回だけ）
 */
function FitBoundsControl({
  bounds,
  fitOnFirstRoute,
}: {
  bounds: LatLngBoundsExpression
  fitOnFirstRoute: boolean
}) {
  const map = useMap()
  const fitted = useRef(false)
  const container = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (fitOnFirstRoute && !fitted.current) {
      map.fitBounds(bounds, FIT_OPTIONS)
      fitted.current = true
    }
  }, [map, bounds, fitOnFirstRoute])

  // ボタンのクリックが地図まで伝わると、ボタンの下に地点が置かれてしまうので止める
  useEffect(() => {
    if (container.current) L.DomEvent.disableClickPropagation(container.current)
  }, [])

  return (
    <div className="leaflet-top leaflet-right">
      <div ref={container} className="leaflet-control leaflet-bar">
        <button type="button" className="fit-button" onClick={() => map.fitBounds(bounds, FIT_OPTIONS)}>
          全体を表示
        </button>
      </div>
    </div>
  )
}

/** 要注意ポイントが選ばれたら、その地点へ地図を移動する（描画するものは無い） */
function FlyToCaution({ caution }: { caution: Caution | null }) {
  const map = useMap()
  useEffect(() => {
    if (caution) {
      map.flyTo(toLatLng(caution.geometry.coordinates), CAUTION_ZOOM, { duration: 0.8 })
    }
  }, [map, caution])
  return null
}
