# 2. リスクスコア

| 項目 | 内容 |
|---|---|
| ファイル | [`scoring/factors.py`](../../backend/src/saferoute/core/scoring/factors.py), [`scoring/score.py`](../../backend/src/saferoute/core/scoring/score.py), [`roads.py`](../../backend/src/saferoute/core/roads.py)（タグの読み取り・属性名） |
| 入力 | 道路グラフ（[1](01-fetch.md) の出力） |
| 出力 | 同じグラフの全エッジに `risk`（0〜1）、`reasons`（理由文のリスト）、`junction_penalty_m`（行き先の交差点の負担）を追加 |
| 主なライブラリ | NetworkX（エッジの走査のみ）。計算はすべて自作 |

## 目的

道路区間ごとに「初心者にとってどれくらい走りにくいか」を 0〜1 の数値にします。
数値だけでなく**理由文**も残し、画面で「なぜこの道が危ないのか」を示せるようにします。

## 計算式

$$
\text{risk}(e) = \min\left(1,\ \sum_i w_i \, f_i(e)\right)
$$

| リスク要因（Factor） | 判定 $f_i$ | 重み $w_i$ | 根拠 |
|---|---|---|---|
| `RoadClassFactor` | trunk 1.0 / primary 0.8 / secondary 0.5 / tertiary 0.2 / 生活道路 0.3 | 1.0 | 幹線道路は速度・交通量が多く、車線変更や合流の判断が多い。生活道路も、狭さや歩行者とのすれ違いがあるので 0 にはしない |
| `MultiLaneFactor` | 片側1車線 → 0 / 2車線 → 0.5 / 3車線以上 → 1.0 | 0.2 | 車線変更・右折レーンへの移動が必要 |
| `NarrowRoadFactor` | 対面通行で合計1車線 → 1 | 0.2 | すれ違いで寄せる・待つ判断が必要 |
| `AccidentFactor` | 区間の事故件数を平滑化したスコア（0〜1） | 0.3 | 過去の事故が長さのわりに多い区間（[機能13](13-accident-risk.md)） |

交差点の事故は、区間の `risk` ではなく `junction_penalty_m`（100m × 交差点のスコア）としてエッジに書き込み、ルートのコストに足します（[機能13](13-accident-risk.md)）。

式の数学的な意味（重みベクトルとの内積）と数値例は [数学的な処理 §1](../05-math.md) を参照してください。

## 処理の流れ

```
score_graph(graph)
  └─ 全エッジについて
       score_edge(edge)
         ├─ RoadClassFactor.evaluate(edge)  → FactorResult(0.2, "主な市道(tertiary)")
         ├─ MultiLaneFactor.evaluate(edge)  → FactorResult(0.5, "片側2車線")
         └─ NarrowRoadFactor.evaluate(edge) → FactorResult(0.0)  ← 当てはまらない
         合計: 1.0×0.2 + 0.2×0.5 = 0.3
       edge["risk"] = 0.3, edge["reasons"] = ["主な市道(tertiary)", "片側2車線"]
```

## 主要なコード

### Factor の共通の形（factors.py）

```python
@dataclass(frozen=True)
class FactorResult:
    score: float               # 0〜1
    reason: str | None = None  # 人が読める理由文

class RiskFactor(ABC):
    def __init__(self, weight: float) -> None:
        self.weight = weight

    @abstractmethod
    def evaluate(self, edge: dict[str, Any]) -> FactorResult:
        """エッジの属性辞書を受け取り、判定結果を返す。"""
```

すべての Factor が「エッジを受け取り、スコアと理由を返す」同じ形をしています。
新しい観点（街灯なし・浸水想定区域など）は、**Factor を1つ追加するだけ**で加えられ、既存のコードは変えずに済みます。

### 合算（score.py）

```python
DEFAULT_FACTORS: list[RiskFactor] = [
    RoadClassFactor(weight=1.0),
    MultiLaneFactor(weight=0.2),
    NarrowRoadFactor(weight=0.2),
    AccidentFactor(weight=0.3),
]

def score_edge(edge, factors=DEFAULT_FACTORS) -> tuple[float, list[str]]:
    total = 0.0
    reasons: list[str] = []
    for factor in factors:
        result = factor.evaluate(edge)
        if result.score <= 0:
            continue
        total += factor.weight * result.score
        if result.reason:
            reasons.append(result.reason)
    return min(1.0, total), reasons
```

重みの調整は `DEFAULT_FACTORS` の1か所だけで行います。

### OSM タグのゆれを吸収する（roads.py）

[1](01-fetch.md) で見たとおり、タグの値は「文字列」「リスト」「欠損」のどれにもなりえます。
Factor の中で毎回これを気にしなくて済むよう、読み取り用の関数を用意しています。
要注意ポイントなどとも共通なので、`roads.py` に置いています（[Issue #11](https://github.com/oguratakayuki/beginner-drive-route/issues/11) で `factors.py` から移動）。

スコアを書き込む属性名（`risk`・`reasons`・`junction_penalty_m`）も `roads.EdgeAttr` の定数にして、読む側（ルート探索・GeoJSON）と共有しています。文字列を直接書くと、1文字間違えても `edge.get(...)` が黙って 0 を返し、気づけないためです。

```python
def as_list(value):          # None → [], 'a' → ['a'], ['a','b'] → ['a','b']
def parse_lanes(value):      # '4' → 4, ['3','4'] → 4（最大値）, '2;3' → None
def is_oneway(edge):         # bool でも 'yes' のような文字列でも判定
def base_highway(highway):   # 'trunk_link' → 'trunk'（ランプは本線と同じ扱い）
```

| ゆれ | 対処 |
|---|---|
| `highway` がリスト | リスクが最も高い種別を採用する |
| `lanes` がリスト | 最大値を採用する（リスクを低く見積もらない） |
| `*_link`（ランプ） | 本線と同じ種別として扱う |
| 表にない種別（`service` など） | 生活道路と同じ 0.3 |

### 車線数の推定（roads.py）

```python
TYPICAL_LANES_PER_DIRECTION = {"trunk": 2, "primary": 2, "secondary": 1, "tertiary": 1}

def read_lanes(edge) -> LaneInfo | None:
    oneway = is_oneway(edge)
    lanes = parse_lanes(edge.get("lanes"))
    if lanes is not None:                     # タグがある
        per_direction = lanes if oneway else lanes // 2
        return LaneInfo(total=lanes, per_direction=per_direction, estimated=False)
    # タグがない → 道路種別から推定（生活道路は推定しない → None）
    ...
    return LaneInfo(total=total, per_direction=per_direction, estimated=True)
```

- OSM の `lanes` は「対面通行なら両方向の合計、一方通行ならその方向の数」なので、対面通行なら2で割って片側の車線数にします。
- 推定値を使ったときは、理由文に「片側2車線（推定）」と残します。
- 推定表を「合計」ではなく「片側」で持つのは、上下線が分かれた幹線道路（一方通行2本で表現される）にも同じ表を使うためです。

## 実データでの結果（4,737エッジ）

| risk | 0.2 | 0.3 | 0.4〜0.7 | 0.9 | 1.0 |
|---|---|---|---|---|---|
| エッジ数 | 924 | 3,341 | 289 | 66 | 117 |

## 設計判断

- `highway` を主軸にした理由、重みの考え方 → [設計書 §4.1](../design/step1.md)
- 実装中に見つけたバグ：最初は推定表を「合計車線数」で持っていたため、上下線分離の国道（一方通行）が「片側4車線（推定）」と判定された → 「片側」の表に修正
- 既知の課題：明治通り・城南線は片側2車線以上なのに OSM では `tertiary` なので、risk が 0.3 前後と低めに出る（車線系の重み 0.2 を上げるかは今後の検討事項）

## テスト

| ファイル | 件数 | 内容 |
|---|---|---|
| `tests/test_factors.py` | 20 | 各 Factor の判定 |
| `tests/test_roads.py` | 31 | タグの読み取り、車線数の推定（角度・大きな道路の判定・属性名も同じファイル） |
| `tests/test_score.py` | 4 | 重み付き和、上限1、グラフ全体への書き込み、行き先の交差点の負担（`junction_penalty_m`）の書き込み |

テストのエッジは、OSMnx の属性辞書を模した `dict` で作ります（例：`{"highway": "primary", "lanes": "4", "oneway": False}`）。
