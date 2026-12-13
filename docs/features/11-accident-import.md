# 11. 交通事故データの取り込み

| 項目 | 内容 |
|---|---|
| ファイル | [`accidents.py`](../../backend/src/saferoute/core/accidents.py)（1行の解釈）, [`accident_store.py`](../../backend/src/saferoute/infra/accident_store.py)（CSV の読み込み・DB への保存）, [`scripts/import_accidents.py`](../../backend/scripts/import_accidents.py) |
| 入力 | 警察庁「交通事故統計情報のオープンデータ」の本票 CSV（2019〜2025年、1年約60MB） |
| 出力 | DB の `accidents` テーブル（福岡県の 144,368件） |
| 主なライブラリ | 標準の `csv`・`urllib`、SQLAlchemy（PostgreSQL の upsert） |

## 目的

事故の多い交差点・道路を、ルートのリスクに反映するための元データを DB に入れます（設計書 [step3 §5](../design/step3.md)）。
この段階では「取り込むだけ」で、道路への割り当てとスコアへの反映は次の手順で行います。

出典：警察庁「交通事故統計情報のオープンデータ」（https://www.npa.go.jp/publications/statistics/koutsuu/opendata/index_opendata.html）を加工して作成

## 実行

```bash
docker compose up -d db
cd backend
uv run alembic upgrade head
uv run python scripts/import_accidents.py                  # 2019〜2025年（約1分）
uv run python scripts/import_accidents.py --years 2025     # 指定した年だけ
```

CSV がなければ `backend/data/raw/accidents/` にダウンロードします（git では管理しません）。ダウンロードは `infra/fetch.py` の `download_file` で、混雑・切断のときはやり直し、途中で切れたときは壊れたファイルを残しません（[例外処理の方針](../error-handling.md)）。

## 処理の流れ

```
年ごとに
  ensure_csv()    … CSV がなければダウンロード
  read_rows()     … Shift-JIS の CSV を1行ずつ「見出し → 値」の辞書に
    ↓ 都道府県コード 90（福岡）の行だけ
  parse_row()     … 使う項目を読み取り、度分秒 → 10進数（読めない行は数えて飛ばす）
    ↓ 県境のポリゴンの中か（TargetArea.contains）
  upsert_accidents() … 2,000件ずつ INSERT ... ON CONFLICT DO UPDATE
```

## 結果（2026-12-12）

| 年 | 福岡県の行 | 読めない | 県境の外 | 取り込み | うち死亡事故 |
|---|---|---|---|---|---|
| 2019 | 26,936 | 0 | 2 | 26,934 | 93 |
| 2020 | 21,495 | 0 | 0 | 21,495 | 91 |
| 2021 | 20,066 | 0 | 2 | 20,064 | 99 |
| 2022 | 19,868 | 0 | 1 | 19,867 | 72 |
| 2023 | 20,173 | 0 | 4 | 20,169 | 103 |
| 2024 | 18,473 | 0 | 1 | 18,472 | 90 |
| 2025 | 17,368 | 0 | 1 | 17,367 | 85 |
| 計 | 144,379 | 0 | 11 | **144,368** | 633 |

- 同じ年を取り込み直しても、件数は変わりません（上書きになる）。
- 「県境の外」は、都道府県コードが「管轄の警察」を表すためと考えられます（県境の近くの事故）。
- 道路形状の内訳：交差点 54,495件、単路 53,925件、交差点付近 23,886件、一般交通の場所（駐車場など）9,652件、カーブ 2,022件 ほか。
  次の手順の「交差点に割り当てるか、道路区間に割り当てるか」はこの値で分けます。
- 天神交差点の半径100m以内に87件。位置は県の範囲（北緯33.00〜33.97度、東経130.04〜131.19度）に収まっています。

## 主要なコード

### 度分秒 → 10進数（dms_to_degrees）

```python
def dms_to_degrees(text: str, degree_digits: int) -> float:
    expected = degree_digits + 2 + 5
    if len(text) != expected or not text.isdigit():
        raise AccidentParseError(...)
    degrees = int(text[:degree_digits])
    minutes = int(text[degree_digits : degree_digits + 2])
    seconds = int(text[degree_digits + 2 :]) / 1000
    if minutes >= 60 or seconds >= 60:
        raise AccidentParseError(...)
    return degrees + minutes / 60 + seconds / 3600
```

$$
\text{度} = d + \frac{m}{60} + \frac{s}{3600}
\qquad \text{例：} 332536097 \rightarrow 33 + \frac{25}{60} + \frac{36.097}{3600} = 33.42669^\circ
$$

- 緯度は度が2桁（`33`）、経度は3桁（`130`）なので、桁数を引数で受け取ります。
- 秒は小数点なしの5桁（`36097` = 36.097秒）。1秒 ≈ 31m なので、ミリ秒まで使えば数cm の精度です。
- **純粋関数**にして、桁の切り出しと範囲のチェックをテストで確かめています。ここを間違えると、すべての事故が別の場所に置かれてしまうためです。

### 1行の読み取り（parse_row）

- **列の位置ではなく見出しの名前で読みます。** 2019〜2021年は58項目、2022年以降は68項目で、列の位置が年によって違うためです（使う項目の名前はすべての年で同じ）。
- 見出しには全角スペースが入っています（`"発生日時　　年"`）。定数（`COL_YEAR` など）にまとめ、打ち間違いを防いでいます。
- コード値（道路形状 `"01"` など）は、先頭の0に意味があるので文字列のまま持ちます。
- 項目がない・数値でない・日付がありえない行は、`KeyError` や `ValueError` を `AccidentParseError` にまとめて投げます。取り込みでは数えて飛ばすので、1行のせいで全体が止まりません（実データでは0件でした）。

### 保存（upsert_accidents）

```python
statement = insert(Accident).values(values)
updated = {column: statement.excluded[column] for column in values[0] if column not in KEY}
session.execute(statement.on_conflict_do_update(constraint="uq_accidents_report", set_=updated))
```

| 書き方 | 意味 | Rails での近いもの |
|---|---|---|
| `insert(...).on_conflict_do_update(...)` | 一意制約にぶつかったら更新する（PostgreSQL の upsert） | `upsert_all(..., unique_by:)` |
| `statement.excluded[列]` | 今回入れようとした値（SQL の `EXCLUDED`） | — |
| `func.ST_MakePoint(経度, 緯度)` | SQL の関数をそのまま書く | `Arel::Nodes::NamedFunction` |

- 警察庁は、後から新しい事実が分かるとデータを修正することがあります。取り込み直せば反映されるよう、上書きにしています。
- PostgreSQL は1つの SQL に渡せる値が 65,535 個までなので、2,000件ずつ（1件あたり約16個）に分けて送ります。
- CSV は `yield` で1行ずつ読み、ファイル全体（約60MB）を一度にメモリに載せません。

## テスト

[`test_accidents.py`](../../backend/tests/test_accidents.py)（16件）：

| 対象 | 確かめること |
|---|---|
| `dms_to_degrees` | 緯度・経度の変換（実データの値、0分0秒、59分59.999秒）、桁数・文字・範囲の誤り |
| `parse_row` | 使う項目の読み取り（文字列のまま／数値／日時）、元の行が残ること、読めない行・項目がない行 |
| `read_rows` | Shift-JIS の CSV を、列の順番が違っても見出しの名前で読めること |
| `upsert_accidents`（DB が必要） | 同じ事故を保存し直すと、件数は増えずに値が上書きされること |
