/**
 * ストリートビューへのリンク（src/streetview.ts と drive.stepViewpoints）のテスト。`npm test` で実行する。
 *
 * [このファイルが担保すること]
 * - リンクが Google の公式の形式（Maps URLs のストリートビュー）になり、地点と向きが入ること
 * - 向きが 0〜359 の整数に収まること（-90° や 360° を渡しても、Google が受け付ける値になる）
 * - 手順ごとに、交差点の 25m 手前（曲がる前の道の上）から、交差点の方を見る位置と向きになること
 *   （交差する道・横断歩道の全体が、運転席から近づくときの景色で見える）
 * - 前の手順（前の交差点）より手前には下がらないこと（別の道から見てしまわない）
 * - 出発（手前に道筋がない）は、そこから進んでいく向きになること
 * - 道筋が空（ルートを取得する前）でも落ちないこと
 */
import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { buildTrack, pointAtDistance, stepViewpoints, type DriveSegment } from '../src/drive.ts'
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

describe('stepViewpoints', () => {
  // 東へ 200m 進んでから、北へ 200m 進む道筋（length_m で距離を決める）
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
  const views = stepViewpoints(track, steps)
  const corner = pointAtDistance(track, 200)

  it('出発は、その地点から進んでいく向き（東 90°）', () => {
    assert.equal(views[0].lat, track[0].lat)
    assert.equal(views[0].lon, track[0].lon)
    assert.equal(Math.round(views[0].heading), 90)
  })

  it('曲がる交差点は、25m 手前（曲がる前の道）から交差点を見る（東 90°。曲がった先の北ではない）', () => {
    assert.equal(views[1].lat, corner.lat, '曲がる前の東西の道の上')
    // 0.002度で 200m の道なので、25m 手前は 0.00025度 西
    assert.ok(Math.abs(corner.lon - views[1].lon - 0.00025) < 1e-9, `経度 ${views[1].lon}`)
    assert.equal(Math.round(views[1].heading), 90)
  })

  it('到着は、25m 手前から見る（北 0°）', () => {
    assert.equal(views[2].lon, corner.lon, '南北の道の上')
    assert.equal(Math.round(views[2].heading) % 360, 0)
  })

  it('前の手順が 25m より近いときは、前の手順の位置までしか下がらない', () => {
    const near = stepViewpoints(track, [{ distance_m: 0 }, { distance_m: 190 }, { distance_m: 20 }])
    // 210m の手順の 20m 手前（190m。曲がる前の道の上）から、北東の手順の地点を見る
    const from = pointAtDistance(track, 190)
    assert.equal(near[2].lat, from.lat)
    assert.equal(near[2].lon, from.lon)
    assert.ok(near[2].heading > 0 && near[2].heading < 90, `北東を見る ${near[2].heading}`)
  })

  it('前の手順と同じ位置なら下がらず、進んでくる向き', () => {
    const same = stepViewpoints(track, [{ distance_m: 0 }, { distance_m: 200 }, { distance_m: 0 }])
    assert.equal(same[2].lat, corner.lat)
    assert.equal(same[2].lon, corner.lon)
    assert.equal(Math.round(same[2].heading), 90)
  })

  it('道筋が空なら空の配列（ルートを取得する前でも落ちない）', () => {
    assert.deepEqual(stepViewpoints([], steps), [])
  })
})
