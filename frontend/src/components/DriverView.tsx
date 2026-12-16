/**
 * 車の目線の表示（#23 の試作）。オープンデータ（OSM）の 3D の街の中を、車の位置から前を見る。
 *
 * MapLibre GL（ベクタータイルの地図を WebGL で描くライブラリ）で、OpenFreeMap の地図（OSM のデータ、
 * 建物を高さつきの箱で描く building-3d を含む）を表示し、カメラを「車の位置・運転席の高さ・進む向き」に置く。
 * 建物の高さは OSM のタグ（height・building:levels）から。タグがない建物は低い箱になる。
 *
 * 地図の区画の上半分に表示する（下半分は Leaflet の地図と現在地）。位置は DriveLayer が毎フレーム update で渡す
 * （React の状態を通さず、MapLibre のカメラを直接動かす）。
 *
 * カメラの置き方は camera.ts で事前に計算した向きから決める（毎フレームは読むだけ。ブレない）。
 * 交差点で止まっているあいだ（lift が 0 → 1）は、カメラを後ろ上に引いて交差点を見下ろし、
 * 道路の上に曲がる方向の大きな矢印を出す。
 *
 * 文字（店名など）は出さない。カメラが動くたびに置き直されて、ちらつくため。
 *
 * ルート上の道には、OSM の車線数から作った車線の線（端の線・中央線・車線の境の点線）を描く（#34。lanes.ts）。
 * 目安なので、画面の隅に「車線の線は目安」と出す。
 */
import L from 'leaflet'
import { type ExpressionSpecification, type GeoJSONSource, Map as MapLibreMap } from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import { type Ref, useEffect, useImperativeHandle, useRef } from 'react'
import { type BearingProfile, cameraPose, type CameraPose } from '../camera'
import { arrowGeometry, type DrivePosition, type TrackPoint } from '../drive'
import { laneMarkings } from '../lanes'
import { CAUTION_COLOR } from '../risk'
import type { CautionCollection, RouteCollection } from '../types'

// OpenFreeMap の地図（無料・キー不要。OSM のデータを OpenMapTiles の形式にしたもの）
const STYLE_URL = 'https://tiles.openfreemap.org/styles/liberty'
const ARROW_COLOR = '#ffb300'
// 追加するレイヤー（ルートの線・要注意の円・矢印）は、建物（building-3d）の下に入れる。
// 一番上に足すと、手前の建物の壁の上にも描かれてしまうため（道路と同じく地面に描く）
const BELOW_BUILDINGS = 'building-3d'
const EMPTY: GeoJSON.FeatureCollection = { type: 'FeatureCollection', features: [] }

// 道路の幅（m）。地図スタイルの道路のレイヤーは道路の種類ごとに分かれているので、レイヤーの名前で幅を決める
// （地図タイルには道の幅の情報がないので、種類ごとの目安）。上から順に、名前に含まれる語で判定する。
// 地図の線の太さ（px）ではなく実際の幅で描かないと、車の目線（ズーム20前後）では道路が髪の毛のように細くなる。
//
// 注意：幅を「道路の種類（地物の値）× ズーム」の1つの式にすると、MapLibre はズームの扱いを近似するため、
// カメラの近くの道路が実際よりずっと広く描かれ、画面いっぱいに広がった。ズームだけで決まる式にすれば正しい幅になる
const ROAD_WIDTHS_M: [RegExp, number][] = [
  [/motorway_link|_link/, 7],
  [/motorway|trunk_primary/, 13],
  [/secondary_tertiary/, 8],
  [/minor|street/, 4],
  [/service_track/, 3],
  [/path_pedestrian/, 1.5],
]
const DEFAULT_ROAD_WIDTH_M = 4
const CURB_M = 1 // 道路の縁（左右合わせて）
const ASPHALT_COLOR = '#9a9ea3'
const MARKING_COLOR = '#ffffff' // 車線の線
const MARKING_WIDTH_M = 0.2 // 車線の線の太さ（実際は 15〜20cm）
// 車線の境の点線：線の長さ 5m・すき間 5m（line-dasharray は線の太さを1とした長さ。0.2m × 25 = 5m）
const LANE_DASH = [25, 25]
const CURB_COLOR = '#e4e4e4' // 道路の縁（casing のレイヤー）

/**
 * 長さ（m）を、線の太さ（px）の式にする。1px が何 m かはズームで半分ずつ変わるので、
 * 「ズームが1上がると2倍」の指数の補間にする。65,200 は、ズーム0・緯度33.6°（福岡）で 1px の長さ（m）。
 */
function meters(width: number): ExpressionSpecification {
  return ['interpolate', ['exponential', 2], ['zoom'], 0, width / 65200, 24, (width * 2 ** 24) / 65200]
}

/** 毎フレーム渡す、カメラの見せ方 */
export type DriverCamera = {
  lift: number // 0：運転席の目線、1：交差点を見下ろす（その間はなめらかにつなぐ）
  focus: number | null // 止まっている（止まっていた）交差点の、出発からの距離（m）。矢印を出す。なければ null
}

export type DriverViewHandle = {
  update: (position: DrivePosition, camera: DriverCamera) => void
}

type Props = {
  ref: Ref<DriverViewHandle> // React 19 は ref を普通の props として受け取れる
  route: RouteCollection
  track: TrackPoint[] // 走る道筋
  profile: BearingProfile // 距離ごとのカメラの向き（ルートを取得したときに事前に計算したもの）
  cautions: CautionCollection
  // 表示を始めたときの車の位置。地図を作るときに1回だけ呼ぶ（一時停止中に切り替えても、今の場所から見る）
  getInitial: () => DrivePosition
}

export function DriverView({ ref, route, track, profile, cautions, getInitial }: Props) {
  const container = useRef<HTMLDivElement>(null)
  const map = useRef<MapLibreMap | null>(null)
  const shownFocus = useRef<number | null>(null) // 今、矢印を出している交差点（距離）
  // 地図を作るときに使う値。最初の描画のときの値を ref に取っておく（地図は1回だけ作るので、後の変更は使わない）
  const first = useRef({ route, track, profile, cautions, getInitial })

  // 最初の1回だけ地図を作る
  useEffect(() => {
    if (!container.current) return
    const { route, track, profile, cautions, getInitial } = first.current
    const initial = getInitial()
    // この上のクリック・ホイールが、下の Leaflet の地図に伝わらないようにする
    L.DomEvent.disableClickPropagation(container.current)
    L.DomEvent.disableScrollPropagation(container.current)

    const instance = new MapLibreMap({
      container: container.current,
      style: STYLE_URL,
      interactive: false, // 見るだけ（カメラは DriveLayer が動かす）
      maxPitch: 89,
      maxZoom: 24,
      attributionControl: { compact: true },
    })
    map.current = instance
    jump(instance, cameraPose(track, profile, initial, 0, null))
    instance.on('load', () => {
      styleForDriving(instance)
      // 建物のレイヤーがない地図なら、一番上に足す（存在しないレイヤーの下には入れられないため）
      const below = instance.getLayer(BELOW_BUILDINGS) ? BELOW_BUILDINGS : undefined
      // ルートの線（道路の上に描く。ナビの案内線のように見える）と、要注意ポイント
      instance.addSource('route', { type: 'geojson', data: route as GeoJSON.FeatureCollection })
      instance.addLayer({
        id: 'route-line',
        type: 'line',
        source: 'route',
        paint: { 'line-color': '#1f6feb', 'line-width': meters(1.2), 'line-opacity': 0.6 },
        layout: { 'line-cap': 'round', 'line-join': 'round' },
      }, below)
      // 車線の線（ルートの線の上に描く。ルートの線は半透明なので、下の道路も透けて見える）。
      // 形はここで1回だけ作る（lanes.ts）。種類ごとにレイヤーを分け、幅はズームだけで決まる式にする
      instance.addSource('lane-markings', {
        type: 'geojson',
        data: {
          type: 'FeatureCollection',
          features: laneMarkings(route.features).map(({ kind, coordinates }) => ({
            type: 'Feature',
            properties: { kind },
            geometry: { type: 'LineString', coordinates },
          })),
        },
      })
      instance.addLayer({
        id: 'lane-solid',
        type: 'line',
        source: 'lane-markings',
        filter: ['!=', ['get', 'kind'], 'lane'], // 端の線・中央線は実線
        paint: { 'line-color': MARKING_COLOR, 'line-width': meters(MARKING_WIDTH_M), 'line-opacity': 0.9 },
        layout: { 'line-join': 'round' },
      }, below)
      instance.addLayer({
        id: 'lane-dashed',
        type: 'line',
        source: 'lane-markings',
        filter: ['==', ['get', 'kind'], 'lane'], // 車線の境は点線
        paint: {
          'line-color': MARKING_COLOR,
          'line-width': meters(MARKING_WIDTH_M),
          'line-opacity': 0.9,
          'line-dasharray': LANE_DASH,
        },
      }, below)
      instance.addSource('cautions', { type: 'geojson', data: cautions as GeoJSON.FeatureCollection })
      instance.addLayer({
        id: 'caution-points',
        type: 'circle',
        source: 'cautions',
        paint: {
          'circle-color': CAUTION_COLOR,
          'circle-opacity': 0.6,
          'circle-radius': meters(8),
          // 地面に貼り付けて描く（地面と一緒に傾く）
          'circle-pitch-alignment': 'map',
          'circle-pitch-scale': 'map',
        },
      }, below)
      // 曲がる方向の矢印（交差点で止まっているときだけ中身を入れる）。軸は線、先端は三角形の面
      instance.addSource('turn-arrow', { type: 'geojson', data: EMPTY })
      instance.addLayer({
        id: 'turn-arrow-shaft',
        type: 'line',
        source: 'turn-arrow',
        filter: ['==', ['geometry-type'], 'LineString'],
        paint: { 'line-color': ARROW_COLOR, 'line-width': meters(3), 'line-opacity': 0.9 },
        layout: { 'line-cap': 'butt', 'line-join': 'round' },
      }, below)
      instance.addLayer({
        id: 'turn-arrow-head',
        type: 'fill',
        source: 'turn-arrow',
        filter: ['==', ['geometry-type'], 'Polygon'],
        paint: { 'fill-color': ARROW_COLOR, 'fill-opacity': 0.9 },
      }, below)
    })
    // 後片付け：表示をやめたら、WebGL の資源を解放する
    return () => {
      instance.remove()
      map.current = null
    }
    // 地図は最初の1回だけ作る（ルートが変わるとデモ自体が止まり、この表示も消える）
  }, [])

  useImperativeHandle(ref, () => ({
    update(position, { lift, focus }) {
      const instance = map.current
      if (!instance) return
      showArrow(instance, focus)
      jump(instance, cameraPose(track, profile, position, lift, focus))
    },
  }))

  /** 止まっている交差点が変わったときだけ、矢印の形を作り直す */
  function showArrow(instance: MapLibreMap, focus: number | null) {
    const source = instance.getSource('turn-arrow') as GeoJSONSource | undefined
    if (!source || focus === shownFocus.current) return // 地図の準備ができる前は、次のフレームでやり直す
    shownFocus.current = focus
    if (focus === null) {
      source.setData(EMPTY)
      return
    }
    const { shaft, head } = arrowGeometry(track, focus)
    source.setData({
      type: 'FeatureCollection',
      features: [
        { type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: shaft } },
        { type: 'Feature', properties: {}, geometry: { type: 'Polygon', coordinates: [head] } },
      ],
    })
  }

  return (
    <div className="driver-view">
      <div ref={container} className="driver-view-map" />
      <div className="driver-view-note">車線の線は OSM の情報による目安です（情報のない道は端の線だけ）</div>
    </div>
  )
}

/**
 * 地図のスタイルを、車の目線向けに変える。
 * 道路を実際の幅で、アスファルトの色にする（縁は casing のレイヤーを少し広くして明るい色に）。
 * 建物は不透明にし、空の色を付ける。
 */
function styleForDriving(instance: MapLibreMap) {
  for (const layer of instance.getStyle().layers) {
    if (layer.type !== 'line' || !('source-layer' in layer) || layer['source-layer'] !== 'transportation') continue
    if (/rail|hatching/.test(layer.id)) continue // 線路はそのまま
    const casing = layer.id.endsWith('_casing')
    const width = ROAD_WIDTHS_M.find(([pattern]) => pattern.test(layer.id))?.[1] ?? DEFAULT_ROAD_WIDTH_M
    instance.setPaintProperty(layer.id, 'line-width', meters(casing ? width + CURB_M : width))
    instance.setPaintProperty(layer.id, 'line-color', casing ? CURB_COLOR : ASPHALT_COLOR)
    instance.setPaintProperty(layer.id, 'line-opacity', 1)
    instance.setPaintProperty(layer.id, 'line-dasharray', undefined) // 点線の道（小道など）も実線に
  }
  // 文字（店名・道路名など）は出さない。カメラが動くたびに置き直されて、ちらつくため
  for (const layer of instance.getStyle().layers) {
    if (layer.type === 'symbol') instance.setLayoutProperty(layer.id, 'visibility', 'none')
  }
  // タイルの細かさ（遠くを簡略化したタイルで描く度合い）は MapLibre の既定のままにする。
  // setSourceTileLodParams で遠くまで細かいタイルにすると、地平線までのタイル（12秒で 2,000〜7,000枚）を
  // 読もうとして画面が固まり、地図のサーバーにも負担をかけるため。既定でも、見える範囲はほぼズーム14で描かれる
  if (instance.getLayer('building-3d')) {
    instance.setPaintProperty('building-3d', 'fill-extrusion-opacity', 1)
  }
  instance.setSky({ 'sky-color': '#9cc7ec', 'horizon-color': '#e3edf5', 'sky-horizon-blend': 0.6 })
}

/** カメラを、camera.ts が決めた位置・高さ（m）・向き・傾きに置く */
function jump(instance: MapLibreMap, pose: CameraPose) {
  const camera = instance.calculateCameraOptionsFromCameraLngLatAltRotation(
    [pose.lon, pose.lat],
    pose.altitude,
    pose.bearing,
    pose.pitch,
  )
  instance.jumpTo(camera)
}
