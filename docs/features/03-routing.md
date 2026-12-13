# 3. ルート探索

| 項目 | 内容 |
|---|---|
| ファイル | [`routing.py`](../../backend/src/saferoute/core/routing.py), [`scripts/compare_alpha.py`](../../backend/scripts/compare_alpha.py) |
| 入力 | リスク付きグラフ（[2](02-scoring.md) の出力）、出発地・目的地の緯度経度、α |
| 出力 | `Route`（通るノードとエッジの列、距離・平均リスク・高リスク区間の距離） |
| 主なライブラリ | NetworkX（`shortest_path`）, OSMnx（`great_circle`）, NumPy |

## 目的

「距離が短い」ことと「危ない道を避ける」ことのバランスを取ったルートを探します。

## 計算式

$$
\text{cost}(e) = \ell_e \, (1 + \alpha \, r_e) + \alpha \, p_e
$$

- $\ell_e$：区間の長さ（m）、$r_e$：リスク（0〜1）、$\alpha$：リスク回避度
- $p_e$：行き先の交差点の負担（m）。事故の多い交差点ほど大きい（最大 100m。[機能13](13-accident-risk.md)）
- α は「risk=1 の道を何倍の距離に感じるか」を決めます。α=2 なら幹線道路 100m を 300m 相当とみなします。
- α=0 にすると普通の最短経路になるので、比較の基準（ベースライン）に使えます。
- 距離とリスクを同じ単位（メートル）で比べられるので、「何 m の遠回りなら許容するか」と直感的に説明できます。

数学的な意味（多目的最適化・パレートフロンティア・ダイクストラ法）は [数学的な処理 §2〜3](../05-math.md) を参照してください。

## 処理の流れ

```
NodeIndex.nearest(lat, lon)     … 指定した座標に一番近い交差点と、その距離を探す
    ↓
find_route(origin, dest, α)
    ├─ nx.shortest_path(weight=関数)   … ダイクストラ法（NetworkX）
    │     └─ エッジを調べるたびに weight() を呼ぶ → edge_cost()
    ├─ 区間ごとに、通った道（並行する道のうち最小コスト）を特定
    └─ 距離・平均リスク・高リスク区間の距離を集計 → Route
```

## 主要なコード

`find_route` は、重み関数を作る `cost_function(α)` と、ノードの列から Route を作る `route_from_nodes` の組み合わせです。経由地の選択（[機能15](15-waypoints.md)）でも、同じコストで探索し、区間をつないだノードの列を集計するために使います。

### 最寄りの交差点

```python
class NodeIndex:
    def __init__(self, graph):
        self._node_ids = list(graph.nodes)
        self._lats = np.array([graph.nodes[n]["y"] for n in self._node_ids])
        self._lons = np.array([graph.nodes[n]["x"] for n in self._node_ids])

    def nearest(self, lat, lon) -> NearestNode:
        distances = ox.distance.great_circle(lat, lon, self._lats, self._lons)
        i = int(np.argmin(distances))
        return NearestNode(node=self._node_ids[i], distance_m=float(distances[i]))

def nearest_node(graph, lat, lon) -> int:   # 1回だけ探すとき用
    return NodeIndex(graph).nearest(lat, lon).node
```

OSMnx の `nearest_nodes` は、緯度経度のグラフだと scikit-learn を必要とします。
そこで、全ノードとの距離を NumPy でまとめて計算し、最小を選んでいます。

| | 中央区（1,706ノード） | 県全域（245,061ノード） |
|---|---|---|
| 配列を作る（Python のループ） | ほぼ0 | 約0.3秒 |
| 距離の計算と最小値（NumPy） | ほぼ0 | 約5ms |

県全域では配列を作る方が重いので、`NodeIndex` として起動時に1回だけ作り、使い回します。
距離も返すのは、service が「道路から遠すぎる地点（海の上など）」を判断するためです（[機能9](09-api.md)）。

### ルート探索

```python
def edge_cost(edge, alpha) -> float:
    # 事故データがないグラフには junction_penalty_m がないので 0 とみなす
    return edge["length"] * (1 + alpha * edge["risk"]) + alpha * edge.get("junction_penalty_m", 0.0)

def cost_function(alpha):
    # MultiDiGraph では第3引数に {key: 属性辞書} が渡されるので、並行区間のうち最小コストを返す
    def weight(u, v, parallel_edges):
        return min(edge_cost(e, alpha) for e in parallel_edges.values())
    return weight   # 経由地の選択（waypoints.py）でも同じコストで探索するので、関数として切り出している

def find_route(graph, origin, destination, alpha) -> Route:
    nodes = nx.shortest_path(graph, origin, destination, weight=cost_function(alpha))
    return route_from_nodes(graph, nodes, alpha)

def route_from_nodes(graph, nodes, alpha) -> Route:   # 経由地を通るルートの集計にも使う
    accident_count = sum(graph.nodes[n].get("accident_count", 0) for n in nodes)   # 通る交差点の事故
    for u, v in zip(nodes[:-1], nodes[1:], strict=True):
        key, edge = _cheapest_parallel_edge(graph, u, v, alpha)
        edges.append((u, v, key))
        length += edge["length"]
        risk_length += edge["length"] * edge["risk"]
        if edge["risk"] >= HIGH_RISK_THRESHOLD:
            high_risk_length += edge["length"]
        accident_count += edge.get("accident_count", 0)   # 通る区間の事故
    ...
```

（属性名は実際には `roads.EdgeAttr` などの定数です。読みやすさのため、ここでは文字列で書いています。）

**ポイント1：ライブラリに関数を渡す**
`weight` に属性名ではなく**関数**を渡すと、NetworkX はエッジを調べるたびにその関数でコストを求めます。
探索アルゴリズムはライブラリに任せ、「コストの決め方」だけを自作しています。

**ポイント2：同じ2交差点間の複数の道**
`MultiDiGraph` では、同じ2交差点間に複数の道がありえます。`shortest_path` はノードの列しか返さないので、
「どの道を通ったか」を `_cheapest_parallel_edge` でもう一度特定し、`(u, v, key)` の形で記録します。

### 結果の型

```python
@dataclass(frozen=True)
class Route:
    alpha: float
    nodes: list[int]
    edges: list[EdgeKey]          # (u, v, key)
    length_m: float               # 総距離
    mean_risk: float              # 距離で重み付けした平均リスク
    high_risk_length_m: float     # risk ≥ 0.7 の道を走る距離
```

## 実データでの結果（六本松駅付近 → 天神駅付近）

`scripts/compare_alpha.py` の出力です。

| α | 距離 | 遠回り | 平均 risk | 高 risk 区間 | 主な経路 |
|---|---|---|---|---|---|
| 0 | 2,910m | — | 0.60 | 1,276m | 国道202号 → 大名 → 明治通り |
| 1 | 3,015m | +4% | 0.37 | 328m | 国道202号 → はなみずき通り → 明治通り |
| **2** | 3,299m | +13% | 0.28 | 74m | 城南線 → 桜坂小笹線 → 大名 → 明治通り |
| 5 | 3,417m | +17% | 0.26 | 11m | （α=2 とほぼ同じ） |

既定値は `DEFAULT_ALPHA = 2.0` です。遠回り 13% で国道202号をほぼ避けられ、それ以上 α を上げても改善が小さいためです。

## 設計判断

- α の比較結果と既定値の根拠 → [設計書 §4.2](../design/step1.md)
- 制約：右左折のコスト（右折を避けるなど）は経路探索に入れていません。交差点での「辺から辺への移り方」にコストを付けるにはライングラフへの変換が必要で、拡張課題としています。

## テスト

| ファイル | 件数 | 内容 |
|---|---|---|
| `tests/test_routing.py` | 6 | α=0 で最短経路になる、α を上げると迂回する、並行する道のうち安い方を通る、最寄りノード（距離も返す）、事故の多い交差点を避ける |

テストでは、次の小さなグラフを手で作って確かめています。

```
    1 ──幹線 100m (risk 1.0)──▶ 2
    │                          ▲
    └─生活道路 80m ─▶ 3 ─80m──┘ (risk 0.3)

α=0: 1→2（100m）
α=3: 幹線 100×(1+3×1.0)=400、迂回 160×(1+3×0.3)=304 → 1→3→2 を選ぶ
```
