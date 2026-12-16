/**
 * Google マップのストリートビューを開くリンク（#33）。
 *
 * Google の公式の URL の形式（Maps URLs）を使う。API キーは不要で、リンクを開くだけなら規約上の問題もない。
 * 画像を取得・保存・埋め込みはしない（ストリートビューの画像は、規約で保存や動画への利用が禁止されている）。
 *   https://developers.google.com/maps/documentation/urls/get-started#street-view-action
 *
 * viewpoint の近くにパノラマ（360°の写真）があれば、いちばん近いものが開く。
 * heading（北が 0°、時計回り）に、その地点へ進んでくる向きを入れると、運転する向きから見た景色になる。
 *
 * Node のテストから直接読み込むので、import はしない。
 */

/** ストリートビューを、緯度・経度の地点から heading の向きを見て開く URL */
export function streetViewUrl(lat: number, lon: number, heading: number): string {
  // 小数第6位（約10cm）で十分。向きは整数にして、0〜359 に収める
  const viewpoint = `${lat.toFixed(6)},${lon.toFixed(6)}`
  const degrees = ((Math.round(heading) % 360) + 360) % 360
  // 値は数字・小数点・マイナス・カンマだけなので、エスケープせずにそのままつなぐ
  // （URLSearchParams を使うとカンマが %2C になり、公式の例の形と変わるため）
  return `https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=${viewpoint}&heading=${degrees}`
}
