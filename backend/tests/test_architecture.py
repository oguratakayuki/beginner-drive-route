"""モジュールの依存の向き（4つの層の決まり）のテスト。

    web → app → core ← infra     （矢印の先を import してよい）

[このファイルが担保すること]
- すべてのモジュールが、どれかの層（core / infra / app / web）に入っていること
- core が、DB・HTTP・Web のライブラリや、ほかの層に、間接的にも依存しないこと
  （A → B → DB のような経路も見つける）
- infra が app・web を、app が web を知らないこと
- DB・HTTP のライブラリや infra を直接 import するのは、infra と「組み立ての場所」だけであること
  （組み立ての場所：起動時に道路グラフ一式を作る app/network.py と、API の web/api.py）

Python では、フォルダを分けただけでは「core から infra を import する」ことを止められない。
決まりが後の変更でいつの間にか崩れないように、ここで確かめる（設計の理由は ADR-001）。

モジュールを実際に import するのではなく、ソースを構文木（ast）として読んで import 文を集める。
"""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
PACKAGE = SRC / "saferoute"

LAYERS = ("core", "infra", "app", "web")

# 外部とやりとりするライブラリ
DB_HTTP_LIBRARIES = {"sqlalchemy", "psycopg", "requests", "alembic"}
WEB_LIBRARIES = {"fastapi"}

# infra（と DB・HTTP のライブラリ）を直接 import してよい「組み立ての場所」
COMPOSITION_ROOTS = {"saferoute.app.network", "saferoute.web.api"}

# どの層にも入れないもの（パッケージの入口と、どの層からも使う前提条件）
SHARED = {"saferoute", "saferoute.config"}


def module_name(path: Path) -> str:
    """src/saferoute/core/scoring/score.py → 'saferoute.core.scoring.score'。"""
    parts = path.relative_to(SRC).with_suffix("").parts
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


# 内包表記で、src/saferoute 以下のすべての .py をモジュール名と対応づける
# （rglob は再帰的に探す。Ruby の Dir.glob("**/*.py")）
MODULES = {module_name(p): p for p in sorted(PACKAGE.rglob("*.py"))}


def layer_of(module: str) -> str | None:
    """'saferoute.core.routing' → 'core'。層に入っていなければ None。"""
    parts = module.split(".")
    return parts[1] if len(parts) > 1 and parts[1] in LAYERS else None


def direct_imports(module: str) -> set[str]:
    """モジュールのソースに書かれた import 先を集める。

    ast.walk は構文木のすべての節を順にたどる（関数の中の import も見つかる）。
    `import a.b` は ast.Import、`from a.b import c` は ast.ImportFrom という節になる。
    `from saferoute.app import network` のように、モジュールそのものを取り込む書き方もあるので、
    `saferoute.app.network` も候補として加える（実在するものだけ残す）。
    """
    tree = ast.parse(MODULES[module].read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}  # |= は集合の和（Ruby の Set#merge）
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
            found |= {f"{node.module}.{a.name}" for a in node.names} & MODULES.keys()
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
            if name in MODULES:
                pending.append(name)
    return seen


def top_level(name: str) -> str:
    return name.split(".")[0]


def modules_in(layer: str) -> list[str]:
    return [m for m in MODULES if layer_of(m) == layer]


# ===========================================================================
# すべてのモジュールが層に入っていること
# ===========================================================================


def test_every_module_belongs_to_a_layer():
    """新しいモジュールを saferoute/ 直下に置いていないこと（置くなら、どの層かを決める）。"""
    outside = [m for m in MODULES if layer_of(m) is None and m not in SHARED]
    assert outside == []


# ===========================================================================
# core：外部もほかの層も知らない
# ===========================================================================


@pytest.mark.parametrize("module", modules_in("core"))
def test_core_does_not_depend_on_io_or_other_layers(module):
    """core のモジュールが、外部のライブラリやほかの層に依存しないこと（間接も含む）。"""
    imports = all_imports(module)

    libraries = {n for n in imports if top_level(n) in DB_HTTP_LIBRARIES | WEB_LIBRARIES}
    other_layers = {n for n in imports if layer_of(n) not in (None, "core")}

    assert libraries == set()
    assert other_layers == set()


# ===========================================================================
# infra・app・web：矢印の向きに逆らわない
# ===========================================================================

# 層 → その層が import してはいけない層
FORBIDDEN = {
    "infra": {"app", "web"},
    "app": {"web"},
}


@pytest.mark.parametrize("module", [m for layer in FORBIDDEN for m in modules_in(layer)])
def test_layer_does_not_import_upper_layers(module):
    """infra は app・web を、app は web を import しないこと。"""
    forbidden = FORBIDDEN[layer_of(module)]

    wrong = {n for n in direct_imports(module) if layer_of(n) in forbidden}

    assert wrong == set()


@pytest.mark.parametrize(
    "module", [m for m in modules_in("app") + modules_in("web") if m not in COMPOSITION_ROOTS]
)
def test_only_composition_roots_touch_infra(module):
    """app・web で infra や DB・HTTP のライブラリを直接使うのは、組み立ての場所だけであること。

    例えば service.py が DB を直接使い始めると、DB なしでテストできなくなる。
    """
    imports = direct_imports(module)

    touched = {n for n in imports if layer_of(n) == "infra" or top_level(n) in DB_HTTP_LIBRARIES}

    assert touched == set()


@pytest.mark.parametrize("module", [m for m in MODULES if layer_of(m) != "web"])
def test_only_web_uses_web_framework(module):
    """FastAPI を使うのは web だけであること（app はスクリプトからも使うため）。"""
    assert {n for n in direct_imports(module) if top_level(n) in WEB_LIBRARIES} == set()


def test_composition_roots_exist():
    """COMPOSITION_ROOTS に書いた名前が実在すること。

    モジュールの名前を変えたときに、このテストが気づかずに空回りしないようにする。
    """
    assert COMPOSITION_ROOTS <= MODULES.keys()  # <= は部分集合（Ruby の Set#subset?）
