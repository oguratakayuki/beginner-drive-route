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
 * - 車の目線のカメラの向きが、0° をまたぐときも近い方へ回ること（急に一回転しない）
 * - 交差点で止まる手順の選び方と、通り過ぎる瞬間の見つけ方（同じ交差点で2回止まらない）
 * - 曲がる方向の矢印が、交差点の手前から曲がった先までの道筋に沿うこと
 */
import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  approachBearing,
  arrowGeometry,
  buildTrack,
  durationOf,
  holdFlags,
  nextHold,
  timeAtDistance,
  lookBearing,
  nextGuide,
  pointAtDistance,
  positionAt,
  speedOf,
  stepDistances,
  turnToward,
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

describe('turnToward', () => {
  it('目標の向きへ、割合だけ近づく', () => {
    assert.equal(turnToward(0, 90, 0.5), 45)
  })

  it('0° をまたぐときは近い方へ回る（350° → 10° は +20°）', () => {
    assert.equal(Math.round(turnToward(350, 10, 0.5)), 0)
    assert.equal(Math.round(turnToward(10, 350, 0.5)), 0)
  })

  it('割合 1 なら目標の向きになる', () => {
    assert.equal(Math.round(turnToward(30, 200, 1)), 200)
  })
})

describe('pointAtDistance / lookBearing', () => {
  // 東へ 100m 進み、北へ曲がって 100m（L 字の道）
  const corner: DriveSegment[] = [
    residential,
    {
      geometry: {
        coordinates: [
          [130.385, 33.585],
          [130.385, 33.586],
        ],
      },
      properties: { highway: 'residential', length_m: 100 },
    },
  ]
  const track = buildTrack(corner)

  it('距離から道筋の上の点を求める（曲がった先も）', () => {
    const point = pointAtDistance(track, 150)
    assert.equal(point.lon, 130.385)
    assert.ok(Math.abs(point.lat - 33.5855) < 1e-9)
  })

  it('曲がり角の手前では、曲がる先の方へ向き始める', () => {
    const before = positionAt(track, 0) // 出発地（東向き）
    assert.equal(Math.round(lookBearing(track, before, 12)), 90) // まだ角は遠いので東
    const near = { ...before, lon: 130.38495, distance: 95 } // 角の 5m 手前
    const bearing = lookBearing(track, near, 12)
    assert.ok(bearing > 0 && bearing < 90, `北と東の間を向く: ${bearing}`)
  })

  it('到着地の先は、今の向きのまま', () => {
    const end = positionAt(track, 1e9)
    assert.equal(lookBearing(track, end, 12), end.bearing)
  })
})

describe('holdFlags / nextHold', () => {
  const steps = [
    { kind: 'start', caution_index: null },
    { kind: 'left_turn', caution_index: null }, // ただの左折
    { kind: 'straight', caution_index: 0 }, // 要注意の直進
    { kind: 'stop', caution_index: null }, // 立ち寄る場所
    { kind: 'arrive', caution_index: null },
  ]

  it('caution：要注意と立ち寄る場所だけで止まる（出発・到着では止まらない）', () => {
    assert.deepEqual(holdFlags(steps, 'caution'), [false, false, true, true, false])
  })

  it('turns：右左折も加える。none：どこでも止まらない', () => {
    assert.deepEqual(holdFlags(steps, 'turns'), [false, true, true, true, false])
    assert.deepEqual(holdFlags(steps, 'none'), [false, false, false, false, false])
  })

  const distances = [0, 100, 200, 300, 400]
  const flags = holdFlags(steps, 'caution')

  it('このフレームで通り過ぎる、止まる手順を見つける', () => {
    assert.equal(nextHold(distances, flags, 190, 205), 2)
    assert.equal(nextHold(distances, flags, 90, 105), -1) // ただの左折では止まらない
  })

  it('止まった位置（ちょうど 200m）から動き出しても、同じ交差点ではもう止まらない', () => {
    assert.equal(nextHold(distances, flags, 200, 210), -1)
  })
})

describe('timeAtDistance / approachBearing / arrowGeometry', () => {
  const track = buildTrack([residential, primary]) // 東へまっすぐ 300m

  it('距離から、その地点に着く時刻を求める（positionAt の逆）', () => {
    const time = timeAtDistance(track, 150)
    assert.equal(Math.round(positionAt(track, time).distance), 150)
  })

  it('交差点に入ってくる向き（東へ進む道なら 90°）', () => {
    assert.equal(Math.round(approachBearing(track, 150)), 90)
  })

  it('矢印の軸は道筋に沿い、先端の三角形は進む向きの先にある', () => {
    const { shaft, head } = arrowGeometry(track, 150)
    assert.ok(shaft.every(([, lat]) => Math.abs(lat - 33.585) < 1e-9)) // まっすぐの道なので緯度は同じ
    assert.equal(head.length, 4) // 三角形（最初の点に戻って閉じる）
    const tipLon = head[1][0]
    assert.ok(tipLon > shaft.at(-1)![0], '先端は軸の終わりより東')
  })
})
