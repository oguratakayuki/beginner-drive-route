/**
 * 車線の線（src/lanes.ts）のテスト。`npm test` で実行する。
 *
 * [このファイルが担保すること]
 * - 線を進む向きの右（正）・左（負）に、指定した m だけずらせること。角でも、両側の辺から同じ距離になること
 * - lanes タグがある道は、車線の数で道幅を等分した位置に線が引かれ、対面通行の真ん中だけが中央線になること
 * - lanes タグがない道・1車線の道は、端の線だけになること（タグのない道に車線を作らない）
 * - 線が、車の目線の地図の灰色の道路（道路の種類ごとの幅）の内側に収まること
 * - 道幅・車線数が同じ区間が続くところは1本につながること（区間の境目で線が切れない）
 */
import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { EDGE_INSET_M, laneMarkings, offsetLine, roadWidthOf, type LaneSegment } from '../src/lanes.ts'

const M = 111_320 // 緯度1度の長さ（m）
const LAT = 33.58
const KX = M * Math.cos((LAT * Math.PI) / 180) // この緯度での経度1度の長さ（m）

/** 東へ進む直線の区間（約 93m） */
function eastward(highway: string, lanes: number | null, oneway = false, from = 130.37): LaneSegment {
  return {
    geometry: { coordinates: [[from, LAT], [from + 0.001, LAT]] },
    properties: { highway, lanes, oneway },
  }
}

/** 東へ進む線の、中心からのずれ（m。右＝南が正） */
function shiftOf(coordinates: number[][]): number {
  return (LAT - coordinates[0][1]) * M
}

describe('offsetLine', () => {
  it('東へ進む線を右へ 2m ずらすと、南へ 2m（左へずらすと北へ）', () => {
    const line = [[130.37, LAT], [130.371, LAT]]
    assert.ok(Math.abs(shiftOf(offsetLine(line, 2)) - 2) < 1e-6)
    assert.ok(Math.abs(shiftOf(offsetLine(line, -2)) + 2) < 1e-6)
  })

  it('直角の角では、角の点が両方の辺から同じ距離（√2 倍ずれる）', () => {
    // 東へ進んでから北へ曲がる。右へ 2m ずらすと、角の点は南東へ 2√2 m
    const corner = [[130.37, LAT], [130.371, LAT], [130.371, LAT + 0.001]]
    const [, c] = offsetLine(corner, 2)
    const dx = (c[0] - 130.371) * KX
    const dy = (c[1] - LAT) * M
    assert.ok(Math.abs(dx - 2) < 1e-3 && Math.abs(dy + 2) < 1e-3, `東へ ${dx}m・南へ ${-dy}m`)
  })

  it('同じ点が続いても（長さ0の辺）落ちない', () => {
    const line = [[130.37, LAT], [130.37, LAT], [130.371, LAT]]
    assert.equal(offsetLine(line, 1).every(([lon, lat]) => Number.isFinite(lon) && Number.isFinite(lat)), true)
  })
})

describe('roadWidthOf', () => {
  it('道路の種類ごとの幅（車の目線の地図と同じ）。結合された種類は最初のもの、ランプは 7m', () => {
    assert.equal(roadWidthOf('trunk'), 13)
    assert.equal(roadWidthOf('tertiary'), 8)
    assert.equal(roadWidthOf('residential・unclassified'), 4)
    assert.equal(roadWidthOf('trunk_link'), 7)
    assert.equal(roadWidthOf(null), 4)
  })
})

describe('laneMarkings', () => {
  it('lanes タグがない道は、端の線だけ（道路の縁から 0.5m 内側）', () => {
    const marks = laneMarkings([eastward('residential', null)])
    assert.deepEqual(marks.map((m) => m.kind), ['edge', 'edge'])
    const shifts = marks.map((m) => shiftOf(m.coordinates)).sort((a, b) => a - b)
    assert.ok(Math.abs(shifts[0] + (2 - EDGE_INSET_M)) < 1e-6 && Math.abs(shifts[1] - (2 - EDGE_INSET_M)) < 1e-6)
  })

  it('1車線の道も、端の線だけ', () => {
    assert.deepEqual(laneMarkings([eastward('tertiary', 1)]).map((m) => m.kind), ['edge', 'edge'])
  })

  it('対面通行の2車線は、真ん中に中央線', () => {
    const marks = laneMarkings([eastward('tertiary', 2)])
    assert.deepEqual(marks.map((m) => m.kind), ['edge', 'edge', 'center'])
    assert.ok(Math.abs(shiftOf(marks[2].coordinates)) < 1e-6)
  })

  it('対面通行の4車線は、中央線と、左右に車線の境の線（道幅を4等分した位置）', () => {
    const marks = laneMarkings([eastward('trunk', 4)])
    assert.deepEqual(marks.map((m) => m.kind), ['edge', 'edge', 'lane', 'center', 'lane'])
    // 端の線は中心から 6m。その間（12m）を4等分するので、境は -3m・0m・3m
    const inner = marks.slice(2).map((m) => Math.round(shiftOf(m.coordinates) * 100) / 100)
    assert.deepEqual(inner.map((s) => Math.abs(s)), [3, 0, 3])
  })

  it('一方通行の2車線は、中央線ではなく車線の境の線', () => {
    assert.deepEqual(laneMarkings([eastward('trunk', 2, true)]).map((m) => m.kind), ['edge', 'edge', 'lane'])
  })

  it('線は灰色の道路（種類ごとの幅）の内側に収まる', () => {
    for (const marking of laneMarkings([eastward('trunk', 4)])) {
      assert.ok(Math.abs(shiftOf(marking.coordinates)) <= roadWidthOf('trunk') / 2)
    }
  })

  it('道幅・車線数が同じ区間が続くと1本につながり、変わるところで分かれる', () => {
    const marks = laneMarkings([
      eastward('tertiary', 2, false, 130.37),
      eastward('tertiary', 2, false, 130.371),
      eastward('residential', null, false, 130.372),
    ])
    assert.equal(marks.filter((m) => m.kind === 'center').length, 1)
    assert.equal(marks.find((m) => m.kind === 'center')!.coordinates.length, 3) // 2区間で3点（つなぎ目は重ねない）
    assert.equal(marks.filter((m) => m.kind === 'edge').length, 4) // 3つ目の区間（道幅が違う）は別の端の線
  })

  it('区間がなければ、線もない', () => {
    assert.deepEqual(laneMarkings([]), [])
  })
})
