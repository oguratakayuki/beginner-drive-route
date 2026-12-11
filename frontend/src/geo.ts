/**
 * 座標の変換。
 * GeoJSON は [経度, 緯度]、Leaflet は [緯度, 経度] と順番が逆なので、変換はここだけで行う。
 */
import type { Position } from 'geojson'
import type { LatLngBoundsExpression, LatLngTuple } from 'leaflet'
import type { RouteCollection } from './types'

export function toLatLng([lon, lat]: Position): LatLngTuple {
  return [lat, lon]
}

/** ルート全体が収まる範囲（地図の初期表示に使う） */
export function routeBounds(...routes: RouteCollection[]): LatLngBoundsExpression {
  const points = routes.flatMap((r) => r.features.flatMap((f) => f.geometry.coordinates))
  const lats = points.map(([, lat]) => lat)
  const lons = points.map(([lon]) => lon)
  return [
    [Math.min(...lats), Math.min(...lons)],
    [Math.max(...lats), Math.max(...lons)],
  ]
}
