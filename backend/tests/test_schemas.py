"""API の応答の型（web/schemas.py）と、core の定義が食い違っていないかのテスト。

[このファイルが担保すること]
- 練習シーンの種類（SceneKind）が、core/waypoints.py の SCENES と同じであること
- 要注意ポイントの種別（CautionKind）が、core/caution.py の judge が付ける種別と同じであること
- 案内の手順の種類（StepKind）が、core/guidance.py の STEP_LABELS と同じであること

schemas.py の選択肢（Literal）は、OpenAPI を通じて frontend の型になる。
core に種類を足したのに schemas.py を直し忘れると、その種類を返したときに API が 500 になる
（応答を型で検証しているため）。ここで先に気づけるようにする。
応答の形そのもの（項目・型）は、test_api.py の各テストで、型の検証を通るかを確かめている。
"""

import re
from pathlib import Path
from typing import get_args

from saferoute.core.guidance import STEP_LABELS
from saferoute.core.waypoints import SCENES
from saferoute.web.schemas import CautionKind, SceneKind, StepKind

CAUTION_SOURCE = Path(__file__).resolve().parents[1] / "src/saferoute/core/caution.py"


def test_scene_kind_matches_core_scenes():
    """SceneKind の選択肢が、SCENES のキーと同じであること。

    get_args(Literal["a", "b"]) は ("a", "b") を返す（Literal の中身を取り出す）。
    """
    assert set(get_args(SceneKind)) == set(SCENES)


def test_caution_kind_matches_judge():
    """CautionKind の選択肢が、caution.py の judge が付ける種別と同じであること。

    judge は found.append(("種別", 説明文)) の形で種別を付けるので、その文字列を集める。
    """
    kinds = set(re.findall(r'found\.append\(\("(\w+)"', CAUTION_SOURCE.read_text(encoding="utf-8")))

    assert kinds  # 書き方が変わって1つも見つからない、ということがないように
    assert set(get_args(CautionKind)) == kinds


def test_step_kind_matches_guidance():
    """StepKind の選択肢が、guidance.py の STEP_LABELS のキーと同じであること。"""
    assert set(get_args(StepKind)) == set(STEP_LABELS)
