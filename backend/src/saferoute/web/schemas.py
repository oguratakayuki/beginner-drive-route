"""API の応答の型（Pydantic のモデル）。frontend との約束を1か所に書く。

ここに書いた型は、FastAPI が OpenAPI（/openapi.json、説明ページは /docs）に載せる。
frontend の TypeScript の型は、その OpenAPI から自動で作る（frontend/src/api/schema.ts）。
backend と frontend で型を2回書かないので、片方だけ直して食い違う、ということが起きない。

    このファイル ─▶ OpenAPI（frontend/openapi.json）─▶ TypeScript の型（schema.ts）
                   scripts/export_openapi.py         npm run gen:api

[Pydantic と Ruby の対比]
- `class X(BaseModel)` に「名前: 型」を並べると、その形の値だけを受け付けるクラスになる
  （Rails の serializer と、ActiveModel のバリデーションを合わせたものに近い）。
- export.py が組み立てた辞書を、FastAPI がこの型に当てはめて検証してから返す。
  型と違う値（項目の抜け・知らない種別）があれば、応答する前にエラーになる。
- `Literal["Point"]` は「この文字列だけ」を表す型。TypeScript の 'Point' 型になる。
- `str | None` は「文字列か null」。TypeScript では `string | null` になる。

既定値（`= ...`）は付けない。付けると OpenAPI でその項目が「省略できる」扱いになり、
frontend の型が `name?: string` のようにゆるくなるため。
"""

from typing import Any, Literal

from pydantic import BaseModel

# 経度・緯度の組（GeoJSON は [経度, 緯度] の順）
Position = tuple[float, float]


# ===========================================================================
# 図形（GeoJSON の geometry）
# ===========================================================================


class LineString(BaseModel):
    type: Literal["LineString"]
    coordinates: list[Position]


class Point(BaseModel):
    type: Literal["Point"]
    coordinates: Position


class Polygon(BaseModel):
    type: Literal["Polygon"]
    coordinates: list[list[Position]]  # 外周と穴の輪の一覧


class MultiPolygon(BaseModel):
    type: Literal["MultiPolygon"]
    coordinates: list[list[list[Position]]]  # 島ごとの Polygon の一覧


# ===========================================================================
# ルート（route / baseline）
# ===========================================================================


class RouteSegmentProps(BaseModel):
    """ルートの1区間（道路区間）の属性。"""

    layer: Literal["route.segment"]
    risk: float  # 0〜1
    reasons: list[str]  # リスクの理由（例: "主要地方道(primary)"）
    highway: str | None
    name: str | None
    length_m: float
    # OSM の lanes タグ（対面通行なら両方向の合計、一方通行ならその方向の数）。タグがなければ null
    lanes: int | None
    oneway: bool  # 一方通行か（上下線が分かれた幹線道路の片側も、一方通行の道として入っている）


class RouteSegment(BaseModel):
    type: Literal["Feature"]
    geometry: LineString
    properties: RouteSegmentProps


class SkillCount(BaseModel):
    """練習できる動作1種類と回数（core/practice.py の SKILLS）。"""

    kind: str  # 例: "right_turn_signal"
    label: str  # 例: "信号のある交差点で右折"
    count: int


class RouteSummary(BaseModel):
    """ルート全体の集計値（FeatureCollection の metadata）。"""

    alpha: float
    length_m: float
    mean_risk: float
    high_risk_length_m: float
    accident_count: int  # 通る交差点・区間で記録された事故の合計
    accident_period: str | None  # 事故データの期間（例: "2019〜2025年"）。読めていなければ null
    skills: list[SkillCount]  # このルートで練習できる動作（回数 0 のものは入らない）


class RouteCollection(BaseModel):
    type: Literal["FeatureCollection"]
    metadata: RouteSummary
    features: list[RouteSegment]


# ===========================================================================
# 要注意ポイント（cautions）
# ===========================================================================

# 要注意ポイントの種別（core/caution.py の judge が付ける）
CautionKind = Literal[
    "sharp_turn",
    "right_turn_major",
    "merge_to_major",
    "complex_junction",
    "accident_hotspot",
]


class CautionProps(BaseModel):
    layer: Literal["caution.turn"]
    kinds: list[CautionKind]
    messages: list[str]
    turn_angle_deg: int
    accident_count: int  # この交差点で記録された事故の件数


class Caution(BaseModel):
    type: Literal["Feature"]
    geometry: Point
    properties: CautionProps


class CautionCollection(BaseModel):
    type: Literal["FeatureCollection"]
    features: list[Caution]


# ===========================================================================
# 経由地（waypoints）
# ===========================================================================

# 練習シーンの種類（core/waypoints.py の SCENES のキー。テストで一致を確かめる）
SceneKind = Literal["convenience", "turnaround"]


class WaypointProps(BaseModel):
    """経由地（練習シーンで立ち寄る場所）の属性。"""

    layer: Literal["waypoint"]
    order: int  # 立ち寄る順（1 から）
    scene: SceneKind
    name: str | None  # OSM の名前（名前のない駐車場は null）
    area_m2: int | None  # 駐車場の広さ（m²。目安なので整数）


class Waypoint(BaseModel):
    type: Literal["Feature"]
    geometry: Point
    properties: WaypointProps


class WaypointMetadata(BaseModel):
    unavailable: list[SceneKind]  # 近くに寄れる候補がなかったシーン


class WaypointCollection(BaseModel):
    type: Literal["FeatureCollection"]
    metadata: WaypointMetadata
    features: list[Waypoint]


# ===========================================================================
# 案内リスト（steps）
# ===========================================================================

# 手順の種類（core/guidance.py の STEP_LABELS のキー。テストで一致を確かめる）
StepKind = Literal[
    "start",
    "right_turn_signal",
    "right_turn",
    "left_turn",
    "merge",
    "curve",
    "straight",
    "stop",
    "arrive",
]


class Step(BaseModel):
    """案内の手順1つ（出発・右左折・合流・要注意・立ち寄る場所・到着）。"""

    kind: StepKind
    # 画面に出す日本語（例: "信号のある交差点で右折"、"コンビニに駐車：ファミリーマート"）
    label: str
    distance_m: int  # ひとつ前の手順から、この手順までの距離（直進の部分をまとめたもの）
    lat: float
    lon: float
    road: str | None  # 曲がった先の道路の名前（OSM に名前がない道は null）
    # 要注意ポイント（cautions.features）の何番目か。要注意でなければ null
    caution_index: int | None
    stop_order: int | None  # 立ち寄る場所（waypoints の order）。立ち寄りでなければ null


# ===========================================================================
# エンドポイントの応答
# ===========================================================================


class RouteResponse(BaseModel):
    """GET /api/route の応答。"""

    route: RouteCollection  # リスクを考慮したルート（練習シーンがあれば経由地を通る）
    baseline: RouteCollection  # 比較用の最短経路
    cautions: CautionCollection  # ルート上の要注意ポイント
    waypoints: WaypointCollection  # 立ち寄る順の経由地（練習シーンを選ばなければ空）
    steps: list[Step]  # 案内リスト（出発から到着まで）


class AreaOutline(BaseModel):
    """GET /api/area の応答。対象エリア（福岡県）の境界線。"""

    type: Literal["Feature"]
    properties: dict[str, Any]  # 中身はない（GeoJSON の決まりで項目だけ置く）
    # `|` でつないだ型は「どちらか」。type の値（"Polygon" / "MultiPolygon"）で見分ける
    geometry: Polygon | MultiPolygon


class ErrorResponse(BaseModel):
    """エラーの応答（400・503・500）。画面は detail をそのまま表示する。"""

    detail: str  # 利用者向けの日本語の理由
