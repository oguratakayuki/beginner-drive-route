/**
 * 車の目線のカメラの計算（src/camera.ts）と、タイルの先読み（src/tiles.ts）のテスト。
 *
 * [このファイルが担保すること]
 * - カメラの向きは、ルート全体について事前に計算され、同じ距離なら必ず同じ向きになること
 * - 曲がり角では、手前から向きが変わり始め、曲がったあとは曲がった先の向きになること（遅れない）
 * - 交差点で止まるときのカメラ（lift）が、運転席の目線と見下ろす位置をなめらかにつなぐこと
 * - ルートの点から、必要な地図タイルの番号を重複なく求められること
 */
import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  bearingAt,
  bearingProfile,
  CAMERA_ALTITUDE_M,
  CAMERA_PITCH,
  cameraPose,
  easeInOut,
} from '../src/camera.ts'
import { buildTrack, type DriveSegment, positionAt, timeAtDistance } from '../src/drive.ts'
import { tileOf, tilesAlongTrack, tileUrl } from '../src/tiles.ts'

// 東へ 100m 進み、北へ曲がって 100m（L 字の道）
const corner: DriveSegment[] = [
  {
    geometry: { coordinates: [[130.384, 33.585], [130.385, 33.585]] },
    properties: { highway: 'residential', length_m: 100 },
  },
  {
    geometry: { coordinates: [[130.385, 33.585], [130.385, 33.586]] },
    properties: { highway: 'residential', length_m: 100 },
  },
]
const track = buildTrack(corner)
const profile = bearingProfile(track)
const at = (distance: number) => positionAt(track, timeAtDistance(track, distance))

describe('bearingProfile / bearingAt', () => {
  it('まっすぐの区間では、進む向きを見る（東へ進むなら 90°）', () => {
    assert.equal(Math.round(bearingAt(profile, 30)), 90)
  })

  it('曲がり角の手前から向きが変わり始め、曲がったあとは北（0°）を向く', () => {
    const before = bearingAt(profile, 95)
    assert.ok(before < 89 && before > 1, `角の 5m 手前は東と北の間: ${before}`)
    assert.ok(Math.abs(bearingAt(profile, 140)) < 1 || bearingAt(profile, 140) > 359, '曲がった 40m 先は北')
  })

  it('ルートを取得する前（道筋が空）でも落ちない', () => {
    assert.deepEqual(bearingProfile([]).bearings, [])
    assert.equal(bearingAt(bearingProfile([]), 10), 0)
  })

  it('同じ距離なら、何度計算しても同じ向き（フレームの間隔に左右されない）', () => {
    assert.equal(bearingAt(bearingProfile(track), 97.3), bearingAt(profile, 97.3))
  })
})

describe('easeInOut / cameraPose', () => {
  it('ゆっくり始まりゆっくり終わる（両端は 0 と 1、真ん中は 0.5）', () => {
    assert.equal(easeInOut(0), 0)
    assert.equal(easeInOut(0.5), 0.5)
    assert.equal(easeInOut(1), 1)
    assert.ok(easeInOut(0.1) < 0.1, '始まりはゆっくり')
  })

  it('lift = 0 は運転席の目線（車の位置・高さ 4m・傾き 80°）', () => {
    const pose = cameraPose(track, profile, at(50), 0, null)
    assert.equal(pose.altitude, CAMERA_ALTITUDE_M)
    assert.equal(pose.pitch, CAMERA_PITCH)
    assert.ok(Math.abs(pose.lon - at(50).lon) < 1e-9)
  })

  it('lift = 1 は交差点の手前上から、入ってくる向きで見下ろす', () => {
    const pose = cameraPose(track, profile, at(100), 1, 100)
    assert.ok(pose.altitude > 30 && pose.pitch < 60)
    assert.ok(pose.lon < at(100).lon, '交差点より手前（西）に引いている')
    assert.equal(Math.round(pose.bearing), 90) // 東から入ってくる
  })
})

describe('tiles', () => {
  it('緯度経度からタイルの番号を求める（福岡・ズーム14）', () => {
    // x = ⌊(130.385 + 180) / 360 × 2^14⌋ = ⌊14125.97⌋、
    // y = ⌊(1 − asinh(tan(33.585°)) / π) / 2 × 2^14⌋ = ⌊6567.7⌋
    assert.deepEqual(tileOf(33.585, 130.385, 14), { z: 14, x: 14125, y: 6567 })
  })

  it('ルートの点と周りのタイルを、重複なく集める', () => {
    const points = [{ lat: 33.585, lon: 130.385 }, { lat: 33.5851, lon: 130.3851 }] // 同じタイルの中
    assert.equal(tilesAlongTrack(points, 14, 1).length, 9) // 3 × 3
    assert.equal(tilesAlongTrack(points, 14, 0).length, 1)
  })

  it('URL のひな形に番号を入れる', () => {
    assert.equal(tileUrl('https://t/{z}/{x}/{y}.pbf', { z: 14, x: 1, y: 2 }), 'https://t/14/1/2.pbf')
  })
})
