# 15. 経由地の選択（練習シーン）

| 項目 | 内容 |
|---|---|
| ファイル | [`waypoints.py`](../../backend/src/saferoute/core/waypoints.py)（計算）, [`spot_store.py`](../../backend/src/saferoute/infra/spot_store.py)（DB から候補を読む）, [`routing.py`](../../backend/src/saferoute/core/routing.py)（`cost_function`, `route_from_nodes`）, [`scripts/try_waypoints.py`](../../backend/scripts/try_waypoints.py) |
| 入力 | 出発地・到着地、練習したいシーン（コンビニに駐車・駐車場で方向転換）、α、DB の `practice_spots`（[機能14](14-practice-spots.md)） |
| 出力 | `StopPlan`（経由地を通るルート `WaypointRoute` と、寄れなかったシーン）。どのシーンにも寄れなければルートは `None` |
| 主なライブラリ | NetworkX（`single_source_dijkstra_path_length`、`reverse`）, itertools（`product`, `permutations`）, PostGIS |

## 目的

「コンビニに駐車」「駐車場で方向転換」を練習できる場所を、**寄り道ができるだけ小さくなるように**ルートに組み込みます。
画面で「練習したいこと」にチェックを入れると、API に `scenes` を付けて呼び、経由地を通るルートを表示します（下の「API と画面」）。

## 手順

```
① DbCandidateFinder.find（spot_store.py）：シーンごとに、DB から候補を K=5 件
     直線距離 d(O,P) + d(P,D) が小さい順（PostGIS）
     pick_candidates（waypoints.py）：同じ交差点に寄る候補・交差点から 200m 超の候補は除く
② plan_stops：候補がないシーンを先に除き、残りのシーン全部に寄れるかを choose_waypoints で試す
     全部には寄れなければ、1つずつ試してコスト最小のシーンだけに寄る
③ choose_waypoints
     予算 = max(経由地なしのコスト × 2, 経由地なしのコスト + 3km)
     出発地から1回、到着地から逆向きに1回探索 → 全候補の O→P、P→D のコストが分かる
     寄り道だけで予算を超える候補を外す
     シーンが2つなら、候補どうし（P→Q）も探索
④ best_order：各シーンから1つずつ × 立ち寄る順番 をすべて試し、総コスト最小を選ぶ
     シーン2つ・K=5 なら 5 × 5 × 2通り = 50通り
⑤ 選んだ順に区間ごとの経路をつなぎ、route_from_nodes で集計する
```

## 計算と DB の分け方

`waypoints.py` は SQL を持たず、DB を知りません。候補を集める処理は「`find(シーン, 出発地, 到着地)` を持つもの」という約束（`CandidateFinder`、`typing.Protocol`）だけを決めておき、本物は `spot_store.py` の `DbCandidateFinder` が担当します（Repository パターン）。

```mermaid
flowchart LR
    api["api.py"] -->|DbCandidateFinder を渡す| service["service.plan_route"]
    service -->|"finder.find(シーン, …)"| store["spot_store.py<br/>DbCandidateFinder（SQL）"]
    store -->|候補地を交差点に対応づける| pick["waypoints.pick_candidates"]
    service -->|シーンごとの候補| plan["waypoints.plan_stops<br/>（純粋な計算）"]
    test["テスト"] -.->|偽物の finder を渡す| service
```

- `Protocol` は継承を必要としません。同じ名前・引数の `find` を持っていれば、`CandidateFinder` として渡せます（Ruby のダックタイピングに型チェックが付いたもの）。
- 候補地を交差点に対応づける処理（`pick_candidates`）と、どのシーンにどう寄るかの判断（`plan_stops`）は DB を使わない計算なので、`waypoints.py` に置き、DB なしでテストします。
- service（`plan_route`）は、候補を集めて（DB）、`plan_stops` に渡す（計算）という順番だけを持ちます。

## 速くするための工夫

区間（O→P、P→Q、Q→D）ごとに探索すると、50通り × 3区間で150回の探索になります。そこで、1つの始点から届く全ノードまでのコストを一度に求めるダイクストラ法（`single_source_dijkstra_path_length`）を使います。

| コスト | 求め方 | 探索の回数 |
|---|---|---|
| O → 全候補 | 出発地から1回 | 1 |
| 全候補 → D | **矢印を逆向きにしたグラフ**で、到着地から1回 | 1 |
| 候補 → 候補 | 各候補から（シーンが2つ以上のときだけ） | 候補の数 |

```python
from_origin = _reachable(graph, origin, budget, weight)
# graph.reverse(copy=False)：コピーを作らず「逆向きに見せる」ビュー
to_destination = _reachable(graph.reverse(copy=False), destination, budget, weight)
```

- 逆向きのグラフで D から探索すると、「各ノード → D」の最小コストがまとめて求まります（矢印を逆にたどることは、元のグラフで D に向かうことと同じ）。
- 探索は予算までで打ち切ります（`cutoff`）。予算を超える区間は、どうせ採用されないためです。
- この工夫で、短い区間の計算時間は 2〜3分の1 になりました（大橋→西新、シーン2つ：2.11秒 → 1.40秒）。

## 結果（scripts/try_waypoints.py、α=2）

| 区間 | 経由地なし | コンビニ | 方向転換 | 両方 | 時間（両方） |
|---|---|---|---|---|---|
| 六本松→天神 | 3.28km | 3.28km | 3.40km | 3.40km | 0.37秒 |
| 博多駅→天神 | 3.12km | 3.12km | 3.12km | 3.31km | 0.52秒 |
| 大橋→西新 | 8.64km | 8.64km | 8.64km | 8.64km | 1.40秒 |
| 小倉駅→戸畑駅 | 6.79km | 6.82km | 6.79km | 6.82km | 0.79秒 |
| 久留米駅→西鉄久留米 | 1.49km | 2.47km | 1.50km | 2.51km | 0.13秒 |
| 天神→小倉駅（約70km） | 71.67km | 69.91km | 69.70km | 69.91km | **10.40秒** |

- 多くの区間で、**もともとのルートの上か、すぐそば**に候補がありました（距離がほとんど増えない）。
- 長距離で、経由地ありの方が距離が短くなることがあります。ルートは距離ではなくコスト（距離 × リスク）が最小のものなので、経由地に引っ張られて「少し危ないが短い道」を通ることがあるためです。
- **長距離は遅い**：県全域の探索は1回約0.8秒で、シーン2つでは候補どうしの探索が10回要ります。画面に組み込むときに、計算中の表示を出すか、候補どうしの探索を減らす工夫（候補数を減らす、別の高速なライブラリを使う）を検討します。

## API と画面（手順12）

```
GET /api/route?from=…&to=…&alpha=2&scenes=convenience,turnaround
```

| 項目 | 内容 |
|---|---|
| `scenes` | 練習シーン（カンマ区切り）。省略すると経由地なし。知らないシーンは 400 |
| レスポンス | 今までの route / baseline / cautions に、**`waypoints`**（立ち寄る順の Point）を追加 |
| `waypoints.metadata.unavailable` | 寄れなかったシーン（候補がない・遠回りの予算を超える） |
| DB に接続できない | 503「練習シーンの候補地を読み込めませんでした」（シーンを指定したときだけ DB を使う） |

```json
{ "type": "Feature", "geometry": { "type": "Point", "coordinates": [130.379, 33.578] },
  "properties": { "layer": "waypoint", "order": 1, "scene": "turnaround", "name": null, "area_m2": 1092 } }
```

- `route` は経由地を通るルート、`baseline`（比較用の最短経路）は**経由地なし**のままです。概要の表で、寄り道の分の距離が分かります。
- **全部のシーンには寄れないとき**は、1つずつ試して、寄れるもののうちコストが最小のシーンだけに寄ります。片方が無理なせいで、もう片方まで諦めないためです（`plan_stops`）。
- service は DB を知らないように、候補を集めるもの（`CandidateFinder`）を引数 `finder` で受け取ります。API では DB 版（`DbCandidateFinder`）を渡し、テストでは手で作った候補を返す偽物を渡します（依存性の注入）。API は `yield` を使う依存（`get_candidate_finder`）で Session を開き、リクエストの終わりに閉じます。

| 画面 | 表示 |
|---|---|
| サイドパネル「練習したいこと」 | チェックボックス（コンビニに駐車・駐車場で方向転換） |
| サイドパネル「立ち寄る場所」 | 立ち寄る順の一覧。寄れなかったシーンは「寄り道の小さい候補が見つかりませんでした」 |
| 地図 | 立ち寄る順の番号を緑の四角で表示。クリックでシーン・名前・駐車場の広さ |

名前のない駐車場（OSM では大半）は「駐車場（約1,092m²）」のように広さで呼びます。

## 経由地の表し方と限界

- 経由地は**候補地の最寄りの交差点**で表します。車道のネットワーク（OSMnx の `drive`）には駐車場の中の通路がないためです（設計書 §6.5）。
- 候補地がもともとの道の上にあれば、ルートは変わらず「途中で寄る」ことになります。枝道の先にあれば、行って戻るルートになります（テストの `[1, 2, 4, 2, 3]`）。

## テスト

[`test_waypoints.py`](../../backend/tests/test_waypoints.py)（11件）、[`test_spot_store.py`](../../backend/tests/test_spot_store.py)（1件）、`test_service.py`・`test_api.py`（練習シーン 6件）：

| テスト | 担保すること |
|---|---|
| 組み合わせ × 順番をすべて試す | 4通りの中から総コスト最小（0→2→4→9）を選ぶ |
| どれも届かなければ None | 無限大のコストを採用しない |
| 寄り道の小さい候補を選ぶ | 往復100m の枝を選び、行って戻るルート `[1, 2, 4, 2, 3]` になる |
| 道の上の候補なら距離が増えない | 余計な遠回りをしない |
| シーン2つ | 両方を通る |
| 予算を超える寄り道はしない | 往復10km の枝には寄らない |
| 候補地を交差点に対応づける | 同じ交差点の重複と道路から遠い候補を除く。limit 件で打ち切る（DB なし） |
| plan_stops：両方は無理なら寄れる方だけ | 片方のせいで、もう片方まで諦めない |
| plan_stops：候補がないシーン | 先に unavailable にし、ほかのシーンには寄る |
| plan_stops：どれにも寄れない | ルートは None、全シーンが unavailable |
| 候補の集め方（DB） | SQL が寄り道の小さい順に並べ、交差点への対応づけまでつながる |
| service：経由地を通る・比較用は経由地なし | 寄り道の分を比べられる |
| service：候補がないシーンは unavailable | 郊外でもルート自体は出る |
| service：両方は無理なら寄れる方だけ | 片方のせいで、もう片方まで諦めない |
| service・API：知らないシーンは 400 | 入力の誤りを日本語で返す |
| API：scenes を指定すると waypoints が入る | 候補を集めるもの（`find`）が呼ばれ、frontend の型どおりの properties になる |
