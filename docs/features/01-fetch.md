# 1. 道路グラフの取得

| 項目 | 内容 |
|---|---|
| ファイル | [`config.py`](../../backend/src/saferoute/config.py), [`fetch.py`](../../backend/src/saferoute/infra/fetch.py), [`area.py`](../../backend/src/saferoute/core/area.py) |
| 入力 | 地名 `福岡県, 日本`、ネットワーク種別 `drive` |
| 出力 | `TargetArea`（県の境界）、`networkx.MultiDiGraph`（ノード 245,061 / エッジ 684,162） |
| 主なライブラリ | OSMnx, NetworkX, shapely, GeoPandas |

## 目的

OpenStreetMap から福岡県全域の車道を取得し、後の処理（スコア・ルート探索）で扱える**グラフ**にします。
Overpass API への負荷と待ち時間を避けるため、初回だけ取得して、以降はファイルから読みます。

> ステップ3a までは、福岡市中央区の一部（六本松〜天神、約10km²、ノード 1,706 / エッジ 4,737）を矩形（bbox）で指定していました。
> 県全域に広げた経緯と、測った時間・メモリは [設計書 step3 §4.6](../design/step3.md) にあります。

## 処理の流れ

```
load_area()                              load_graph()
   │                                        │
   ├─ 境界のファイルがある？ ─Yes─▶ 読む      ├─ pickle が GraphML より新しい？ ─Yes─▶ 読む（約2秒）
   │                                        │
   No                                       ├─ GraphML がある？ ─Yes─▶ 読む（約15秒）→ pickle を作る
   ▼                                        │
 Nominatim で「福岡県, 日本」を検索           No
   ▼                                        ▼
 境界のポリゴンを GeoJSON に保存            取得したいタグを OSMnx の設定に追加
                                            ▼
                                          load_area() の境界の中を Overpass API に問い合わせ
                                          （OSMnx が12回に分けて実行。初回だけ約46分）
                                            ▼
                                          OSM の生データ → 道路グラフ → 簡略化（simplify）
                                            ▼
                                          GraphML と pickle に保存して返す
```

## 主要なコード

### 前提条件（config.py）

```python
TARGET_PLACE = "福岡県, 日本"
NETWORK_TYPE = "drive"
BACKEND_ROOT = Path(__file__).resolve().parents[2]
AREA_FILE = CACHE_DIR / "fukuoka_pref_area.geojson"
GRAPH_CACHE_FILE = CACHE_DIR / "fukuoka_pref_drive.graphml"
GRAPH_PICKLE_FILE = CACHE_DIR / "fukuoka_pref_drive.pickle"
```

- 範囲は座標ではなく**地名**で持ちます。県の境界は複雑な形（約12,000点）なので、OSM の行政界をそのまま使います。
- `parents[2]` は `config.py` から2階層上（`backend/`）のことです。どのディレクトリから実行しても、同じ場所に保存されます。

### 対象エリア（area.py）

```python
@dataclass(frozen=True)
class TargetArea:
    polygon: Polygon | MultiPolygon

    def __post_init__(self) -> None:
        shapely.prepare(self.polygon)   # 何度も判定するための下準備

    def contains(self, lat: float, lon: float) -> bool:
        return self.polygon.covers(Point(lon, lat))   # shapely は (経度, 緯度) の順

    def outline_geojson(self, tolerance: float = 0.002) -> dict:
        ...  # 約200m 未満の凹凸を省いた境界線（画面の枠に使う）
```

- `contains` ではなく `covers` を使うのは、境界線の上の点も「中」に含めるためです（`contains` は境界線上を「外」とみなします）。
- **OSM の県の境界は海の上まで含みます**（玄界灘・博多湾・有明海も「県内」になる）。海の上の地点は、service で「近くに道路がない」として弾きます（[機能9](09-api.md)）。
- 画面に送る境界線は、約12,000点を約300点（7KB）に簡略化します。

### 取得とキャッシュ（fetch.py）

OSM（Overpass API）との通信は、このファイルに集めています。練習シーンの候補地の元データ（コンビニ・駐車場）の取得（`download_spot_elements`）もここにあります（[機能14](14-practice-spots.md)）。通信を伴うので、自動テストの対象外です。

```python
def load_graph(force_download: bool = False) -> nx.MultiDiGraph:
    if not force_download:
        if _is_fresh_pickle():
            with open(GRAPH_PICKLE_FILE, "rb") as f:
                return pickle.load(f)
        if GRAPH_CACHE_FILE.exists():
            graph = ox.load_graphml(GRAPH_CACHE_FILE)
            _save_pickle(graph)
            return graph

    ox.settings.useful_tags_way = sorted(set(ox.settings.useful_tags_way) | set(EXTRA_WAY_TAGS))
    graph = ox.graph_from_polygon(
        load_area(force_download).polygon,
        network_type=NETWORK_TYPE,
        simplify=True,
    )

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    ox.save_graphml(graph, GRAPH_CACHE_FILE)
    _save_pickle(graph)
    return graph
```

| 保存形式 | 読み込み（県全域） | 特徴 |
|---|---|---|
| GraphML（306MB） | 約15秒 | XML なので中身を読める。ライブラリのバージョンが変わっても読める |
| pickle（128MB） | 約2秒 | Python のオブジェクトをそのまま保存する（Ruby の `Marshal`）。速いが、Python や NetworkX のバージョンが変わると読めないことがある |

- **GraphML を正**にして、pickle は「速く読むための写し」にしています。pickle が読めなくなっても、GraphML から作り直せます。
- pickle は読み込むときにファイルの中のコードが実行されうるので、自分で作ったファイル以外は読み込みません。
- `graph_from_polygon` の既定（`retain_all=False`）では、つながっている最大の道路網だけが残ります。橋のない島（能古島・相島など）の道路は入りません。

## 詳しい解説

### タグとは

OSM の要素（node・way・relation）には、`キー=値` のラベル（**タグ**）が付いています。
道路の性質（種別・車線数・名前）は、**way（線）のタグ**に記録されています。

```
way 33040782
  形:   node A → node B → node C → node D
  タグ: highway=tertiary, name=城南線, lanes=4, oneway=no, width=10
```

- 誰でも編集できる地図なので、タグを付けるかは編集者次第です（ステップ1の中央区では `lanes` の66%が欠損）。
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
| 複数の way が1つのエッジに**まとまる** | 中央区の 4,737本中213本。昭和通りは6本の way が1本に |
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

### キャッシュの一覧

| 場所 | 中身 | 作るもの |
|---|---|---|
| `backend/data/cache/fukuoka_pref_area.geojson` | 県の境界 | 自作コード（`load_area`） |
| `backend/data/cache/fukuoka_pref_drive.graphml` | 完成したグラフ（正） | 自作コード（`ox.save_graphml`） |
| `backend/data/cache/fukuoka_pref_drive.pickle` | 同じグラフの写し（速く読むため） | 自作コード（`pickle.dump`） |
| `backend/cache/*.json` | Overpass API の応答（約260MB） | OSMnx が自動で作る（実行したディレクトリの下にできる） |

Overpass の応答が残っていれば、途中で止まっても続きから取得できます。

どちらも再取得できるので、git では管理しません。

## 設計判断

- 欠損の多いタグ（中央区で `lanes` 66%、`maxspeed` 99%、`lit` 96%）が判明したことで、スコアの主軸を `highway` にしました → [設計書 §3](../design/step1.md)

## テスト

取得はネットワーク通信を伴うため、自動テストはありません。`scripts/inspect_graph.py` で取得結果（ノード数・エッジ数・タグの欠損率）を確認します。
`TargetArea` の判定と境界線の簡略化は [`test_area.py`](../../backend/tests/test_area.py) で確かめています（中・外・境界線の上、三角形での判定、点の削減）。

## 次の処理へ

| 取得したデータ | 使い道 |
|---|---|
| `highway` / `lanes` / `oneway` | [2. リスクスコア](02-scoring.md) |
| `length` | [3. ルート探索](03-routing.md) |
| `geometry` / `x` / `y` / `street_count` | [4. 要注意ポイント](04-caution.md)、[5. GeoJSON 出力](05-export.md) |
