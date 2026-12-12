"""saferoute：初心者ドライバー向け練習ルートを計算するパッケージ。

[Python メモ] パッケージと __init__.py
- `__init__.py` を置いたディレクトリは「パッケージ」になり、`import saferoute` で読み込める。
  このファイルは、パッケージを import したときに最初に実行される（Ruby で lib/saferoute.rb が
  lib/saferoute/ 配下をまとめて require する役割に近い）。
- 中のモジュールは `from saferoute.routing import find_route` のように
  「パッケージ.モジュール」で使う。

モジュール構成（処理の順）:
  config.py   … 対象エリア・保存先などの前提条件
  fetch.py    … OSM から道路グラフを取得（キャッシュ付き）
  scoring/    … 道路区間ごとのリスクスコア
  routing.py  … リスクを考慮した経路探索
  caution.py  … ルート上の要注意ポイント
  geo.py      … 道路区間の座標取得（共通処理）
  export.py   … GeoJSON 出力
"""
