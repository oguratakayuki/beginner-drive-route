/**
 * 車の目線で使う地図タイルを、ルートを取得したあと裏で先に読み込む（#23）。
 *
 * MapLibre は、カメラが動いてから必要なタイルを取得するので、取得が間に合わないと
 * 建物や道路が後から現れる。ルート沿いのタイルを先に取得しておけば、ブラウザのキャッシュから
 * すぐに読める（OpenFreeMap のタイルは長期間キャッシュしてよい設定になっている）。
 *
 * 計算（どのタイルが要るか）は純粋な関数にし、tests/tiles.test.ts で確かめる。
 */

/** 地図タイルの番号（ズーム z で、左上から x 番目・y 番目） */
export type Tile = { z: number; x: number; y: number }

/**
 * 緯度経度を含むタイルの番号（Web メルカトル。OSM・MapLibre と同じ番号の付け方）。
 * 経度はそのまま等分し、緯度はメルカトル図法の縦の位置に変換してから等分する。
 */
export function tileOf(lat: number, lon: number, z: number): Tile {
  const n = 2 ** z
  const x = Math.floor(((lon + 180) / 360) * n)
  const radians = (lat * Math.PI) / 180
  const y = Math.floor(((1 - Math.asinh(Math.tan(radians)) / Math.PI) / 2) * n)
  return { z, x, y }
}

/**
 * ルートの点が通るタイルと、その周り（margin 枚ずつ）のタイル。重複はなくす。
 * 周りも含めるのは、車の目線では前方の遠くまで見えるため。
 */
export function tilesAlongTrack(points: { lat: number; lon: number }[], z: number, margin = 1): Tile[] {
  const seen = new Map<string, Tile>() // "x/y" → タイル（Ruby の Hash で重複を除くのと同じ）
  for (const { lat, lon } of points) {
    const center = tileOf(lat, lon, z)
    for (let dx = -margin; dx <= margin; dx++) {
      for (let dy = -margin; dy <= margin; dy++) {
        const tile = { z, x: center.x + dx, y: center.y + dy }
        seen.set(`${tile.x}/${tile.y}`, tile)
      }
    }
  }
  return [...seen.values()]
}

/** タイルの URL（{z}/{x}/{y} の形のひな形に番号を入れる） */
export function tileUrl(template: string, { z, x, y }: Tile): string {
  return template.replace('{z}', String(z)).replace('{x}', String(x)).replace('{y}', String(y))
}

/**
 * タイルを順に取得して、ブラウザのキャッシュに入れておく（中身は使わない）。
 * 同時に取得する数を concurrency 本までにして、地図のサーバーに負担をかけすぎないようにする。
 * signal でやめられる（ルートが変わったときなど）。取得に失敗しても、表示のときに取り直すので無視する。
 */
export async function prefetchTiles(
  template: string,
  tiles: Tile[],
  signal: AbortSignal,
  concurrency = 4,
): Promise<void> {
  const queue = [...tiles]
  const worker = async () => {
    while (queue.length > 0 && !signal.aborted) {
      const tile = queue.shift()!
      await fetch(tileUrl(template, tile), { signal }).catch(() => undefined)
    }
  }
  await Promise.all(Array.from({ length: concurrency }, worker))
}

// OpenFreeMap のタイルの案内（TileJSON）。タイルの URL には更新日が入っていて変わるので、毎回ここから読む
const TILEJSON_URL = 'https://tiles.openfreemap.org/planet'
let template: Promise<string> | null = null

/** 今のタイルの URL のひな形（1回だけ取得して使い回す。失敗したら次の呼び出しで取り直す） */
export function tileTemplate(): Promise<string> {
  template ??= fetch(TILEJSON_URL)
    .then((res) => res.json())
    .then((json: { tiles: string[] }) => json.tiles[0])
    .catch((error) => {
      template = null
      throw error
    })
  return template
}
