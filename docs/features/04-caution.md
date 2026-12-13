# 4. 要注意ポイント

| 項目 | 内容 |
|---|---|
| ファイル | [`caution.py`](../../backend/src/saferoute/core/caution.py)（判定ルール）, [`roads.py`](../../backend/src/saferoute/core/roads.py)（角度・大きな道路・合流の判定）, [`geo.py`](../../backend/src/saferoute/core/geo.py) |
| 入力 | リスク付きグラフ、`Route`（[3](03-routing.md) の出力） |
| 出力 | `Caution` のリスト（地点・曲がる角度・種別・説明文） |
| 主なライブラリ | OSMnx（`calculate_bearing`）, NetworkX, Shapely |

## 目的

ルートを決めた後に、ルート上で**初心者が特に注意すべき地点**を抜き出します。
日本は左側通行なので、対向車線を横切る**右折**を特に重視します。

## 判定する5種類

| 種別 | 判定条件 | 根拠 |
|---|---|---|
| `sharp_turn`（鋭角カーブ） | 曲がる角度の絶対値 ≥ 120° | ハンドル操作が大きく、見通しも悪い |
| `right_turn_major`（右折） | 右へ 45° 以上、交差点（接続道路数 ≥ 3）、かつ接続道路に**大きな道路**がある | 対向車の切れ目を判断する必要がある |
| `merge_to_major`（合流） | 大きな道路へ入る（大きな道路どうしでも、種別の格が上がる場合を含む） | 流れの速い道への合流 |
| `complex_junction`（複雑な交差点） | 接続道路数 ≥ 5 | 五差路以上は進行方向の判断が難しい |
| `accident_hotspot`（事故多発） | 交差点の事故スコア ≥ 0.5（7年で3件以上）。**直進でも出す** | 過去に事故が多い（[機能13](13-accident-risk.md)） |

**大きな道路** ＝ `highway` が secondary 以上、**または片側2車線以上**

## 処理の流れ

```
find_cautions(graph, route)
  └─ ルート上の隣り合う2区間（進入, 退出）を順に取り出す
       ├─ approach_bearing()   … 進入区間の「交差点直前の線分」の方位
       ├─ departure_bearing()  … 退出区間の「交差点直後の線分」の方位
       ├─ turn_angle()         … 方位の差を −180〜+180° に（+が右折）
       ├─ _major_road_at()     … その交差点につながる最も大きい道路
       └─ judge()              … 4種類の判定 → 当てはまれば Caution を追加
```

## 主要なコード

### 曲がる角度

```python
def turn_angle(bearing_in: float, bearing_out: float) -> float:
    return (bearing_out - bearing_in + 540) % 360 - 180
```

方位（北=0°、時計回り）の差を、剰余で −180〜+180 に正規化します。
単純に引くと 350° → 10° が −340° になってしまうためです（[数学的な処理 §6](../05-math.md)）。

### 方位は「交差点の直前・直後の線分」から求める

```python
def approach_bearing(graph, u, v, key) -> float:
    coords = edge_coords(graph, u, v, key)
    return _bearing(coords[-2], coords[-1])   # 最後の線分

def departure_bearing(graph, u, v, key) -> float:
    coords = edge_coords(graph, u, v, key)
    return _bearing(coords[0], coords[1])     # 最初の線分
```

```
カーブした道で、区間の始点→終点を結ぶと…

   始点 ─────┐
             │ ← 実際に交差点へ入る向き（南）
             ▼
             ● 交差点

   始点→交差点を直線で結ぶと「南東」になり、角度がずれる
```

区間の形（`geometry`）は `geo.py` の `edge_coords()` で取り出します。OSMnx の `geometry` は始点側から終点側の順に並んでいます（実データ 2,802件で確認）。

### 判定ルール

```python
@dataclass(frozen=True)
class JunctionContext:
    angle: float          # 曲がる角度（+ が右折）
    in_road: Road         # 進入する道路
    out_road: Road        # 退出する道路
    major_road: Road      # 交差点につながる最も大きい道路
    street_count: int     # 交差点につながる道路の数

def judge(ctx: JunctionContext) -> list[tuple[str, str]]:
    found = []
    is_junction = ctx.street_count >= 3

    if abs(ctx.angle) >= SHARP_TURN_DEG:
        found.append(("sharp_turn", ...))
    if is_junction and ctx.angle >= TURN_MIN_DEG and is_major(ctx.major_road):
        found.append(("right_turn_major", ...))
    if is_major(ctx.out_road) and (not is_major(ctx.in_road) or out_rank > in_rank):
        found.append(("merge_to_major", ...))
    if ctx.street_count >= COMPLEX_JUNCTION_STREETS:
        found.append(("complex_junction", ...))
    return found
```

`judge()` は**グラフを受け取らない純粋関数**です。判定に必要な情報を `JunctionContext` にまとめて渡すので、テストでは辞書を少し変えるだけで条件を1つずつ確かめられます。

### 大きな道路の判定と説明文

```python
def is_major(road: Road) -> bool:
    return (
        road_rank(road.get("highway")) >= MAJOR_RANK          # secondary 以上
        or lanes_per_direction(road) >= MAJOR_LANES_PER_DIRECTION  # 片側2車線以上
    )

def describe_road(road: Road) -> str:
    # 名前があれば '明治通り（片側3車線）'、なければ '主な市道（tertiary・片側2車線）'
```

## 実データでの結果（α=2）

```
   -42° 合流：城南線（片側2車線）に入ります
   -65° 合流：主要地方道（primary・片側2車線）に入ります / 5方向に分かれる交差点
     0° 5方向に分かれる交差点
    86° 右折：主な市道（tertiary・片側2車線）の交差点
    91° 右折：明治通り（片側2車線）の交差点 / 合流：明治通り（片側2車線）に入ります
```

geojson.io で地図に重ね、実際の交差点の位置と一致することを確認しました。

## 設計判断

- **大きな道路の定義を変えた経緯**：最初は「secondary 以上」だけで判定したところ、右折が1件も検出されなかった。福岡市中央区の OSM では明治通り（片側2〜4車線）や城南線（片側2車線）が `tertiary` に分類されていたため、車線数も条件に加えた → [設計書 §4.3](../design/step1.md)
- **合流の誤判定を防ぐ**：同じ道路で車線数だけ増える地点を合流と判定しないよう、車線数の増加は合流の条件に使わない
- **1地点に複数の種別**：右折と合流が同じ交差点で重なることがあるので、`kinds` / `messages` をリストにした
- **道路の判定を roads.py に分けた**：角度の計算・大きな道路・合流の判定は、練習できる動作（[機能16](16-practice-skills.md)）とも共通なので、`caution.py` から `roads.py` に移した（[Issue #11](https://github.com/oguratakayuki/beginner-drive-route/issues/11)）。`caution.py` には要注意ポイントの判定ルール（`judge`）と、ルート全体への適用（`find_cautions`）だけが残る
- **MVP の割り切り**：要注意ポイントは、ルートを決めた**後**に抽出・表示するだけ。右折を避けるルート探索は拡張課題

## テスト

| ファイル | 件数 | 内容 |
|---|---|---|
| `tests/test_caution.py` | 14 | 4種類と事故多発の判定（当てはまる/当てはまらない）、十字路グラフでの全体動作 |
| `tests/test_roads.py` | 31 | 角度計算（0° をまたぐ場合など）、カーブした道の方位、道路のランク、大きな道路の判定、説明文、合流の判定（タグ読み取りのテストも同じファイル） |
