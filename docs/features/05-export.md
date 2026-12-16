# 5. GeoJSON 出力

| 項目 | 内容 |
|---|---|
| ファイル | [`export.py`](../../backend/src/saferoute/web/export.py), [`scripts/run_route.py`](../../backend/scripts/run_route.py) |
| 入力 | グラフ、`Route`（このルート・最短経路）、`Caution` のリスト |
| 出力 | `backend/data/output/` の GeoJSON ファイル4つ |
| 主なライブラリ | `json`（標準ライブラリ）。変換は自作 |

## 目的

計算結果を、地図ライブラリがそのまま読める **GeoJSON** にします。
frontend はこのファイルを読むだけにして、計算ロジックを持たせません。

## 出力ファイル

| ファイル | 中身 | 使う側 |
|---|---|---|
| `route.geojson` | このルート（区間ごとの LineString）＋集計値 | frontend |
| `baseline.geojson` | 最短経路（α=0）＋集計値 | frontend |
| `cautions.geojson` | 要注意ポイント（Point） | frontend |
| `preview.geojson` | 上の3つをまとめ、geojson.io 用の色を付けたもの | 目視確認用 |

形式の詳細と実データの例は [データフロー ⑤](../02-data-flow.md) を参照してください。

## 処理の流れ（run_route.py）

```
引数を解析（--from, --to, --alpha）
  ↓
load_graph() → score_graph()
  ↓
NodeIndex.nearest() で出発地・目的地の交差点を決める（plan_route の中）
  ↓
find_route(α) と find_route(0)、find_cautions()
  ↓
route_to_geojson() × 2、cautions_to_geojson()、build_preview()
  ↓
save_geojson() × 4 → 結果の要約を表示
```

```bash
cd backend
uv run python scripts/run_route.py                                   # 六本松駅付近 → 天神駅付近、α=2
uv run python scripts/run_route.py --from 33.5806,130.3776 --to 33.5916,130.3988 --alpha 3
```

## 主要なコード

### ルート → GeoJSON（export.py）

```python
def route_to_geojson(graph, route) -> GeoJSON:
    features = []
    for u, v, key in route.edges:
        edge = graph.edges[u, v, key]
        features.append({
            "type": "Feature",
            "geometry": {"type": "LineString",
                         "coordinates": _round_coords(edge_coords(graph, u, v, key))},
            "properties": {
                "layer": "route.segment",
                "risk": round(edge["risk"], 2),
                "reasons": edge["reasons"],
                "highway": _join(edge.get("highway")),
                "name": _join(edge.get("name")),
                "length_m": round(edge["length"], 1),
                "lanes": parse_lanes(edge.get("lanes")),  # タグがなければ None
                "oneway": is_oneway(edge),
            },
        })
    return {"type": "FeatureCollection", "metadata": {...集計値...}, "features": features}
```

- **区間ごとに分ける**のは、frontend でリスクに応じて区間ごとに色を変えるためです。
- `lanes`（OSM の車線数のタグ。対面通行なら両方向の合計）と `oneway` は、車の目線で車線の線を描くのに使います（[機能19](19-driver-view.md#車線の線lanests)）。`lanes` は**タグがあるときだけ**入れ、道路種別からの推定値（リスクの計算で使うもの）は入れません。タグのない道に、目安でも車線を作らないためです。
- `layer` は、frontend が描き方を切り替えるための目印です。将来の防犯・防災レイヤーは `safety.*` / `disaster.*` のような名前で追加する想定です。
- ルート全体の集計値は `metadata` に入れます（GeoJSON の仕様外の項目ですが、追加すること自体は認められています）。

### 値の整形

| 処理 | 例 | 理由 |
|---|---|---|
| 座標を小数第6位に丸める | `130.3795123456` → `130.379512` | 約0.1mの精度で十分。ファイルサイズを抑える |
| risk を小数第2位に丸める | `0.30000000000000004` → `0.3` | 浮動小数点の誤差を表示に出さない |
| リストのタグを結合する | `['residential', 'unclassified']` → `"residential・unclassified"` | 表示しやすくする |

### 保存

```python
def save_geojson(data, path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
```

`ensure_ascii=False` にしないと、日本語が `城南線` のようなエスケープ表記になります。

### 目視確認用のプレビュー（run_route.py）

```python
def build_preview(route, cautions, baseline) -> GeoJSON:
    # geojson.io が解釈するスタイル属性（stroke, marker-color など）を付けて1ファイルにまとめる
```

色などの見た目の情報は**プレビュー専用**で、frontend 向けのファイルには入れません（データと見た目を分けるため）。

## 設計判断

- GeoJSON のスキーマ（`layer` で描き分ける、要注意ポイントは `kinds` / `messages` のリスト）→ [設計書 §5](../design/step1.md)
- 最短経路を `baseline.geojson` として出すのは、画面で「このルート」と比べて見せるため

## テスト

| ファイル | 件数 | 内容 |
|---|---|---|
| `tests/test_export.py` | 3 | ルートの GeoJSON の構造（丸め・リストの結合を含む）、要注意ポイントの構造、日本語がそのまま保存されること |
