"""fetch（OSM・事故データのダウンロード）のやり直しと保存のテスト。

[このファイルが担保すること]
- 混雑（502 など）・接続できない・応答がないときは、待ち時間を倍にしながらやり直すこと
- 404 のような、やり直しても変わらないエラーは、すぐに例外にすること
- 決めた回数を試してもだめなら、例外にすること
- 途中で失敗しても、壊れたファイル（途中までのファイル・一時ファイル）を残さないこと
  （残ると、次の実行で「もう取得済み」と判断して、途中までのデータを使ってしまう）

本物の通信はしない。requests.request と time.sleep を、テストの間だけ偽物に差し替える
（monkeypatch。RSpec の allow(...).to receive に近い）。道路グラフの取得（OSMnx）は対象外。
"""

import pytest
import requests

import saferoute.infra.fetch as fetch
from saferoute.infra.fetch import MAX_ATTEMPTS, download_file, download_spot_elements


def response(status: int, body: bytes = b"") -> requests.Response:
    """requests の応答を手で作る（本物の Response に、状態コードと中身だけ入れる）。"""
    r = requests.Response()
    r.status_code = status
    r.url = "https://example.test/data"
    r._content = body  # 先頭の _ は「内部用」の慣習。テストなので直接入れている
    r._content_consumed = True  # 中身を読み終えた扱いにして、iter_content でも返せるようにする
    return r


@pytest.fixture
def server(monkeypatch):
    """requests.request を、決めた順に結果を返す偽物にする。

    結果のリストに例外を入れると、その回は例外を投げる（接続できない、など）。
    待った秒数は waits に記録する（実際には待たない）。
    """
    calls = {"results": [], "waits": []}

    def fake_request(method, url, **kwargs):
        result = calls["results"].pop(0)  # 先頭から1つ取り出す（Ruby の shift）
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(fetch.requests, "request", fake_request)
    monkeypatch.setattr(fetch.time, "sleep", calls["waits"].append)
    return calls


def test_retries_busy_and_connection_errors_then_saves(server, tmp_path):
    """混雑（502）→ 接続できない → 成功、の順なら、待ち時間を倍にしながら3回目で保存すること。"""
    server["results"] = [
        response(502),
        requests.ConnectionError("接続できません"),
        response(200, b'{"elements": []}'),
    ]
    path = tmp_path / "spots.json"

    download_spot_elements(path)

    assert path.read_bytes() == b'{"elements": []}'
    assert server["waits"] == [30, 60]


def test_does_not_retry_not_found(server, tmp_path):
    """404 はやり直しても変わらないので、すぐに例外にし、ファイルを作らないこと。"""
    server["results"] = [response(404)]
    path = tmp_path / "honhyo_2030.csv"

    with pytest.raises(requests.HTTPError):
        download_file("https://example.test/honhyo_2030.csv", path)

    assert server["waits"] == []
    assert list(tmp_path.iterdir()) == []


def test_gives_up_after_max_attempts(server, tmp_path):
    """MAX_ATTEMPTS 回とも応答がなければ、例外にすること（ずっと待ち続けない）。"""
    server["results"] = [requests.Timeout("応答がありません")] * MAX_ATTEMPTS
    path = tmp_path / "spots.json"

    with pytest.raises(requests.Timeout):
        download_spot_elements(path)

    assert len(server["waits"]) == MAX_ATTEMPTS - 1  # 最後の回の後は待たない
    assert list(tmp_path.iterdir()) == []


def test_interrupted_download_leaves_no_file(server, tmp_path, monkeypatch):
    """受け取っている途中で接続が切れたら、途中までのファイルも一時ファイルも残さないこと。

    担保すること: 次の実行で、途中までの CSV を「取得済み」として使わないこと。
    """

    def broken_chunks(self, chunk_size):
        # yield を使う関数は、値を1つずつ返す（Ruby の Enumerator）。2つ目の途中で切れる
        yield b"header\n"
        raise requests.ConnectionError("途中で切れました")

    server["results"] = [response(200)]
    monkeypatch.setattr(requests.Response, "iter_content", broken_chunks)
    path = tmp_path / "honhyo_2025.csv"

    with pytest.raises(requests.ConnectionError):
        download_file("https://example.test/honhyo_2025.csv", path)

    assert list(tmp_path.iterdir()) == []


def test_download_file_saves_all_chunks(server, tmp_path):
    """成功したら、全部を本来の名前で保存し、一時ファイルを残さないこと。"""
    server["results"] = [response(200, b"a,b\n1,2\n")]
    path = tmp_path / "raw" / "honhyo_2025.csv"  # 保存先のフォルダがなくても作る

    download_file("https://example.test/honhyo_2025.csv", path)

    assert path.read_bytes() == b"a,b\n1,2\n"
    assert [p.name for p in path.parent.iterdir()] == ["honhyo_2025.csv"]
