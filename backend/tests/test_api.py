"""API（GET /api/route, GET /api/area）のテスト。

[このファイルが担保すること]
- HTTP でリクエストしたときに、frontend が読める形の JSON が返ること
- 入力の誤りが、ステータスコードと日本語のメッセージで返ること
    400 … service が「ルートを作れない」と判断した入力（エリア外、形式の誤りなど）
    422 … FastAPI が型ヒントの検証で弾いた入力（必須の引数がない、α が数値でない・範囲外）

[テストの仕組み]
TestClient は、実際にサーバーを起動せずに API を呼べる道具（RSpec の request spec に相当）。
道路データは dependency_overrides で conftest.py の小さなグラフに差し替える。
TestClient を `with` なしで使うと lifespan（起動時の処理）が動かないので、
本物の道路データ（GraphML）の読み込みも行われない。
"""

import pytest
from fastapi.testclient import TestClient

from saferoute.core.waypoints import Candidate, CandidateSourceError
from saferoute.web.api import UNEXPECTED_ERROR_MESSAGE, app, get_candidate_finder, get_network

from conftest import EAST, SOUTH


# 名前のない座標のタプルを、URL のクエリで使う '緯度,経度' の文字列にする。
def latlon(point: tuple[float, float]) -> str:
    return f"{point[0]},{point[1]}"


@pytest.fixture
def client(network):
    """道路グラフ一式を conftest の network に差し替えた TestClient。

    yield の前が準備、後が片付け（RSpec の around フックに近い）。
    差し替えを元に戻さないと、他のテストに影響するので、終わったら必ず消す。
    """
    # get_network を呼ぶ代わりに、この無名関数の戻り値（network）を使わせる。
    app.dependency_overrides[get_network] = lambda: network
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_get_route_returns_four_geojson_and_steps(client):
    """正しい入力なら 200 で、4つの GeoJSON（route / baseline / cautions / waypoints）と
    案内リスト（steps）が返ること。

    params に辞書を渡すと、?from=...&to=...&alpha=2 のクエリ文字列を作ってくれる。
    """
    response = client.get(
        "/api/route", params={"from": latlon(SOUTH), "to": latlon(EAST), "alpha": 2}
    )

    assert response.status_code == 200
    body = response.json()  # レスポンスの JSON を辞書にする（Ruby の JSON.parse(response.body)）
    assert set(body) == {"route", "baseline", "cautions", "waypoints", "steps"}
    assert body["waypoints"]["features"] == []  # 練習シーンを指定しなければ経由地なし
    # このルートで練習できること（1 → 3 は、十字路 2 で primary へ右折して合流）
    skills = body["route"]["metadata"]["skills"]
    assert [skill["kind"] for skill in skills] == ["right_turn", "merge"]
    assert body["route"]["type"] == "FeatureCollection"
    assert body["route"]["metadata"]["alpha"] == 2
    assert len(body["cautions"]["features"]) == 1
    # 案内：出発 → 十字路 2 で右折（要注意ポイントの0番目） → 到着
    steps = body["steps"]
    assert [s["kind"] for s in steps] == ["start", "right_turn", "arrive"]
    assert steps[1]["caution_index"] == 0
    assert [s["distance_m"] for s in steps] == [0, 100, 100]


def test_alpha_defaults_when_omitted(client):
    """alpha を省略すると、既定値（DEFAULT_ALPHA = 2.0）が使われること。"""
    response = client.get("/api/route", params={"from": latlon(SOUTH), "to": latlon(EAST)})

    assert response.status_code == 200
    assert response.json()["route"]["metadata"]["alpha"] == 2.0


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({"from": "33.600,130.385", "to": latlon(EAST)}, "出発地が対象エリア"),
        ({"from": "abc", "to": latlon(EAST)}, "'緯度,経度' の形式"),
    ],
)
def test_unroutable_input_returns_400(client, params, message):
    """service が弾いた入力は 400 になり、理由が detail に日本語で入ること。

    担保すること: frontend が detail をそのまま表示すれば、利用者に理由が伝わること。
    """
    response = client.get("/api/route", params=params)

    assert response.status_code == 400
    # `in` で「文字列に含まれるか」を確かめる（Ruby の include?）。
    assert message in response.json()["detail"]


@pytest.mark.parametrize(
    "params",
    [
        {"to": latlon(EAST)},  # from がない
        {"from": latlon(SOUTH), "to": latlon(EAST), "alpha": "high"},  # α が数値でない
        {"from": latlon(SOUTH), "to": latlon(EAST), "alpha": 11},  # α が上限を超える
    ],
)
def test_invalid_query_returns_422(client, params):
    """型ヒントの検証に通らない入力は、関数が呼ばれる前に 422 になること。

    担保すること: Query(ge=0, le=MAX_ALPHA) などの検証のルールが実際に効いていること。
    """
    assert client.get("/api/route", params=params).status_code == 422


def test_get_area_returns_outline(client):
    """GET /api/area が、画面に枠として描ける GeoJSON の Feature を返すこと。

    担保すること: frontend が対象エリアの値を持たなくても、backend と同じ範囲を描けること。
    TEST_AREA は矩形なので、境界線は Polygon になり、角の点を含む。
    """
    response = client.get("/api/area")

    assert response.status_code == 200
    body = response.json()
    assert body["type"] == "Feature"
    assert body["geometry"]["type"] == "Polygon"
    # GeoJSON の座標は [経度, 緯度] の順。南西の角 (130.366, 33.574) が含まれること。
    assert [130.366, 33.574] in body["geometry"]["coordinates"][0]


# ===========================================================================
# 練習シーン（scenes）
# ===========================================================================


def test_get_route_with_scene_returns_waypoints(client):
    """scenes を指定すると、候補を集めるもの（find）が呼ばれ、経由地が waypoints に入ること。

    DB の代わりに、交差点 4（北の行き止まり）にコンビニがあることにする関数に差し替える。
    1（南）→ 3（東）のルートは、4 に寄って戻ってから 3 へ向かう。
    """
    calls = []

    class FakeFinder:  # waypoints.CandidateFinder と同じ find を持つ偽物
        def find(self, kind, origin, destination):
            calls.append(kind)  # 呼ばれたシーンを記録しておく
            return [Candidate(1, kind, "テストマート", 33.586, 130.385, 400.0, node=4)]

    app.dependency_overrides[get_candidate_finder] = FakeFinder

    response = client.get(
        "/api/route",
        params={"from": latlon(SOUTH), "to": latlon(EAST), "scenes": "convenience"},
    )

    assert response.status_code == 200
    assert calls == ["convenience"]
    waypoint = response.json()["waypoints"]["features"][0]["properties"]
    assert waypoint == {
        "layer": "waypoint",
        "order": 1,
        "scene": "convenience",
        "name": "テストマート",
        "area_m2": 400,
    }


def test_get_route_with_unknown_scene_is_400(client):
    """知らない練習シーンは 400 と日本語のメッセージになること。"""
    # 知らないシーンは候補を集める前に弾くので、ここでは find を持たない値でよい
    app.dependency_overrides[get_candidate_finder] = lambda: None

    response = client.get(
        "/api/route", params={"from": latlon(SOUTH), "to": latlon(EAST), "scenes": "drift"}
    )

    assert response.status_code == 400
    assert "練習シーンの指定が正しくありません" in response.json()["detail"]


# ===========================================================================
# 失敗したとき
# ===========================================================================


class FailingFinder:
    """候補を集めようとすると、決まった例外を投げる偽物。"""

    def __init__(self, error: Exception):
        self.error = error

    def find(self, kind, origin, destination):
        raise self.error


def test_get_route_when_candidates_cannot_be_read_is_503(client):
    """練習シーンの候補を読めない（DB が止まっている）ときは、503 と日本語の理由になること。

    担保すること: API が DB のライブラリの例外ではなく、CandidateSourceError だけで判断できること。
    """
    finder = FailingFinder(CandidateSourceError("DB に接続できません"))
    app.dependency_overrides[get_candidate_finder] = lambda: finder

    response = client.get(
        "/api/route",
        params={"from": latlon(SOUTH), "to": latlon(EAST), "scenes": "convenience"},
    )

    assert response.status_code == 503
    assert "練習シーンの候補地を読み込めませんでした" in response.json()["detail"]


def test_get_route_with_unexpected_error_is_500_with_japanese_detail(network):
    """想定外の例外（バグ）は、500 と日本語の {"detail": ...} になること。

    担保すること: 画面が、ほかのエラーと同じ形でメッセージを表示できること。
    内部の例外の文面（ここでは "バグ"）は利用者に見せないこと。
    TestClient は既定では、サーバーで起きた例外をテストにそのまま投げ直すので、
    raise_server_exceptions=False で、利用者が受け取る応答を確かめる。
    """
    app.dependency_overrides[get_network] = lambda: network
    app.dependency_overrides[get_candidate_finder] = lambda: FailingFinder(RuntimeError("バグ"))
    client = TestClient(app, raise_server_exceptions=False)

    response = client.get(
        "/api/route",
        params={"from": latlon(SOUTH), "to": latlon(EAST), "scenes": "convenience"},
    )
    app.dependency_overrides.clear()

    assert response.status_code == 500
    assert response.json() == {"detail": UNEXPECTED_ERROR_MESSAGE}
