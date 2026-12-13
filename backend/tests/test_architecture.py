"""モジュールの依存の向き（計算のモジュールが DB・HTTP を知らないこと）のテスト。

[このファイルが担保すること]
- 計算のモジュール（純粋な計算）が、DB・HTTP・Web のライブラリを import しないこと
- 計算のモジュールが、入出力を担当するモジュール（*_store.py・fetch.py・api.py など）を
  間接的にも import しないこと（A → B → DB のような経路も見つける）

計算と入出力を分けておくと、計算は DB なしで速くテストでき、例外処理は入出力の側だけを
考えればよくなる（Issue #3）。分けた構成が、後の変更でいつの間にか崩れないようにここで守る。

モジュールを実際に import するのではなく、ソースを構文木（ast）として読んで import 文を集める。
"""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "saferoute"

# 計算のモジュール。新しく計算のモジュールを作ったら、ここに足す
PURE_MODULES = [
    "saferoute.accident_risk",
    "saferoute.area",
    "saferoute.caution",
    "saferoute.export",
    "saferoute.geo",
    "saferoute.practice",
    "saferoute.roads",
    "saferoute.routing",
    "saferoute.scoring.factors",
    "saferoute.scoring.score",
    "saferoute.spots",
    "saferoute.waypoints",
]

# 外部とやりとりするライブラリ（DB・HTTP・Web）
IO_LIBRARIES = {"sqlalchemy", "psycopg", "requests", "fastapi", "alembic"}

# 入出力を担当する、このプロジェクトのモジュール
IO_MODULES = {
    "saferoute.accident_store",
    "saferoute.accidents",
    "saferoute.api",
    "saferoute.db",
    "saferoute.fetch",
    "saferoute.network",
    "saferoute.road_store",
    "saferoute.service",
    "saferoute.spot_store",
}


def module_path(module: str) -> Path:
    """'saferoute.scoring.score' → src/saferoute/scoring/score.py（パッケージなら __init__.py）。"""
    relative = Path(*module.split(".")[1:])
    file = SRC / relative.with_suffix(".py")
    return file if file.exists() else SRC / relative / "__init__.py"


def direct_imports(module: str) -> set[str]:
    """モジュールのソースに書かれた import 先を集める。

    ast.walk は構文木のすべての節を順にたどる（関数の中の import も見つかる）。
    `import a.b` は ast.Import、`from a.b import c` は ast.ImportFrom という節になる。
    """
    tree = ast.parse(module_path(module).read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}  # |= は集合の和（Ruby の Set#merge）
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


def all_imports(module: str) -> set[str]:
    """このプロジェクトのモジュールを、たどれる限りたどった import 先すべて（間接の分も含む）。"""
    seen: set[str] = set()
    pending = [module]
    while pending:
        current = pending.pop()
        for name in direct_imports(current):
            if name in seen:
                continue
            seen.add(name)
            if name.startswith("saferoute"):
                pending.append(name)
    return seen


@pytest.mark.parametrize("module", PURE_MODULES)
def test_pure_module_does_not_depend_on_io(module):
    """計算のモジュールが、DB・HTTP のライブラリや入出力のモジュールに依存しないこと。"""
    imports = all_imports(module)

    libraries = {name for name in imports if name.split(".")[0] in IO_LIBRARIES}
    io_modules = imports & IO_MODULES  # & は集合の共通部分（Ruby の Set#&）

    assert libraries == set()
    assert io_modules == set()


def test_io_modules_exist():
    """IO_MODULES に書いた名前が実在すること。

    モジュールの名前を変えたときに、このテストが気づかずに空回りしないようにする。
    """
    missing = [m for m in sorted(IO_MODULES) if not module_path(m).exists()]
    assert missing == []
