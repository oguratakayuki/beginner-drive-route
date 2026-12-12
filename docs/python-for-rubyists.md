# Ruby 経験者向け：このプロジェクトに出てくる Python の書き方

backend のコードに出てくる Python 固有の書き方を、Ruby と対比してまとめた一覧です。
コードの中にも、初めて出てくる箇所にコメントで説明を書いています（「使っている場所」列）。

## 特に注意したい違い

| 項目 | Python | Ruby | 使っている場所 |
|---|---|---|---|
| **空のリストは偽** | `if items:` は「空でなければ」 | `[]` は真。`items.any?` / `!items.empty?` と書く | `factors.py`, `caution.py` |
| **join の向き** | `"・".join(items)`（区切り文字側のメソッド） | `items.join("・")` | `caution.py`, `export.py` |
| **round は偶数丸め** | `round(93.25, 1)` → `93.2`、`round(90.5)` → `90` | `93.25.round(1)` → `93.3`、`90.5.round` → `91` | `export.py`, `caution.py` |
| **デフォルト引数は1回だけ評価** | `def f(x=[])` の `[]` は全呼び出しで共有される | 呼び出しのたびに評価し直す | `score.py`（読むだけなので安全） |
| **割り算** | `4 / 2` → `2.0`（常に小数）、整数は `//` | 整数同士の `/` は切り捨て | `factors.py` |
| **戻り値** | `return` がなければ `None` | 最後の式が戻り値 | 全体 |
| **None との比較** | `x is None` | `x.nil?` | `factors.py` |

## データ構造

| Python | Ruby | 説明 |
|---|---|---|
| `[1, 2]`（list） | `[1, 2]`（Array） | 変更できる配列 |
| `(1, 2)`（tuple） | `[1, 2].freeze` | 変更できない配列。複数の値を返すときにも使う |
| `{"a": 1}`（dict） | `{"a" => 1}`（Hash） | 辞書 |
| `set(xs)` | `xs.to_set` | 重複なしの集合 |
| `a \| b`（set） | `a \| b`（Array） | 和集合 |
| `d1 \| d2`（dict） | `d1.merge(d2)` | 辞書のマージ（右が優先） |
| `d.get("k", 0)` | `d.fetch("k", 0)` | キーがなければデフォルト値 |
| `"k" in d` | `d.key?("k")` | キーがあるか |
| `x in (a, b)` | `[a, b].include?(x)` | 含まれるか |

## 繰り返し・配列操作

| Python | Ruby | 使っている場所 |
|---|---|---|
| `[f(x) for x in xs]` | `xs.map { \|x\| f(x) }` | 各所（リスト内包表記） |
| `[f(x) for x in xs if c(x)]` | `xs.select { \|x\| c(x) }.map { \|x\| f(x) }` | `factors.py` の `read_lanes` |
| `max(xs, key=f)` | `xs.max_by { \|x\| f(x) }` | `factors.py`, `caution.py` |
| `max(xs, default=0)` | `xs.max \|\| 0` | `caution.py` の `road_rank` |
| `min(f(x) for x in xs)` | `xs.map { \|x\| f(x) }.min` | `routing.py`（ジェネレータ式） |
| `zip(xs[:-1], xs[1:])` | `xs.each_cons(2)` | `routing.py`, `caution.py` |
| `xs[:-1]` / `xs[1:]` | `xs[0...-1]` / `xs[1..]` | 同上（スライス） |
| `xs[-1]` | `xs[-1]` / `xs.last` | `caution.py` |
| `for a, b in pairs:` | `pairs.each { \|a, b\| }` | 各所（分解して受け取る） |
| `for *_, e in triples:` | `triples.each { \|*_, e\| }` | `caution.py` |
| `Counter(xs)` | `xs.tally` | `scripts/inspect_graph.py` |
| `len(xs)` | `xs.size` | 各所 |
| `sorted(xs)` | `xs.sort` | `fetch.py` |

## 関数・クラス

| Python | Ruby | 使っている場所 |
|---|---|---|
| `def f(x: int = 0) -> str:` | `def f(x = 0)`（型ヒントは RBS 相当で、実行時は無視される） | 全体 |
| `f(*args)` / `f(**kwargs)` | `f(*args)` / `f(**kwargs)` | `caution.py`, `run_route.py`, テスト |
| `lambda k: k * 2` | `->(k) { k * 2 }` | `routing.py` |
| 関数の中で `def` | ラムダを変数に入れる | `routing.py` の `weight`, `factors.py` の `risk_of` |
| `@dataclass(frozen=True)` | `Data.define(...)`（Ruby 3.2） | `config.py`, `routing.py`, `caution.py` |
| `field(default_factory=list)` | 各インスタンスで新しい `[]` | `caution.py` の `Caution` |
| `class B(A):` | `class B < A` | `factors.py` |
| `ABC` + `@abstractmethod` | `raise NotImplementedError` の慣習を言語で強制 | `factors.py` の `RiskFactor` |
| `def __init__(self, w): self.w = w` | `def initialize(w); @w = w; end` + `attr_reader :w` | `factors.py` |
| `_name`（先頭に `_`） | `private`（ただし強制力はない慣習） | `routing.py`, `caution.py` |
| `x if cond else y` | `cond ? x : y` | 各所 |
| `a and b` / `a or b` / `not a` | `a && b` / `a \|\| b` / `!a` | 各所 |
| `0 <= x <= 1` | `x.between?(0, 1)` | テスト |
| `try: ... except E: ...` | `begin ... rescue E ... end` | `factors.py` |

## モジュール・ファイル

| Python | Ruby | 説明 |
|---|---|---|
| `import numpy as np` | `require` に近い（別名を付ける機能は Ruby にはない） | ライブラリを短い別名 `np` で使う |
| `from x import y` | `require` ＋ `include` に近い | 名前を直接使えるようにする |
| `__init__.py` | `lib/saferoute.rb` | ディレクトリをパッケージにする |
| `__all__ = [...]` | 公開 API の宣言（慣習） | `scoring/__init__.py` |
| `if __name__ == "__main__":` | `if __FILE__ == $0` | `scripts/*.py` |
| `Path(__file__).resolve().parents[2]` | `File.expand_path("../..", __dir__)` | `config.py` |
| `path / "data"` | `Pathname#join` / `path + "data"` | `config.py` |
| `path.mkdir(parents=True, exist_ok=True)` | `FileUtils.mkdir_p` | `fetch.py`, `export.py` |

## 文字列

| Python | Ruby |
|---|---|
| `f"{name}({hw})"` | `"#{name}(#{hw})"` |
| `f"{x:.2f}"` | `format("%.2f", x)` |
| `f"{x:+.0%}"`（0.13 → `+13%`） | `format("%+.0f%%", x * 100)` |
| `f"{s:<30}"` / `f"{s:>8}"` | `s.ljust(30)` / `s.rjust(8)` |
| `s.removesuffix("_link")` | `s.delete_suffix("_link")` |
| `str(x)` | `x.to_s` |

## テスト（pytest）

RSpec との対応は [backend/tests/README.md](../backend/tests/README.md) を参照してください。
