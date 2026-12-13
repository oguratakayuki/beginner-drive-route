"""infra：外部とのやりとり（DB・OpenStreetMap・警察庁の CSV）。

  db.py              … DB の接続とテーブルの定義（SQLAlchemy）
  fetch.py           … OSM（Overpass API）からの取得とキャッシュ
  road_store.py      … 道路グラフの写しの保存と、事故の割り当て
  accident_store.py  … 事故データの取り込みと、事故件数の読み込み
  spot_store.py      … 練習シーンの候補地の保存と読み込み

失敗しうる処理（接続できない・応答がない）はここに集める。
core のデータ型や約束（Protocol）を使ってよいが、app・web は知らない。
"""
