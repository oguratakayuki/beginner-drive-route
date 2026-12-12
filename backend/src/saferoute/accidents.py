"""警察庁「交通事故統計情報のオープンデータ」（本票）の読み取りと、DB への保存。

設計書 step3 §5.1・§5.2 の①（取り込み）に当たる。データの形（2019〜2025年で確認）:
  - CSV、Shift-JIS（cp932）、見出し行あり。値はすべて固定長の文字列（先頭の 0 に意味がある）
  - 年によって項目の数が違う（2019〜2021年は58項目、2022年以降は68項目）ので、
    列の位置ではなく見出しの名前で読む
  - 位置は世界測地系の度分秒を数字だけつなげた文字列（緯度9桁・経度10桁）

出典：警察庁「交通事故統計情報のオープンデータ」
（https://www.npa.go.jp/publications/statistics/koutsuu/opendata/index_opendata.html）を加工して作成
"""

import csv
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from saferoute.db import SRID, Accident

# 年ごとの本票の URL。{year} に 2019〜2025 が入る
OPENDATA_URL = (
    "https://www.npa.go.jp/publications/statistics/koutsuu/opendata/{year}/honhyo_{year}.csv"
)
CSV_ENCODING = "cp932"  # Shift-JIS（Windows の拡張文字を含む版）
PREF_CODE_FUKUOKA = "90"  # コード表「都道府県」より
JST = ZoneInfo("Asia/Tokyo")

# 見出しの名前。"　" は全角スペース（見出しの中に全角スペースが入っている）
COL_PREF = "都道府県コード"
COL_STATION = "警察署等コード"
COL_REPORT = "本票番号"
COL_SEVERITY = "事故内容"
COL_DEATHS = "死者数"
COL_INJURIES = "負傷者数"
COL_ROAD_SHAPE = "道路形状"
COL_ACCIDENT_TYPE = "事故類型"
COL_YEAR = "発生日時　　年"
COL_MONTH = "発生日時　　月"
COL_DAY = "発生日時　　日"
COL_HOUR = "発生日時　　時"
COL_MINUTE = "発生日時　　分"
COL_LAT = "地点　緯度（北緯）"
COL_LON = "地点　経度（東経）"

# 緯度は「度」が2桁（33）、経度は3桁（130）
LAT_DEGREE_DIGITS = 2
LON_DEGREE_DIGITS = 3


class AccidentParseError(ValueError):
    """CSV の1行が想定した形になっていない（取り込みでは数えて飛ばす）。"""


def dms_to_degrees(text: str, degree_digits: int) -> float:
    """度分秒を数字だけつなげた文字列を、10進数の度にする。

        "332536097"（緯度） → 33度 25分 36.097秒 → 33 + 25/60 + 36.097/3600 = 33.42669...

    形：度（degree_digits 桁）＋ 分（2桁）＋ 秒（整数2桁＋小数3桁、小数点なし）。
    """
    expected = degree_digits + 2 + 5
    # isdigit() は「すべて数字か」（Ruby の match?(/\A\d+\z/)）
    if len(text) != expected or not text.isdigit():
        raise AccidentParseError(f"度分秒は {expected} 桁の数字です: {text!r}")
    # text[a:b] は a 文字目から b 文字目の手前まで（Ruby の text[a...b]）
    degrees = int(text[:degree_digits])
    minutes = int(text[degree_digits : degree_digits + 2])
    seconds = int(text[degree_digits + 2 :]) / 1000  # 36097 → 36.097
    if minutes >= 60 or seconds >= 60:
        raise AccidentParseError(f"分・秒は 60 未満です: {text!r}")
    return degrees + minutes / 60 + seconds / 3600


@dataclass(frozen=True)
class AccidentRecord:
    """CSV の1行を、使う形に読み取ったもの（DB の accidents テーブルの1行に対応）。"""

    year: int  # データの年（ファイルの年）
    pref_code: str
    station_code: str
    report_no: str
    occurred_at: datetime  # 日本時間
    severity: int  # 1=死亡, 2=負傷
    deaths: int
    injuries: int
    road_shape: str
    accident_type: str
    lat: float
    lon: float
    raw: dict[str, str]  # 元の行（見出し → 値）


def parse_row(row: dict[str, str], year: int) -> AccidentRecord:
    """CSV の1行（見出し → 値の辞書）を AccidentRecord にする。

    形が違う行は AccidentParseError にする（KeyError や ValueError をそのまま外に出さない）。
    """
    try:
        occurred_at = datetime(
            int(row[COL_YEAR]),
            int(row[COL_MONTH]),
            int(row[COL_DAY]),
            int(row[COL_HOUR]),
            int(row[COL_MINUTE]),
            tzinfo=JST,
        )
        return AccidentRecord(
            year=year,
            pref_code=row[COL_PREF],
            station_code=row[COL_STATION],
            report_no=row[COL_REPORT],
            occurred_at=occurred_at,
            severity=int(row[COL_SEVERITY]),
            deaths=int(row[COL_DEATHS]),
            injuries=int(row[COL_INJURIES]),
            road_shape=row[COL_ROAD_SHAPE],
            accident_type=row[COL_ACCIDENT_TYPE],
            lat=dms_to_degrees(row[COL_LAT], LAT_DEGREE_DIGITS),
            lon=dms_to_degrees(row[COL_LON], LON_DEGREE_DIGITS),
            # dict(row) でコピーを取る（呼び出し側の辞書を後から変えられても影響しないように）
            raw=dict(row),
        )
    # 複数の例外をまとめて捕まえるときはタプルで書く（Ruby の rescue KeyError, ValueError）。
    # AccidentParseError は ValueError の子なので、dms_to_degrees の例外もここで受ける。
    except (KeyError, ValueError) as error:
        raise AccidentParseError(f"読み取れない行です: {error}") from error


def read_rows(path: Path) -> Iterator[dict[str, str]]:
    """CSV を1行ずつ「見出し → 値」の辞書として返す。

    Iterator を返す関数（yield を使う関数）は、呼び出し側が for で回したときに1行ずつ読む。
    ファイル全体（約60MB）を一度にメモリに載せない（Ruby の Enumerator / CSV.foreach と同じ）。
    newline="" は csv モジュールの決まりごと（改行の扱いを csv に任せる）。
    """
    with open(path, encoding=CSV_ENCODING, newline="") as f:
        # DictReader は1行目を見出しとして、各行を {見出し: 値} の辞書にする
        # （Ruby の CSV.foreach(path, headers: true) の row.to_h）
        yield from csv.DictReader(f)


def upsert_accidents(session: Session, records: Iterable[AccidentRecord]) -> int:
    """事故を DB に保存する。同じ事故（年・都道府県・警察署・本票番号）があれば上書きする。

    INSERT ... ON CONFLICT DO UPDATE（PostgreSQL の upsert）を使う。
    Rails の upsert_all(..., unique_by: :uq_accidents_report) に相当する。
    戻り値は渡した件数。commit は呼び出し側で行う。
    """
    values = [
        {
            "year": r.year,
            "pref_code": r.pref_code,
            "station_code": r.station_code,
            "report_no": r.report_no,
            "occurred_at": r.occurred_at,
            "severity": r.severity,
            "deaths": r.deaths,
            "injuries": r.injuries,
            "road_shape": r.road_shape,
            "accident_type": r.accident_type,
            # PostGIS の点。ST_MakePoint は (経度, 緯度) の順
            "geom": func.ST_SetSRID(func.ST_MakePoint(r.lon, r.lat), SRID),
            "raw": r.raw,
        }
        for r in records
    ]
    if not values:
        return 0
    statement = insert(Accident).values(values)
    # excluded は「今回入れようとした値」（SQL の EXCLUDED）。キー以外の列をすべて新しい値にする
    updated = {
        column: statement.excluded[column]
        for column in values[0]
        if column not in ("year", "pref_code", "station_code", "report_no")
    }
    session.execute(statement.on_conflict_do_update(constraint="uq_accidents_report", set_=updated))
    return len(values)
