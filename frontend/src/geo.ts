/**
 * 座標の変換と、対象エリアの範囲。
 * GeoJSON は [経度, 緯度]、Leaflet は [緯度, 経度] と順番が逆なので、変換はここだけで行う。
 */
import type { Position } from 'geojson'
import type { LatLngBoundsExpression, LatLngTuple } from 'leaflet'

/** [緯度, 経度]。画面の中ではこの順番で扱う */
export type LatLng = LatLngTuple

export function toLatLng([lon, lat]: Position): LatLng {
  return [lat, lon]
}

/**
 * 小数第6位（約10cm）に丸める。クリック位置は 33.572579934825015 のように桁が多く、
 * URL やエラーメッセージが読みにくくなるため。backend の GeoJSON の座標も同じ桁数にしている。
 */
export function roundLatLng([lat, lon]: LatLng): LatLng {
  return [Number(lat.toFixed(6)), Number(lon.toFixed(6))]
}

/**
 * 対象エリア（道路データがある範囲）。
 * backend の config.TARGET_AREA と同じ値にしておく。範囲外を選ぶと API が 400 を返す。
 */
export const TARGET_AREA: [LatLng, LatLng] = [
  [33.574, 130.366], // 南西
  [33.598, 130.408], // 北東
]

/** 渡した座標がすべて収まる範囲（「全体を表示」に使う） */
export function boundsOf(points: LatLng[]): LatLngBoundsExpression {
  const lats = points.map(([lat]) => lat)
  const lons = points.map(([, lon]) => lon)
  return [
    [Math.min(...lats), Math.min(...lons)],
    [Math.max(...lats), Math.max(...lons)],
  ]
}
