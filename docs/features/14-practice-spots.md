# 14. 練習シーンの候補地

| 項目 | 内容 |
|---|---|
| ファイル | [`spots.py`](../../backend/src/saferoute/core/spots.py)（候補地の判定）, [`fetch.py`](../../backend/src/saferoute/infra/fetch.py)（Overpass API からの取得）, [`spot_store.py`](../../backend/src/saferoute/infra/spot_store.py)（DB への保存）, [`scripts/fetch_spots.py`](../../backend/scripts/fetch_spots.py), [`0003_create_practice_spots.py`](../../backend/migrations/versions/0003_create_practice_spots.py) |
| 入力 | Overpass API（OSM）の福岡県のコンビニと駐車場 |
| 出力 | DB の `practice_spots`（候補地の位置・名前・駐車場の面積・OSM のタグ） |
| 主なライブラリ | requests（Overpass API）, Shapely（`STRtree`・面積・距離）, pyproj（平面直角座標への変換） |

## 目的

「コンビニに駐車」「駐車場で方向転換」の練習に使える場所を集めます。
次の手順で、出発地・到着地の近くの候補を経由地としてルートに組み込みます（設計書 [step3 §6.3](../design/step3.md)）。

## 実行

```bash
cd backend
uv run python scripts/fetch_spots.py            # 保存した JSON があればそれを使う（約20秒）
uv run python scripts/fetch_spots.py --refresh  # Overpass API から取り直す（約40秒）
```

取得した JSON（6MB）は `backend/data/raw/osm/fukuoka_spots.json` に保存し、git には入れません。

```
fetch.download_spot_elements（通信）─▶ spots.find_spots（判定。通信も DB もない）─▶ spot_store.save_spots（DB）
```

判定を通信・DB から分けているので、候補の選び方は手で作った OSM の要素だけでテストできます（[Issue #3](https://github.com/oguratakayuki/beginner-drive-route/issues/3)）。

## 取得のしかた

道路グラフ（初回46分）と違い、**タグを絞って1回で問い合わせる**ので、県全域でも40秒ほどで返ってきます。
設計書の時点では「中央区だけでも3分以上応答がなかった」ので、市区町村ごとに分けることも考えていましたが、必要ありませんでした。

```
[out:json][timeout:300];
area["name"="福岡県"]["admin_level"="4"]->.pref;
nwr["shop"="convenience"](area.pref);
out center tags;        ← コンビニは位置だけ
nwr["amenity"="parking"](area.pref);
out geom tags;          ← 駐車場は形まで（面積と、コンビニとの距離を測る）
```

- Overpass は混雑すると「満員」（502 など）を返します。実際に1回断られたので、**待ち時間を倍にしながら5回まで**やり直します（指数バックオフ）。接続できない・応答がないときも同じようにやり直し、保存は一時ファイルに書き終えてから名前を変えます（[例外処理の方針](../error-handling.md)）。
- 信号のある交差点は、道路グラフのノードにすでに入っている（`highway=traffic_signals`、4,465か所）ので、取得し直しません。

## 候補の条件

| 種類 | 条件 | 件数 |
|---|---|---|
| `convenience`（駐車場のあるコンビニ） | コンビニから **30m 以内**に、使える駐車場の形があり、そのうち最も広いものが **100m² 以上** | **366** |
| `turnaround`（方向転換） | 使える駐車場で、面積 **1,000m² 以上** | **2,359** |

**使える駐車場**：`access` が private / no / permit（関係者だけ・許可制）でなく、`parking` が立体・地下・屋上・路上・車庫でないもの。

### 駐車場を確認できたコンビニだけにする理由

| | 件数 |
|---|---|
| 福岡県の OSM のコンビニ | 1,676 |
| 駐車場の形が 20m 以内 | 325（19%） |
| 30m 以内 | 383（23%） |
| 30m 以内で、駐車場が 100m² 以上（採用） | 366（22%） |
| 60m 以内 | 589（35%） |

実際には郊外のコンビニのほとんどに駐車場がありますが、**OSM に駐車場が登録されていない**ので確かめられません。
確かめられないものを経由地に選ぶと「行ってみたら駐車場がなかった」になりうるので、練習の案内としては確かなものだけを使います。
そのぶん候補は福岡市に偏ります（366件中209件）。

駐車場が 100m²（3〜4台分）未満のコンビニ17件は除いています。2台分ほどの駐車場では、空いている枠を選んで止める練習にならないためです。30m 以内に駐車場が複数あるときは、いちばん広いものを店の駐車場とみなします（手順12で、いちばん近い 63m² の駐車場が選ばれた例があったため変更）。

### 面積はメートルに直してから測る

緯度経度のまま面積を測ると「度²」という意味のない単位になります。
**平面直角座標系 II 系**（九州北部用の地図の投影法。EPSG:6670、単位 m）に変換してから測っています。

```python
_TO_METERS = Transformer.from_crs("EPSG:4326", "EPSG:6670", always_xy=True)

def to_meters(geometry):
    return shapely.transform(geometry, _TO_METERS.transform, interleaved=False)
```

### コンビニの近くの駐車場を素早く探す（STRtree）

```python
tree = STRtree(polygons)                       # 駐車場 9,000件の空間インデックス
nearby = tree.query(point.buffer(30), predicate="intersects")   # 店から 30m の円と重なるもの
```

`STRtree` は PostGIS の GiST と同じ役割の空間インデックスで、全件と比べずに近くの図形だけを取り出せます。

## 分布

| 地域（おおよその範囲） | コンビニ | 方向転換 |
|---|---|---|
| 福岡市 | 209 | 752 |
| 北九州 | 58 | 478 |
| 筑後（南部） | 44 | 422 |
| その他 | 55 | 707 |

- 候補地のほぼすべてが、最寄りの交差点から 200m 以内にあります（超えるのはコンビニ1件、駐車場114件）。経由地にするときは最寄りの交差点に寄ります。
- 方向転換の駐車場は 2,231件に名前がありません（OSM で名前のない駐車場が多い）。画面では「駐車場（約◯m²）」のように表示する予定です。

## 限界

- OSM の登録は網羅的ではありません（駐車場の登録漏れ、閉店したコンビニ）。画面にその旨を書きます。
- 店の利用者用の駐車場（`access=customers`）も方向転換の候補に入ります。練習で使うときは、空いている時間帯にする・店を利用するなどの配慮が要ります。
- タグのない駐車場は「使える」とみなしているので、実際には工場の構内などが混ざる可能性があります。

## テスト

[`test_spots.py`](../../backend/tests/test_spots.py)（13件）、[`test_spot_store.py`](../../backend/tests/test_spot_store.py)（保存の1件）：

| テスト | 担保すること |
|---|---|
| 使える駐車場の判定（6通り） | 関係者だけ・立体・路上を除く。タグがなければ使える |
| 40m 四方の面積が約1,600m² | メートルに直してから測っている |
| 点だけの駐車場は形にしない | 面積を測れないものを候補にしない |
| 中心のない way は点の平均 | 位置が欠けない |
| コンビニは 30m 以内の駐車場が必要 | 10m 先の駐車場 → 候補、60m 先 → 候補にしない |
| 30m 以内でいちばん広い駐車場を使い、100m² 未満は除く | 狭すぎる駐車場に案内しない |
| 関係者だけの駐車場しかないコンビニは除く | 入れない駐車場に案内しない |
| 方向転換は 1,000m² 以上・立体を除く | 狭い・立体の駐車場を候補にしない |
| 保存し直すと前回の分が消える（DB） | 取得し直したあとに古い候補が残らない |
