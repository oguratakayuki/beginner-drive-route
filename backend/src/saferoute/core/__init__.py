"""core：純粋な計算（道路の属性・リスクスコア・経路探索・要注意ポイント・経由地の選択など）。

DB・HTTP・Web を知らない。入力を受け取って結果を返すだけなので、手作りの小さなグラフでテストできる。
外部とのやりとりが必要なところは、core の側に「約束」（typing.Protocol）だけを置き、
本物は infra が用意する（例：waypoints.CandidateFinder と infra/spot_store.DbCandidateFinder）。

依存してよいもの：core の中だけ（と saferoute.config）。tests/test_architecture.py が確かめる。
"""
