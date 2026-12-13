"""accidents（警察庁の事故データの読み取り）と、その CSV の読み込み・DB への保存のテスト。

[このファイルが担保すること]
- 度分秒をつなげた文字列（緯度9桁・経度10桁）を、正しく10進数の度にできること
  （ここを間違えると、すべての事故が別の場所に置かれてしまう）
- 形の違う値を、取り込み全体を止める例外ではなく AccidentParseError として知らせること
- CSV の1行から、使う項目（キー・日時・重大度・道路形状・位置）を正しく読み取り、元の行も残すこと
- Shift-JIS の CSV を、見出しの名前で読めること（年によって列の位置が違うため）
- 同じ事故を取り込み直しても件数が増えず、新しい値で上書きされること（DB が必要）
"""

from datetime import datetime

import pytest
from sqlalchemy import func, select

from saferoute.core.accidents import (
    COL_LAT,
    COL_LON,
    JST,
    AccidentParseError,
    dms_to_degrees,
    parse_row,
)
from saferoute.infra.accident_store import read_rows, upsert_accidents
from saferoute.infra.db import Accident

# ===========================================================================
# dms_to_degrees（度分秒 → 10進数）
# ===========================================================================


@pytest.mark.parametrize(
    ("text", "degree_digits", "expected"),
    [
        # 33度25分36.097秒 = 33 + 25/60 + 36.097/3600（2025年のデータの1行目）
        ("332536097", 2, 33 + 25 / 60 + 36.097 / 3600),
        # 130度32分16.925秒（経度は度が3桁）
        ("1303216925", 3, 130 + 32 / 60 + 16.925 / 3600),
        # 分・秒が 0 のとき、ちょうどの度になる
        ("330000000", 2, 33.0),
        # 59分59.999秒は、次の度の直前
        ("335959999", 2, 33 + 59 / 60 + 59.999 / 3600),
    ],
)
def test_dms_to_degrees(text, degree_digits, expected):
    """度・分・秒の桁を正しく切り出して、10進数の度にすること。

    1秒 ≈ 31m なので、秒の小数（ミリ秒）まで使えば数cm の精度になる。
    """
    assert dms_to_degrees(text, degree_digits) == pytest.approx(expected)


@pytest.mark.parametrize(
    "text",
    [
        "33253609",  # 1桁足りない
        "3325360970",  # 1桁多い
        "33253609a",  # 数字でない
        "336036097",  # 分が 60
        "332560000",  # 秒が 60.000
    ],
)
def test_dms_to_degrees_rejects_bad_value(text):
    """桁数・文字・範囲がおかしい値は AccidentParseError になること。"""
    with pytest.raises(AccidentParseError):
        dms_to_degrees(text, 2)


# ===========================================================================
# parse_row（CSV の1行 → AccidentRecord）
# ===========================================================================


def make_row(**overrides: str) -> dict[str, str]:
    """CSV の1行（見出し → 値）。値は実データと同じく、すべて文字列。

    見出しには全角スペースが入るので、定数（COL_LAT など）を使うか "\\u3000" で書く。
    """
    return {
        "資料区分": "1",
        "都道府県コード": "90",
        "警察署等コード": "101",
        "本票番号": "0042",
        "事故内容": "2",
        "死者数": "000",
        "負傷者数": "002",
        "道路形状": "01",
        "事故類型": "21",
        "発生日時　　年": "2025",
        "発生日時　　月": "03",
        "発生日時　　日": "07",
        "発生日時　　時": "18",
        "発生日時　　分": "05",
        COL_LAT: "332536097",
        COL_LON: "1303216925",
        "天候": "1",  # 使わない項目も raw に残ることを確かめるため
    } | overrides


def test_parse_row_reads_used_columns():
    """使う項目を、文字列のまま持つもの・数値にするもの・日時にするものに分けて読み取ること。"""
    record = parse_row(make_row(), year=2025)

    assert (record.pref_code, record.station_code, record.report_no) == ("90", "101", "0042")
    assert record.occurred_at == datetime(2025, 3, 7, 18, 5, tzinfo=JST)
    assert (record.severity, record.deaths, record.injuries) == (2, 0, 2)
    # コード値は先頭の 0 に意味があるので、数値にせず文字列のまま
    assert (record.road_shape, record.accident_type) == ("01", "21")
    assert record.lat == pytest.approx(33.42669, abs=1e-5)
    assert record.lon == pytest.approx(130.53804, abs=1e-5)
    assert record.raw["天候"] == "1"  # 使わない項目も残る


@pytest.mark.parametrize(
    "overrides",
    [
        {"発生日時　　月": "13"},  # ありえない月
        {"死者数": ""},  # 空
        {COL_LAT: "999999999"},  # 分・秒が範囲外
    ],
)
def test_parse_row_rejects_bad_row(overrides):
    """読み取れない行は AccidentParseError になること（取り込みでは数えて飛ばす）。"""
    with pytest.raises(AccidentParseError):
        parse_row(make_row(**overrides), year=2025)


def test_parse_row_rejects_missing_column():
    """必要な項目がない行（見出しが違う年など）も AccidentParseError になること。

    KeyError のまま外に出すと、取り込み全体が止まってしまう。
    """
    row = make_row()
    del row[COL_LAT]  # del は辞書からキーを消す（Ruby の hash.delete(key)）
    with pytest.raises(AccidentParseError):
        parse_row(row, year=2025)


# ===========================================================================
# read_rows（Shift-JIS の CSV → 辞書）
# ===========================================================================


def test_read_rows_reads_shift_jis_by_header(tmp_path):
    """Shift-JIS（cp932）の CSV を、見出しの名前で読めること。

    tmp_path は pytest が用意する一時ディレクトリ（テストが終わると片付く）。
    担保すること: 列の順番が違う年でも、同じ名前で値を取り出せること。
    """
    path = tmp_path / "honhyo.csv"
    # 列の順番をわざと入れ替えた2行のデータ
    path.write_text("本票番号,都道府県コード\n0001,90\n0002,40\n", encoding="cp932")

    rows = list(read_rows(path))

    assert rows == [
        {"本票番号": "0001", "都道府県コード": "90"},
        {"本票番号": "0002", "都道府県コード": "40"},
    ]


# ===========================================================================
# upsert_accidents（DB への保存。Docker の DB が必要）
# ===========================================================================


@pytest.mark.db
def test_upsert_accidents_overwrites_same_report(session):
    """同じ事故をもう一度保存すると、件数は増えずに値が上書きされること。

    担保すること: 警察庁がデータを修正したときに、同じ年を取り込み直せば反映されること。
    """
    first = parse_row(make_row(), year=2025)
    corrected = parse_row(make_row(**{"負傷者数": "003"}), year=2025)  # 負傷者数が修正された

    upsert_accidents(session, [first])
    upsert_accidents(session, [corrected])
    session.commit()

    assert session.scalar(select(func.count()).select_from(Accident)) == 1
    assert session.scalar(select(Accident.injuries)) == 3
    lon, lat = session.execute(select(func.ST_X(Accident.geom), func.ST_Y(Accident.geom))).one()
    assert (lon, lat) == (pytest.approx(first.lon), pytest.approx(first.lat))
