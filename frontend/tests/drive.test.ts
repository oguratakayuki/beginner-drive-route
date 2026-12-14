/**
 * 走行のデモの計算（src/drive.ts）のテスト。`npm test` で実行する。
 *
 * Node 標準のテストランナー（node:test）を使う。Node 24 は TypeScript の型をそのまま取り除いて
 * 実行できるので、テスト用のライブラリ（Vitest など）を足さずに済む。
 * describe / it / assert の形は RSpec（describe / it / expect）と同じ考え方。
 *
 * [このファイルが担保すること]
 * - 道筋の距離が、backend の区間の長さ（length_m）の合計と一致すること（案内の距離とずれない）
 * - 時間が、道路の種別ごとの速さで決まること（細い道ではゆっくり、幹線では速く進む）
 * - 経過時間から、2点の間の位置と向きが正しく出ること。範囲の外では出発地・到着地に止まること
 * - 次の案内が「今の距離より先にある最初の手順」になり、到着後は「到着」の残り 0 になること
 */
import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  buildTrack,
  durationOf,
  nextGuide,
  positionAt,
  speedOf,
  stepDistances,
  type DriveSegment,
} from '../src/drive.ts'

// 東西に 0.001度（約93m）ずつ。length_m はわざと 100m にして、座標の長さではなく length_m が使われることを確かめる
const residential: DriveSegment = {
  geometry: {
    coordinates: [
      [130.384, 33.585],
      [130.385, 33.585],
    ],
  },
  properties: { highway: 'residential', length_m: 100 },
}
// 続きの区間（幹線）。途中に点が1つあり、2つの部分の長さは 1:3
const primary: DriveSegment = {
  geometry: {
    coordinates: [
      [130.385, 33.585],
      [130.3855, 33.585],
      [130.387, 33.585],
    ],
  },
  properties: { highway: 'primary', length_m: 200 },
}

describe('speedOf', () => {
  it('道路の種別ごとの速さ（m/秒）になる。知らない種別・複数のときの扱い', () => {
    assert.equal(speedOf('primary'), (50 * 1000) / 3600)
    assert.equal(speedOf('primary,secondary'), speedOf('primary')) // 最初の種別を使う
    assert.equal(speedOf('residential'), (30 * 1000) / 3600) // 書いていない種別は 30km/h
    assert.equal(speedOf(null), (30 * 1000) / 3600)
  })
})

describe('buildTrack', () => {
  const track = buildTrack([residential, primary])

  it('区間のつなぎ目の点を重ねずに、1本の道筋にする', () => {
    assert.equal(track.length, 4) // 2点 + 3点 - つなぎ目1点
  })

  it('距離は length_m の合計になり、区間の中は座標の長さの比で割り振る', () => {
    assert.deepEqual(
      track.map((p) => Math.round(p.distance)),
      [0, 100, 150, 300], // 2つ目の区間 200m を 1:3 に分ける
    )
  })

  it('時間は区間の速さで決まる（生活道路 30km/h、幹線 50km/h）', () => {
    assert.equal(Math.round(durationOf(track)), Math.round(100 / speedOf(null) + 200 / speedOf('primary')))
  })
})

describe('positionAt', () => {
  const track = buildTrack([residential])
  const half = durationOf(track) / 2

  it('2点の間の位置を、時間の比で求める', () => {
    const position = positionAt(track, half)
    assert.ok(Math.abs(position.lon - 130.3845) < 1e-9)
    assert.equal(Math.round(position.distance), 50)
  })

  it('東へ進むときの向きは 90°', () => {
    assert.equal(Math.round(positionAt(track, half).bearing), 90)
  })

  it('始まる前は出発地、終わった後は到着地に止まる', () => {
    assert.equal(positionAt(track, -1).lon, 130.384)
    assert.equal(positionAt(track, durationOf(track) + 10).lon, 130.385)
  })
})

describe('nextGuide', () => {
  // 出発(0) → 120m 先で右折 → さらに 80m 先で到着
  const distances = stepDistances([{ distance_m: 0 }, { distance_m: 120 }, { distance_m: 80 }])

  it('手順の距離を足し合わせて、出発からの距離にする', () => {
    assert.deepEqual(distances, [0, 120, 200])
  })

  it('出発した直後は、最初の曲がる手順が次の案内になる', () => {
    assert.deepEqual(nextGuide(distances, 0), { index: 1, remaining: 120 })
  })

  it('手順を通り過ぎると、その次の手順に切り替わる', () => {
    assert.deepEqual(nextGuide(distances, 150), { index: 2, remaining: 50 })
  })

  it('到着したら、最後の手順（到着）を残り 0 で返す', () => {
    assert.deepEqual(nextGuide(distances, 200), { index: 2, remaining: 0 })
  })
})
