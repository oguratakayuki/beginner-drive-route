# 12. 事故の道路への割り当て

| 項目 | 内容 |
|---|---|
| ファイル | [`road_store.py`](../../backend/src/saferoute/infra/road_store.py), [`scripts/assign_accidents.py`](../../backend/scripts/assign_accidents.py), [`0002_create_roads_and_assignments.py`](../../backend/migrations/versions/0002_create_roads_and_assignments.py) |
| 入力 | 道路グラフ（機能1）、DB の `accidents`（機能11） |
| 出力 | DB の `road_nodes`・`road_edges`（道路の写し）と `accident_assignments`（事故1件 → 交差点か道路区間） |
| 主なライブラリ | PostGIS（最近傍検索 `<->`、`ST_Distance`）、SQLAlchemy |

## 目的

事故の地点を、ルート探索のグラフの**交差点（ノード）か道路区間（エッジ）**に結び付けます。
次の手順で「交差点・区間ごとの事故件数」を数え、リスクのスコアに反映するための準備です（設計書 [step3 §5.2](../design/step3.md)）。

## 実行

```bash
cd backend
uv run python scripts/assign_accidents.py                  # 道路が空なら登録してから割り当て（約40秒）
uv run python scripts/assign_accidents.py --reload-roads   # 道路データを取得し直したとき
```

## 処理の流れ

```
load_roads()         … グラフの写しを DB に登録（約28秒）
  road_nodes  245,061 か所（交差点・行き止まり）
  road_edges  350,856 本（対面通行の往復2本を1本にまとめた数。有向エッジは 684,162本）
      ↓
assign_accidents()   … 最寄りを探して割り当て（約12秒）
  ① 交差点・交差点付近の事故 → 最寄りの交差点（上限以内のとき）
  ② まだ割り当てていない事故 → 最寄りの道路区間（30m 以内のとき）
```

## 割り当てのルール

まず全件を最寄りに割り当てて距離の分布を見てから、次のように決めました。

| 道路形状（コード表） | 割り当て先 | 距離の上限 | 決めた理由 |
|---|---|---|---|
| 交差点（01）、環状交差点（31） | 交差点 | **30m** | 交差点の事故の 96.6% が入る |
| 交差点付近（07）、環状交差点付近（37） | 交差点 | **60m** | 定義が「交差点の**側端**から30m以内」なので、交差点の中心からはその分遠い（96.5% が入る） |
| 上の上限を超えたもの | 道路区間 | 30m | 下を参照 |
| 単路・カーブ・トンネル・橋・踏切 | 道路区間 | **30m** | 単路の事故の 99% が 27m 以内 |
| 一般交通の場所（00） | **割り当てない** | — | 駐車場・空き地などで、道路の危険度とは別のもの |

**交差点の事故なのに交差点が遠い**ものが 1,863件ありました。調べると、その 94% は道路区間から30m 以内（中央値 約3m）でした。
車道のネットワーク（OSMnx の `drive`）に入っていない細い道や、駐車場の出入口との交差点で起きた事故だと考え、道路区間に割り当てています。

## 結果（2026-12-12）

| | 件数 |
|---|---|
| 交差点に割り当て | **75,700** |
| 道路区間に割り当て | **58,356** |
| 割り当てなし | 10,312（一般交通の場所 9,652、道路から30m 超 660） |
| 計 | 144,368 |

| 割り当て先・道路形状 | 件数 | 距離の中央値 | 95% |
|---|---|---|---|
| 交差点・交差点 | 52,632 | 5.5m | 18.2m |
| 交差点・交差点付近 | 23,060 | 20.4m | 46.7m |
| 区間・単路その他 | 53,456 | 2.4m | 9.5m |
| 区間・カーブ | 1,987 | 1.9m | 8.0m |
| 区間・交差点（交差点が遠かったもの） | 1,757 | 3.1m | 21.8m |

- 事故が1件以上ある交差点は 29,553か所（全体の12%）、道路区間は 27,101本（8%）。**ほとんどの場所は0件**です。
- 最も多い交差点は7年で40件（六本松付近、博多駅東付近、渡辺通付近）。
- 件数が少ない場所が大部分なので、次の手順で平滑化（経験ベイズ）してからスコアにします（[設計書 §5.3](../design/step3.md)）。

## 主要なコード

### 対面通行を1本にまとめる（undirected_edges）

事故の平滑化（[機能13](13-accident-risk.md)）でも同じまとめ方を使うので、DB を使わない `roads.py` に置いています。

```python
for u, v, key, data in graph.edges(keys=True, data=True):
    if u > v and graph.has_edge(v, u, key):
        continue   # 逆向きがあるものは u < v の側だけ残す
    yield u, v, key, data
```

グラフでは対面通行の道路が u→v と v→u の2本ですが、事故の割り当てでは向きを区別しません。
両方を登録すると、同じ形の線が重なり、どちらに割り当たるかが偶然で決まってしまうため、1本にまとめます。
スコアに反映するときは、両方向のエッジに同じ件数を使います。

### 最寄りを探す SQL

```sql
INSERT INTO accident_assignments (accident_id, target, node_id, distance_m)
SELECT a.id, 'node', nearest.id, nearest.distance_m
FROM accidents a
JOIN (VALUES ('01', 30.0), ('31', 30.0), ('07', 60.0), ('37', 60.0)) AS limits(road_shape, max_m)
  ON limits.road_shape = a.road_shape
CROSS JOIN LATERAL (
    SELECT c.id, ST_Distance(c.geom::geography, a.geom::geography) AS distance_m
    FROM (SELECT id, geom FROM road_nodes ORDER BY geom <-> a.geom LIMIT 5) c
    ORDER BY distance_m
    LIMIT 1
) nearest
WHERE nearest.distance_m <= limits.max_m
```

| 書き方 | 意味 |
|---|---|
| `CROSS JOIN LATERAL (...)` | 事故1件ごとに、かっこの中を実行する（Ruby の `accidents.map { \|a\| 最寄り(a) }`） |
| `ORDER BY geom <-> a.geom LIMIT 5` | PostGIS の最近傍検索。空間インデックス（GiST）を使うので、24万か所から一瞬で探せる |
| `::geography` | 緯度経度を「地球上の位置」として扱い、距離をメートルで測る |
| `JOIN (VALUES ...)` | 道路形状ごとの上限を、その場で小さな表にして結び付ける |

- `<->` は「度」での距離です。福岡の緯度では経度1度 ≈ 93km、緯度1度 ≈ 111km と縮尺が違うので、**近い候補を5つ取ってから、メートルで測り直して**最寄りを決めています。
- 道路区間（②）も同じ形で、`road_edges` から探します。①で割り当てた事故は `NOT EXISTS` で除きます。

## テスト

[`test_road_store.py`](../../backend/tests/test_road_store.py)（5件）：

| テスト | 担保すること |
|---|---|
| 対面通行を1本にまとめ、一方通行は残す | 小さな十字路（有向エッジ9本）が5本になる |
| geometry がない区間は両端を結ぶ | 県全域で約30万本ある「まっすぐな区間」も登録できる |
| geometry がある区間はその形 | 曲がった道の形を崩さない |
| ルールどおりに振り分ける（DB） | 交差点・近い／交差点・遠い／交差点付近／単路／駐車場など／道路から遠い の6件 |
| 道路を登録し直すと割り当てが消える（DB） | 古い交差点の ID を指す割り当てが残らない |
