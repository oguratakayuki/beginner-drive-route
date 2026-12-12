# テストの読み方（pytest × RSpec 対応表）

`uv run pytest` で全テストを実行します。`uv run pytest tests/test_caution.py -v` のように、
ファイルを指定したり、`-v` で1件ずつの結果を表示したりできます。

## pytest の基本

| pytest | RSpec での対応 | 説明 |
|---|---|---|
| `test_` で始まるファイル・関数 | `*_spec.rb` / `it "..." do` | pytest は名前で自動的にテストを見つける。クラスで囲む必要はない |
| `assert 式` | `expect(...).to eq(...)` | 素の `assert` を書くだけ。失敗すると pytest が左辺と右辺の値を詳しく表示する |
| `assert x == pytest.approx(0.9)` | `expect(x).to be_within(1e-6).of(0.9)` | 小数の比較で、誤差を許して一致を確かめる（0.1 + 0.2 は 0.30000000000000004 になるため） |
| `@pytest.fixture` を付けた関数 | `let(:graph) { ... }` | テスト関数の**引数名**と同じ名前の fixture が自動で呼ばれ、戻り値が渡される。テストごとに作り直される |
| `@pytest.mark.parametrize(("a", "b"), [(1, 2), ...])` | 表を `each` で回して `it` を量産 | 入力と期待値の組を並べると、組ごとに別のテストとして実行される |
| `tmp_path`（組み込みの fixture） | `Dir.mktmpdir` | テストごとの一時ディレクトリ。終わったら自動で片付く |
| `with pytest.raises(E, match="…"):` | `expect { … }.to raise_error(E, /…/)` | ブロックの中でその例外が起き、メッセージに文字列が含まれること |
| `conftest.py` | `spec_helper.rb` / `shared_context` | 同じディレクトリのテストで共有する fixture を置く。import せずに使える |
| fixture の中の `yield` | `around` フック | `yield` の前が準備、後が片付け |
| `TestClient(app)` | request spec | サーバーを起動せずに API を HTTP 経由で呼ぶ |

## このプロジェクトのテスト方針

- **純粋関数を中心にテストする**：角度計算・判定ルール・スコア計算は、グラフや通信に依存しない関数に分けてあり、入力と期待値だけで確かめられる。
- **グラフが必要なテストは手作りの小さなグラフを使う**：実データ（OSM）に依存すると、データが更新されたときにテストが壊れるため。ノードが3〜5個程度のグラフで、確かめたい状況だけを再現する。
- **エッジは OSMnx の属性辞書を模した `dict`**：実データと同じく、`lanes` は文字列（`"4"`）、`highway` はリストになりうる形で作る。

## ファイルと対象

| ファイル | 対象 | 件数 |
|---|---|---|
| `test_factors.py` | タグの読み取り、車線数の推定、各リスク要因（Factor。事故を含む） | 29 |
| `test_score.py` | リスクの合算と、グラフ全体への書き込み（交差点の負担を含む） | 4 |
| `test_routing.py` | α による経路の変化、並行する道の選択、最寄りノード（とその距離）、交差点の負担による迂回 | 6 |
| `test_caution.py` | 角度計算、大きな道路の判定、要注意ポイントの判定ルール（事故多発を含む）、全体の流れ | 31 |
| `test_export.py` | GeoJSON の構造・丸め・日本語の保存 | 3 |
| `test_area.py` | 対象エリア（県境）の中・外の判定、境界線の簡略化 | 6 |
| `test_service.py` | 緯度経度の読み取り、ルート一式の作成、計算できない入力のエラー | 15 |
| `test_api.py` | HTTP 経由での応答の形・既定値・400 / 422、県境の GeoJSON | 8 |
| `test_db.py` | マイグレーション、位置の保存と「◯m 以内」の検索、重複の防止（**Docker の DB が必要**。なければ skip） | 4 |
| `test_accidents.py` | 度分秒の変換、CSV の1行の読み取り、Shift-JIS の読み取り、上書き保存（最後の1件は DB が必要） | 16 |
| `test_road_store.py` | 対面通行を1本にまとめる、区間の形、割り当てのルール、道路の登録し直し（後ろの2件は DB が必要） | 5 |
| `test_accident_risk.py` | 平滑化（積率法・引き寄せ・スコアへの変換）、グラフへの書き込み、DB なしでの起動、件数の集計（最後の1件は DB が必要） | 12 |
| `conftest.py` | 共有の fixture（対象エリア内の小さな十字路 `area_graph`、それを県境の代わりの矩形とまとめた `network`、テスト用 DB の `engine`・`session`） | — |

ネットワーク通信を伴う `fetch.py`（OSM からの取得）は自動テストの対象外です。
