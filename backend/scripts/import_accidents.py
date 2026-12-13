"""警察庁の交通事故データ（本票）を、福岡県の分だけ DB に取り込む。

使い方（backend ディレクトリで。先に `docker compose up -d db` と `uv run alembic upgrade head`）:
  uv run python scripts/import_accidents.py                 # 2019〜2025年
  uv run python scripts/import_accidents.py --years 2024 2025

CSV がなければ backend/data/raw/accidents/ にダウンロードする（1年約60MB）。
同じ年を取り込み直しても、件数は増えない（同じ事故は上書き）。
"""

import argparse
import urllib.request
from collections import Counter
from itertools import batched
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from saferoute.config import DATA_DIR
from saferoute.core.accidents import (
    OPENDATA_URL,
    PREF_CODE_FUKUOKA,
    AccidentParseError,
    AccidentRecord,
    parse_row,
)
from saferoute.infra.accident_store import read_rows, upsert_accidents
from saferoute.infra.db import Accident, make_engine
from saferoute.infra.fetch import load_area

RAW_DIR = DATA_DIR / "raw" / "accidents"
YEARS = range(2019, 2026)  # 2019〜2025（range の終わりは含まない。Ruby の 2019...2026）
# 1回の INSERT にまとめる件数。PostgreSQL は1つの SQL に渡せる値が 65,535 個までなので、
# 1件あたり約16個 × 2,000件 = 約32,000個に抑える
BATCH_SIZE = 2000


def ensure_csv(year: int) -> Path:
    """その年の CSV のパスを返す。なければダウンロードする。"""
    path = RAW_DIR / f"honhyo_{year}.csv"
    if not path.exists():
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        url = OPENDATA_URL.format(year=year)
        print(f"  ダウンロード: {url}")
        # urlretrieve(URL, 保存先) は Ruby の URI.open(url) { |f| File.write(path, f.read) }
        urllib.request.urlretrieve(url, path)
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description="交通事故データ（福岡県）を DB に取り込む")
    # nargs="+"：1つ以上の値を並べて受け取る（--years 2024 2025）
    parser.add_argument("--years", type=int, nargs="+", default=list(YEARS))
    args = parser.parse_args()

    area = load_area()
    engine = make_engine()
    print(f"{'年':>4} {'福岡県':>8} {'読めない':>8} {'県境の外':>8} {'取り込み':>8}")
    for year in args.years:
        path = ensure_csv(year)
        # Counter は「数を数える辞書」。存在しないキーは 0 として扱える（Ruby の Hash.new(0)）
        counts: Counter[str] = Counter()
        records: list[AccidentRecord] = []
        for row in read_rows(path):
            if row.get("都道府県コード") != PREF_CODE_FUKUOKA:
                continue
            counts["福岡県"] += 1
            try:
                record = parse_row(row, year)
            except AccidentParseError:
                counts["読めない"] += 1
                continue
            # 都道府県コードは「管轄の警察」なので、県境の近くでは位置が県外のこともありうる
            if not area.contains(record.lat, record.lon):
                counts["県境の外"] += 1
                continue
            records.append(record)

        with Session(engine) as session:
            # batched(リスト, n) は n 件ずつに区切る（Ruby の each_slice(n)）。Python 3.12 から
            for batch in batched(records, BATCH_SIZE):
                counts["取り込み"] += upsert_accidents(session, batch)
            session.commit()
        print(
            f"{year:>4} {counts['福岡県']:>8,} {counts['読めない']:>8,} "
            f"{counts['県境の外']:>8,} {counts['取り込み']:>8,}"
        )

    with Session(engine) as session:
        total = session.scalar(select(func.count()).select_from(Accident))
        print(f"DB の accidents：{total:,} 件")


if __name__ == "__main__":
    main()
