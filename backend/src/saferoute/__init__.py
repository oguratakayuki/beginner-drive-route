"""saferoute：初心者ドライバー向け練習ルートを計算するパッケージ。

[Python メモ] パッケージと __init__.py
- `__init__.py` を置いたディレクトリは「パッケージ」になり、`import saferoute` で読み込める。
  このファイルは、パッケージを import したときに最初に実行される（Ruby で lib/saferoute.rb が
  lib/saferoute/ 配下をまとめて require する役割に近い）。
- 中のモジュールは `from saferoute.core.routing import find_route` のように
  「パッケージ.サブパッケージ.モジュール」で使う。

構成（4つの層。理由は docs/design/adr-001-package-layout.md）:
  core/   … 純粋な計算（道路の属性・スコア・経路探索・要注意ポイント・経由地・練習できる動作）
  infra/  … 外部とのやりとり（DB・OSM・事故の CSV）
  app/    … 処理の流れ（道路グラフ一式の組み立て、ルート一式の作成）
  web/    … API と GeoJSON への変換
  config.py … 対象エリア・保存先などの前提条件（どの層からも使う）

依存の向き：web → app → core ← infra（矢印の先を import してよい）。
tests/test_architecture.py が、この向きが守られているかを確かめる。
"""
