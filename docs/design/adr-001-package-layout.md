# ADR-001：backend のパッケージを core / infra / app / web の4層に分ける

| 項目 | 内容 |
|---|---|
| 状態 | 採用（2026-12-13） |
| 関連 | [Issue #5](https://github.com/oguratakayuki/beginner-drive-route/issues/5)。前提として #10・#11・#2・#3・#4 のリファクタリング |

ADR（Architecture Decision Record）は、設計の判断を「そのときの状況・選択肢・決めたこと・その結果」の形で残す記録です。後から「なぜこの構成なのか」を確かめられるようにします。

## 状況

- `backend/src/saferoute/` の直下に、22個のモジュール（約3,800行）が平らに並んでいた。
- #2・#3 のリファクタリングで、計算と入出力（DB・HTTP）をモジュールの単位では分けた。計算のモジュールが DB・HTTP に依存しないことは、`tests/test_architecture.py` で確かめるようにした。
- それでも、**どのモジュールが外部とやりとりするのかは、ファイルの並びからは読み取れない**。`routing.py`（純粋な計算）と `road_store.py`（DB）が同じ階層にある。
- `accidents.py`（CSV の1行の解釈と、ファイルの読み込み・DB への保存）のように、まだ混ざっているモジュールが残っていた。

## 選択肢

| 案 | 内容 | 良い点 | 気になる点 |
|---|---|---|---|
| A. 分けない | フォルダは今のまま。名前の決まり（`*_store.py` が DB、`fetch.py` が OSM）と、層の表をドキュメントに書く | 変更が少ない（import・リンクの書き換えなし） | 層が構成から見えない。新しいモジュールをどこに置くかの基準が、ドキュメントを読まないと分からない |
| B. infra だけ分ける | DB・OSM のモジュールだけを `infra/` に移す | 変更が半分程度 | 計算・処理の流れ・API の区別は見えないまま |
| **C. 4層に分ける** | `core` / `infra` / `app` / `web` | 層がフォルダで見える。置き場所の基準が明確 | import 125か所・ドキュメントのリンク 31か所・起動コマンドが変わる |

案 A も検討しました。Python では、フォルダを分けても import は止められないので、依存の向きを守る役目はどの案でもテストが担います。そのうえで、**構成を見ただけで層が分かること**と、**新しいモジュールの置き場所が決まること**を重視して、案 C にしました。

## 決めたこと

### 4つの層

```mermaid
flowchart LR
    web["web<br/>API・GeoJSON"] --> app["app<br/>処理の流れ"]
    web --> core
    app --> core["core<br/>純粋な計算"]
    infra["infra<br/>DB・OSM・CSV"] --> core
    app -.->|組み立てのときだけ| infra
    web -.->|組み立てのときだけ| infra
```

| 層 | 役割 | モジュール |
|---|---|---|
| `core/` | 純粋な計算。DB・HTTP・Web を知らない | `roads`, `geo`, `area`, `scoring/`, `routing`, `caution`, `practice`, `waypoints`, `spots`, `accident_risk`, `accidents` |
| `infra/` | 外部とのやりとり（失敗しうる処理） | `db`, `fetch`, `road_store`, `accident_store`, `spot_store` |
| `app/` | 処理の流れ（API とスクリプトの両方から使う） | `network`（起動時の組み立て）, `service`（ルート一式の作成） |
| `web/` | 画面とのやりとり | `api`（FastAPI）, `export`（GeoJSON への変換） |
| 直下 | どの層からも使う前提条件 | `config` |

### 依存の決まり（`tests/test_architecture.py` が確かめる）

1. すべてのモジュールが、どれかの層に入っていること（直下に新しいモジュールを置かない）。
2. `core` は、DB・HTTP・Web のライブラリにも、ほかの層にも依存しない（間接的な依存も含む）。
3. `infra` は `app`・`web` を、`app` は `web` を import しない。
4. `infra` や DB・HTTP のライブラリを直接 import してよいのは、`infra` と**組み立ての場所**（`app/network.py`・`web/api.py`）だけ。
5. FastAPI を使うのは `web` だけ。

外部とのやりとりが必要な計算は、`core` の側に「約束」（`typing.Protocol`）だけを置き、本物は `infra` が用意します。例えば、経由地の候補を集める `core/waypoints.CandidateFinder` を、`infra/spot_store.DbCandidateFinder` が実装しています（依存性の逆転）。

### 分けるときに直したもの

| 直したもの | 理由 |
|---|---|
| `plan_to_geojson` を `app/service.py` から `web/export.py` へ | app が web（GeoJSON）に依存しないようにする。`service` は `RoutePlan` を返すまでを担当する |
| `accidents.py` を分ける：1行の解釈は `core/accidents.py`、CSV の読み込みと DB への保存は `infra/accident_store.py` | 計算と入出力が混ざっていた（#3 と同じ考え方） |

## 結果

- 構成から層が分かるようになった。たとえば「`core/` の中は DB なしでテストできる」と、フォルダだけで判断できる。
- import は `from saferoute.core.routing import find_route` のように1段長くなった。
- API の起動コマンドが `saferoute.api:app` から `saferoute.web.api:app` に変わった（Dockerfile・README）。
- 決まりに違反すると、テストが失敗することを確かめた。
  - core から infra を import する → その core に依存するモジュールのテストがまとめて失敗する
  - service から DB を直接 import する → 失敗する
  - 直下にモジュールを置く → 失敗する

## 見直す条件

- 層の中のモジュールが増えて（目安として1つの層に15個以上）、層の中でもまとまりが見えなくなったら、機能ごとのサブパッケージ（例：`core/accidents/`）を考える。
- データの取得元や画面の種類が増えて、`infra` や `web` に別の種類の入出力が加わるときは、決まり（特に4.の組み立ての場所）を見直す。
