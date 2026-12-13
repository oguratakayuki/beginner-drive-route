"""道路区間のリスクスコア算出（設計書 §4.1）。

[Python メモ]
ここで score.py の関数を import し直しておくと、利用側は
`from saferoute.core.scoring.score import score_graph` ではなく
`from saferoute.core.scoring import score_graph` と短く書ける（パッケージの「窓口」を作る書き方）。
"""

from saferoute.core.scoring.score import DEFAULT_FACTORS, score_edge, score_graph

# __all__ は「このパッケージが外に公開する名前の一覧」。
# `from saferoute.core.scoring import *` としたときに取り込まれる名前を明示する
# （Ruby の public / private のような強制力はなく、慣習的な宣言）。
__all__ = ["DEFAULT_FACTORS", "score_edge", "score_graph"]
