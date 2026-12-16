/**
 * ストリートビューへのリンク（src/streetview.ts と drive.stepHeadings）のテスト。`npm test` で実行する。
 *
 * [このファイルが担保すること]
 * - リンクが Google の公式の形式（Maps URLs のストリートビュー）になり、地点と向きが入ること
 * - 向きが 0〜359 の整数に収まること（-90° や 360° を渡しても、Google が受け付ける値になる）
 * - 手順ごとの向きが「その地点に進んでくる向き」になること（運転する向きの景色が開く）
 * - 出発（手前に道筋がない）は、そこから進んでいく向きになること
 * - 道筋が空（ルートを取得する前）でも落ちないこと
 */
import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { buildTrack, stepHeadings, type DriveSegment } from '../src/drive.ts'
import { streetViewUrl } from '../src/streetview.ts'

describe('streetViewUrl', () => {
  it('公式の形式で、地点（小数第6位）と向きを入れる', () => {
    assert.equal(
      streetViewUrl(33.5806123456, 130.3776, 90.4),
      'https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=33.580612,130.377600&heading=90',
    )
  })

  it('向きは 0〜359 に収める（-90° は 270°、360° は 0°）', () => {
    assert.match(streetViewUrl(33.58, 130.37, -90), /heading=270$/)
    assert.match(streetViewUrl(33.58, 130.37, 360), /heading=0$/)
  })
})

describe('stepHeadings', () => {
  // 東へ 200m 進んでから、北へ 200m 進む道筋（0.001度 ≒ 東西 93m・南北 111m。length_m で距離を決める）
  const east: DriveSegment = {
    geometry: { coordinates: [[130.37, 33.58], [130.372, 33.58]] },
    properties: { length_m: 200, highway: 'residential' },
  }
  const north: DriveSegment = {
    geometry: { coordinates: [[130.372, 33.58], [130.372, 33.582]] },
    properties: { length_m: 200, highway: 'residential' },
  }
  const track = buildTrack([east, north])
  // 出発（0m）・角で左折（200m）・到着（400m）
  const steps = [{ distance_m: 0 }, { distance_m: 200 }, { distance_m: 200 }]

  it('出発は進んでいく向き（東 90°）', () => {
    assert.equal(Math.round(stepHeadings(track, steps)[0]), 90)
  })

  it('曲がる交差点は、入ってくる向き（曲がる前の東 90°。曲がった先の北ではない）', () => {
    assert.equal(Math.round(stepHeadings(track, steps)[1]), 90)
  })

  it('到着は、入ってくる向き（北 0°）', () => {
    assert.equal(Math.round(stepHeadings(track, steps)[2]) % 360, 0)
  })

  it('道筋が空なら空の配列（ルートを取得する前でも落ちない）', () => {
    assert.deepEqual(stepHeadings([], steps), [])
  })
})
