# 処理の流れ

**どの関数がどの順で呼ばれるか**に注目した資料です。データの中身は [データフロー](02-data-flow.md) を参照してください。

図の色分けは次のとおりです。

```mermaid
flowchart LR
    A[自作コード]:::own
    B[ライブラリ]:::lib
    C[(ファイル・外部サービス)]:::io
    classDef own fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
    classDef lib fill:#eeeeee,stroke:#888888,color:#333333
    classDef io fill:#fef3c7,stroke:#d97706,color:#78350f
```

---

## backend：`run_route.py` の全体

`uv run python scripts/run_route.py` を実行したときの流れです。

```mermaid
flowchart TD
    main["main()<br/>引数を解析（argparse）"]:::own
    load["load_graph()<br/>道路グラフ取得"]:::own
    score["score_graph()<br/>リスク付与"]:::own
    near["plan_route()<br/>NodeIndex.nearest() × 2<br/>出発地・目的地の最寄り交差点"]:::own
    route["find_route(α=2)<br/>このルート"]:::own
    base["find_route(α=0)<br/>最短経路"]:::own
    caution["find_cautions()<br/>要注意ポイント"]:::own
    export["route_to_geojson() × 2<br/>cautions_to_geojson()<br/>build_preview()"]:::own
    save["save_geojson() × 4"]:::own
    files[("data/output/*.geojson")]:::io

    main --> load --> score --> near --> route --> base --> caution --> export --> save --> files

    classDef own fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
    classDef lib fill:#eeeeee,stroke:#888888,color:#333333
    classDef io fill:#fef3c7,stroke:#d97706,color:#78350f
```

以下、各ステップの中身です。

---

## 1. `load_graph()`：道路グラフ取得

```mermaid
flowchart TD
    start["load_graph()"]:::own --> checkp{"pickle が<br/>GraphML より新しい？"}:::own
    checkp -- Yes --> loadpk["pickle.load()<br/>約2秒"]:::lib
    checkp -- No --> check{"GraphML が<br/>ある？"}:::own
    check -- Yes --> loadml["ox.load_graphml()<br/>約15秒"]:::lib
    loadml --> savepk["pickle.dump()"]:::lib
    check -- No --> tags["取得するタグを追加<br/>（集合の和）"]:::own
    tags --> area["load_area()<br/>県境のポリゴン"]:::own
    area --> fetch["ox.graph_from_polygon()<br/>初回だけ約46分"]:::lib
    overpass[("Overpass API")]:::io --> fetch
    fetch -. 内部 .-> req["requests で HTTP 通信（12回に分割）<br/>GeoPandas で整形<br/>simplify で区間をまとめる"]:::lib
    fetch --> saveml["ox.save_graphml()<br/>pickle.dump()"]:::lib --> cache2[("GraphML ＋ pickle")]:::io

    classDef own fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
    classDef lib fill:#eeeeee,stroke:#888888,color:#333333
    classDef io fill:#fef3c7,stroke:#d97706,color:#78350f
```

自作の部分は「キャッシュの判定」と「タグの指定」だけで、取得とグラフ化は OSMnx に任せています。

---

## 2. `score_graph()`：リスク付与

```mermaid
flowchart TD
    sg["score_graph()"]:::own --> loop["graph.edges() で全エッジを走査"]:::lib
    loop --> se["score_edge()<br/>Σ 重み × スコア、上限1"]:::own
    se --> f1["RoadClassFactor.evaluate()<br/>道路種別 → 0〜1"]:::own
    se --> f2["MultiLaneFactor.evaluate()<br/>片側車線数 → 0〜1"]:::own
    se --> f3["NarrowRoadFactor.evaluate()<br/>対面1車線 → 0 / 1"]:::own
    f1 --> tag["as_list() / base_highway()<br/>タグのゆれを吸収"]:::own
    f2 --> rl["read_lanes()<br/>車線数（欠損なら推定）"]:::own
    f3 --> rl
    rl --> pl["parse_lanes() / is_oneway()"]:::own
    se --> write["edge['risk'], edge['reasons'] に書き込む"]:::own

    classDef own fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
    classDef lib fill:#eeeeee,stroke:#888888,color:#333333
```

ライブラリはエッジを順に取り出すところだけで、**計算はすべて自作**です。

---

## 3. `NodeIndex` と `find_route()`：ルート探索

```mermaid
flowchart TD
    idx["NodeIndex(graph)<br/>起動時に1回"]:::own --> arr["np.array()<br/>全ノードの緯度・経度を配列に"]:::lib
    nn["NodeIndex.nearest(lat, lon)"]:::own --> gc["ox.distance.great_circle()<br/>全ノードとの距離（ハーバサイン公式）"]:::lib
    arr -.-> gc
    gc --> am["np.argmin()<br/>最小のものと、その距離"]:::lib

    fr["find_route(origin, dest, α)"]:::own --> sp["nx.shortest_path(weight=関数)<br/>→ 内部で双方向ダイクストラ法"]:::lib
    sp -- "エッジを調べるたびに呼び出す" --> w["weight(u, v, 並行エッジ)<br/>= min(edge_cost)"]:::own
    w --> ec["edge_cost()<br/>length × (1 + α × risk)"]:::own
    sp --> nodes["ノードの列"]
    nodes --> agg["区間ごとに<br/>_cheapest_parallel_edge() で通った道を特定し<br/>距離・リスクを集計"]:::own
    agg --> r["Route を返す"]:::own

    classDef own fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
    classDef lib fill:#eeeeee,stroke:#888888,color:#333333
```

**ポイント：ライブラリが自作コードを呼び出す**
`nx.shortest_path` に**関数**を渡すと、NetworkX はエッジを調べるたびにその関数を呼んでコストを求めます。
探索アルゴリズム（ダイクストラ法）はライブラリに任せ、「コストをどう決めるか」だけを自作する、という分担です。

---

## 4. `find_cautions()`：要注意ポイント

```mermaid
flowchart TD
    fc["find_cautions(graph, route)"]:::own --> pair["ルートの隣り合う2エッジを順に取り出す<br/>（進入エッジ, 退出エッジ）"]:::own
    pair --> ab["approach_bearing()<br/>進入直前の線分の方位"]:::own
    pair --> db["departure_bearing()<br/>退出直後の線分の方位"]:::own
    ab --> coords["edge_coords()<br/>区間の形状（geo.py）"]:::own
    db --> coords
    coords -. geometry .-> shp["Shapely LineString.coords"]:::lib
    ab --> cb["ox.bearing.calculate_bearing()<br/>球面上の方位角"]:::lib
    db --> cb
    pair --> ta["turn_angle()<br/>差を −180〜+180° に正規化"]:::own
    pair --> mr["_major_road_at()<br/>交差点に接続する最も大きい道路"]:::own
    mr --> ie["graph.in_edges() / out_edges()"]:::lib
    ta --> judge["judge(JunctionContext)<br/>4種類の判定"]:::own
    mr --> judge
    judge --> rm["is_major() / road_rank()<br/>describe_road()"]:::own
    judge --> out["当てはまれば Caution を追加"]:::own

    classDef own fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
    classDef lib fill:#eeeeee,stroke:#888888,color:#333333
```

判定ルールの `judge()` はグラフを受け取らない純粋関数にしてあり、テストで条件を1つずつ確かめられます。

---

## 5. GeoJSON 出力

```mermaid
flowchart TD
    rg["route_to_geojson()"]:::own --> ec["edge_coords()"]:::own
    rg --> rc["_round_coords() / _join()<br/>丸め・リストの結合"]:::own
    cg["cautions_to_geojson()"]:::own --> rc
    bp["build_preview()<br/>geojson.io 用の色を付ける"]:::own
    rg --> sv["save_geojson()"]:::own
    cg --> sv
    bp --> sv
    sv --> dump["json.dumps()<br/>Path.write_text()"]:::lib
    dump --> files[("data/output/*.geojson")]:::io

    classDef own fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
    classDef lib fill:#eeeeee,stroke:#888888,color:#333333
    classDef io fill:#fef3c7,stroke:#d97706,color:#78350f
```

---

## backend：API のリクエスト1回

サーバーの起動時に、道路グラフの読み込み（`load_graph`）とスコア付与（`score_graph`）を1回だけ行います。
その後のリクエストでは、次の流れだけを実行します。詳しくは [features/09-api.md](features/09-api.md)。

```mermaid
flowchart TD
    req[("GET /api/route")]:::io --> fa["FastAPI：クエリの検証<br/>Query(ge=0, le=10) など"]:::lib
    fa --> gr["get_route()"]:::own
    gr --> pl["parse_latlon() × 2"]:::own
    pl --> pr["plan_route()<br/>県内か・道路から遠すぎないか・同じ交差点でないか"]:::own
    pr --> nn["NodeIndex.nearest() × 2"]:::own
    nn --> fr["find_route()：α と α=0"]:::own
    fr --> sp["nx.shortest_path"]:::lib
    fr --> fc["find_cautions()"]:::own
    fc --> gj["plan_to_geojson()"]:::own
    gj --> js["FastAPI：辞書 → JSON"]:::lib
    js --> res[("200 応答")]:::io

    classDef own fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
    classDef lib fill:#eeeeee,stroke:#888888,color:#333333
    classDef io fill:#fef3c7,stroke:#d97706,color:#78350f
```

## frontend：起動から表示まで

```mermaid
flowchart TD
    mainx["main.tsx<br/>createRoot().render(App)"]:::lib --> app["App<br/>useState: origin, destination, alpha, …"]:::own
    app --> ur["useRoute(origin, destination, alpha)"]:::own
    ur --> ue["useEffect（条件が変わるたびに実行）<br/>前のリクエストは abort"]:::lib
    ue --> fr["fetchRoute()"]:::own
    fr --> fetch["fetch('/api/route?…')"]:::lib
    fetch --> proxy["Vite の proxy"]:::lib
    proxy --> api[("backend の API")]:::io
    fetch --> st["setResult({ key, data / error })"]:::lib
    st --> app
    app --> map["RouteMap"]:::own
    app --> panel["SidePanel<br/>地点の選択・α・比較表・一覧"]:::own
    map --> mc["MapContainer / TileLayer"]:::lib
    tiles[("OSM タイルサーバー")]:::io --> mc
    map --> pl["Polyline（ルート・最短経路）<br/>CircleMarker（要注意）<br/>Marker（出発/到着・編集モードでドラッグ可）"]:::lib
    map --> ev["ClickToPlace / EditingBanner / FitBoundsControl / FlyToStep"]:::own
    map --> conv["toLatLng() / riskLevel()<br/>座標変換・色の決定"]:::own

    classDef own fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
    classDef lib fill:#eeeeee,stroke:#888888,color:#333333
    classDef io fill:#fef3c7,stroke:#d97706,color:#78350f
```

## frontend：地図をクリックして地点を置いたとき（編集モード）

地点を置けるのは、パネルの「出発地を変える」「到着地を変える」を押したあと（編集モード）だけです。

```mermaid
sequenceDiagram
    actor U as ユーザー
    participant L as Leaflet（ライブラリ）
    participant M as RouteMap / ClickToPlace（自作）
    participant A as App（自作）
    participant H as useRoute（自作）
    participant B as backend API

    U->>A: 「出発地を変える」を押す（SidePanel）
    A->>A: setEditing('origin') → ClickToPlace・案内を描く
    U->>L: 地図をクリック
    L->>M: click イベント（緯度経度）
    M->>A: onPlace(丸めた緯度経度)
    A->>A: setOrigin(地点)、setEditing(null)（編集モードを終える）
    A->>H: 再描画（origin が変わった）
    H->>H: useEffect：前のリクエストを abort
    H->>B: GET /api/route?from=…&to=…&alpha=…&scenes=…
    B-->>H: 200（GeoJSON 4つと案内リスト）または 400・503・500（日本語の理由）
    H->>A: setResult → 再描画
    A-->>U: 新しいルート・比較表・一覧（またはエラー）
```

## frontend：一覧をクリックしたとき

状態は `App` にまとめてあり、変わると子コンポーネントが描き直されます。

```mermaid
sequenceDiagram
    actor U as ユーザー
    participant P as SidePanel（自作）
    participant V as App（自作）
    participant R as React（ライブラリ）
    participant M as RouteMap / FlyToStep（自作）
    participant L as Leaflet（ライブラリ）

    U->>P: 案内の行をクリック
    P->>V: onSelectStep(i)
    V->>R: setSelected({ data, step: i })
    R->>P: 再描画（選択中の行を強調し、その下にストリートビューのリンクを出す）
    R->>M: 再描画（要注意の手順なら、その丸を大きく）
    M->>M: useEffect（step が変わった）
    M->>L: map.flyTo(手順の座標, ズーム18)
    L-->>U: 地図がその地点へ移動
```

地図上の紫の丸をクリックしたときは、App がその要注意ポイントに当たる手順を探して選ぶ（`steps.findIndex(...)`）ので、行の強調と地図の移動が同じように起きます（[機能17](features/17-route-steps.md)）。
