# 1. 道路グラフの取得

| 項目 | 内容 |
|---|---|
| ファイル | [`config.py`](../../backend/src/saferoute/config.py), [`fetch.py`](../../backend/src/saferoute/fetch.py) |
| 入力 | 対象範囲（bbox）、ネットワーク種別 `drive` |
| 出力 | `networkx.MultiDiGraph`（ノード 1,706 / エッジ 4,737） |
| 主なライブラリ | OSMnx, NetworkX |

## 目的

OpenStreetMap から対象エリアの車道を取得し、後の処理（スコア・ルート探索）で扱える**グラフ**にします。
Overpass API への負荷と待ち時間を避けるため、初回だけ取得して、以降はファイルから読みます。

## 処理の流れ

```
load_graph() が呼ばれる
   │
   ├─ キャッシュ(chuo_drive.graphml)がある？ ──Yes──▶ ファイルから読み込んで返す
   │
   No
   ▼
 取得したいタグを OSMnx の設定に追加
   ▼
 Overpass API に bbox の範囲で問い合わせ（OSMnx が内部で実行）
   ▼
 OSM の生データ → 道路グラフ → 簡略化（simplify）
   ▼
 GraphML ファイルに保存して返す
```

## 主要なコード

### 前提条件（config.py）

```python
@dataclass(frozen=True)
class BoundingBox:
    west: float
    south: float
    east: float
    north: float

    def as_osmnx_bbox(self) -> tuple[float, float, float, float]:
        return (self.west, self.south, self.east, self.north)

TARGET_AREA = BoundingBox(west=130.366, south=33.574, east=130.408, north=33.598)
NETWORK_TYPE = "drive"
BACKEND_ROOT = Path(__file__).resolve().parents[2]
GRAPH_CACHE_FILE = BACKEND_ROOT / "data" / "cache" / "chuo_drive.graphml"
```

- 範囲を名前付きで持つのは、**引数の順番を取り違えないため**です。OSMnx 2.x は (west, south, east, north) の順ですが、ライブラリやバージョンで順番が違います。
- `frozen=True` で、設定値が途中で書き換わる事故を防ぎます。
- `parents[2]` は `config.py` から2階層上（`backend/`）のことです。どのディレクトリから実行しても、同じ場所に保存されます。

### 取得とキャッシュ（fetch.py）

```python
def load_graph(force_download: bool = False) -> nx.MultiDiGraph:
    if GRAPH_CACHE_FILE.exists() and not force_download:
        return ox.load_graphml(GRAPH_CACHE_FILE)

    ox.settings.useful_tags_way = sorted(set(ox.settings.useful_tags_way) | set(EXTRA_WAY_TAGS))
    graph = ox.graph_from_bbox(
        bbox=TARGET_AREA.as_osmnx_bbox(),
        network_type=NETWORK_TYPE,
        simplify=True,
    )

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    ox.save_graphml(graph, GRAPH_CACHE_FILE)
    return graph
```

## 詳しい解説

### タグとは

OSM の要素（node・way・relation）には、`キー=値` のラベル（**タグ**）が付いています。
道路の性質（種別・車線数・名前）は、**way（線）のタグ**に記録されています。

```
way 33040782
  形:   node A → node B → node C → node D
  タグ: highway=tertiary, name=城南線, lanes=4, oneway=no, width=10
```

- 誰でも編集できる地図なので、タグを付けるかは編集者次第です（`lanes` は66%が欠損）。
- 値は文字列です（`lanes` は `'4'`）。

### 取得するタグの指定（集合の和）

OSMnx は、`ox.settings.useful_tags_way` に入っているキーのタグだけをエッジの属性として残します。
標準の15個には `lit`（街灯）と `sidewalk`（歩道）が入っていないため、自分で追加しています。

```python
set(標準15個) | set(EXTRA_WAY_TAGS 8個)   # → 17個（重複する6個は1つになる）
```

| 演算 | 意味 | 今回の結果 |
|---|---|---|
| `A \| B` | 和（どちらかにある） | 17個 |
| `A & B` | 積（両方にある） | highway, junction, lanes, maxspeed, oneway, width |
| `B - A` | 差（B にだけある） | lit, sidewalk |

- リストの `+` だと重複が残るので、集合（`set`）で和を取ります。
- `set` は順番を持たないので、`sorted()` で毎回同じ並びにします。
- `ox.settings` はライブラリ全体で共有される設定なので、書き換えると他の処理にも影響します（このプロジェクトでは取得処理がここだけなので問題ありません）。

### way からエッジへの組み替え（simplify）

OSMnx は、way を「交差点から交差点まで」の区間（エッジ）に組み替えます。

```
段階1：way を、隣り合う node 間のエッジに分解（どのエッジにも way のタグをコピー）
   A→B, B→C, C→D

段階2：交差点ではない node（B, C）を取り除き、エッジをつなげる
   A────────→D（曲がった形は geometry に保存）
```

| 起きること | 実データ |
|---|---|
| 1つの way が複数のエッジに**分かれる** | 城南線の way 33040782 は2本のエッジに |
| 複数の way が1つのエッジに**まとまる** | 4,737本中213本。昭和通りは6本の way が1本に |
| まとめた way のタグが**違うとリスト**になる | `highway=['residential', 'unclassified']` |
| 取り除いた node のタグは消える | 途中の横断歩道など |

### できあがるデータ

```python
# ノード（交差点）
{'y': 33.5771148, 'x': 130.3761001, 'highway': 'traffic_signals', 'street_count': 4}

# エッジ（道路区間）キー = (始点ノード, 終点ノード, 番号)
(312506452, 312506498, 0): {
    'osmid': 33040782, 'highway': 'tertiary', 'lanes': '4', 'name': '城南線',
    'oneway': False, 'length': 165.44, 'geometry': <LINESTRING ...>, ...
}
```

`MultiDiGraph` の名前の意味は次のとおりです。

| 部分 | 意味 | 理由 |
|---|---|---|
| **Di**（有向） | エッジに向きがある | 一方通行を表すため。対面通行の道は往復2本のエッジになる |
| **Multi** | 同じ2ノード間に複数のエッジを持てる | 2つの交差点を結ぶ道が複数ありうるため。キーの3つ目が何本目か |

### 2種類のキャッシュ

| 場所 | 中身 | 作るもの |
|---|---|---|
| `backend/data/cache/chuo_drive.graphml` | 完成したグラフ | 自作コード（`ox.save_graphml`） |
| `backend/cache/*.json` | Overpass API の応答 | OSMnx が自動で作る（実行したディレクトリの下にできる） |

どちらも再取得できるので、git では管理しません。

## 設計判断

- 欠損の多いタグ（`lanes` 66%、`maxspeed` 99%、`lit` 96%）が判明したことで、スコアの主軸を `highway` にしました → [設計書 §3](../design/step1.md)

## テスト

ネットワーク通信を伴うため、自動テストはありません。`scripts/inspect_graph.py` で取得結果（ノード数・エッジ数・タグの欠損率）を確認します。

## 次の処理へ

| 取得したデータ | 使い道 |
|---|---|
| `highway` / `lanes` / `oneway` | [2. リスクスコア](02-scoring.md) |
| `length` | [3. ルート探索](03-routing.md) |
| `geometry` / `x` / `y` / `street_count` | [4. 要注意ポイント](04-caution.md)、[5. GeoJSON 出力](05-export.md) |
