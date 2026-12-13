"""app：処理の流れ（ユースケース）。

  network.py … 起動時に道路グラフ一式を組み立てる（infra から読み、core で計算する）
  service.py … 緯度経度からルート一式（RoutePlan）を作る（入力チェック → core を呼ぶ順番）

API（web）とスクリプト（scripts/）の両方から使う。web は知らない。
infra を直接使ってよいのは、組み立ての場所である network.py だけ。
"""
