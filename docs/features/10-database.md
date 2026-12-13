# 10. データベースと開発環境（Docker Compose）

| 項目 | 内容 |
|---|---|
| ファイル | [`compose.yaml`](../../compose.yaml), [`Dockerfile`](../../backend/Dockerfile), [`db.py`](../../backend/src/saferoute/infra/db.py), [`alembic.ini`](../../backend/alembic.ini), [`migrations/`](../../backend/migrations/env.py) |
| 入力 | 環境変数 `DATABASE_URL`（省略時は `localhost:5432` の `saferoute`） |
| 出力 | PostgreSQL 17 + PostGIS 3.5 の DB と、その中のテーブル（`accidents`、`road_nodes`、`road_edges`、`accident_assignments`、`practice_spots`） |
| 主なライブラリ | SQLAlchemy 2.1, GeoAlchemy2, Alembic, psycopg 3 |

## 目的

**記録・集計するデータ**（交通事故データ、今後はルートやドライブの記録など）を DB に置くための土台です。
ルート探索用の道路グラフは、速さを優先して今までどおりファイル＋メモリに置きます。
置き場所の分け方と理由は [設計書 step3 §5.4](../design/step3.md) にあります。

## 起動

```bash
docker compose up -d                      # db と backend を起動（初回は backend のイメージ作成に数分）
docker compose exec backend uv run --no-sync alembic upgrade head   # テーブルを最新の状態に
```

| サービス | 中身 | ポート |
|---|---|---|
| `db` | PostgreSQL 17 + PostGIS 3.5（`imresamu/postgis:17-3.5`） | 5432 |
| `backend` | FastAPI（uvicorn、`--reload`）。`backend/src` などをマウントしているので、保存すると再起動する | 8000 |

- frontend は今までどおり手元で `npm run dev` します（Vite の proxy の転送先 `localhost:8000` は同じ）。
- backend は手元で `uv run` しても動きます。そのときは `localhost:5432` の DB に接続します。
- 道路データのキャッシュ（`backend/data/`）はマウントして使い回すので、初回46分の取得をコンテナでやり直すことはありません。

### イメージの選択

公式の `postgis/postgis` には **arm64（Apple Silicon）版がありません**（`docker pull` で `no matching manifest for linux/arm64` になる）。
PostGIS の Docker イメージの保守者が公開している、複数の CPU に対応した `imresamu/postgis` を使っています。

## 主要なコード

### 接続とモデル（db.py）

```python
DEFAULT_DATABASE_URL = "postgresql+psycopg://saferoute:saferoute@localhost:5432/saferoute"

def make_engine(url: str | None = None) -> Engine:
    return create_engine(url or database_url())   # database_url() は環境変数 DATABASE_URL を優先

class Base(DeclarativeBase):
    pass

class Accident(Base):
    __tablename__ = "accidents"
    __table_args__ = (
        UniqueConstraint("year", "pref_code", "station_code", "report_no", name="uq_accidents_report"),
        Index("ix_accidents_geom", "geom", postgresql_using="gist"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    year: Mapped[int]
    pref_code: Mapped[str] = mapped_column(String(2))
    ...
    geom: Mapped[WKBElement] = mapped_column(Geometry("POINT", srid=SRID, spatial_index=False))
    raw: Mapped[dict[str, Any]] = mapped_column(JSONB)
```

| 書き方 | 意味 | Ruby / Rails での近いもの |
|---|---|---|
| `create_engine(url)` | DB への接続の入口（接続プールを持つ） | `database.yml` ＋ 接続 |
| `class Accident(Base)` | テーブルと対応するモデル | `class Accident < ApplicationRecord` |
| `Mapped[int]` | 列の型（型ヒントから列の型が決まる） | `schema.rb` の `t.integer` |
| `UniqueConstraint(...)` | 複数の列の組み合わせで一意 | `add_index ..., unique: true` |
| `Geometry("POINT", srid=4326)` | PostGIS の点（緯度経度） | activerecord-postgis-adapter の `st_point` |
| `JSONB` | JSON をそのまま保存できる列 | `t.jsonb` |

- **Rails と違い、列はモデルに明示的に書きます**（DB から自動で読み込まない）。モデルとマイグレーションの両方に書くことになるので、食い違いは `alembic check` で確かめます。
- `raw` には CSV の元の行をまるごと入れます。年によって項目が違うので、今は使わない項目も捨てずに残すためです。
- コード値（道路形状 `"01"` など）は、先頭の0に意味があるので文字列のまま持ちます。

### マイグレーション（migrations/versions/0001_create_accidents.py）

```python
def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    op.create_table("accidents", sa.Column("id", sa.Integer, primary_key=True), ...)
    op.create_index("ix_accidents_geom", "accidents", ["geom"], postgresql_using="gist")

def downgrade() -> None:
    op.drop_index("ix_accidents_geom", table_name="accidents")
    op.drop_table("accidents")
```

| コマンド | 意味 | Rails |
|---|---|---|
| `uv run alembic upgrade head` | 最新の状態までテーブルを作る・変える | `rails db:migrate` |
| `uv run alembic downgrade -1` | 1つ前に戻す | `rails db:rollback` |
| `uv run alembic check` | モデルとマイグレーションに差がないかを確かめる | — |

- 自動生成（`--autogenerate`）ではなく手で書いています。PostGIS の拡張機能と空間インデックスを、何をしているか読める形で明示するためです。
- PostGIS のイメージは、住所検索（tiger）などの拡張機能のテーブルを最初から作っています。`env.py` の `include_object` で「DB にだけあるもの」を比べる対象から外さないと、`alembic check` がそれらを削除しようとします。

### テスト用のデータベース

DB のコンテナを初めて起動したときに、[`20-create-test-db.sql`](../../backend/docker/initdb/20-create-test-db.sql) がテスト用の `saferoute_test` を作ります。
テストは本番用の `saferoute` には触りません。

- ディレクトリごと `/docker-entrypoint-initdb.d` にマウントすると、イメージが持つ PostGIS の初期化スクリプトが隠れてしまうので、ファイル単位でマウントしています。
- 初期化スクリプトは**データのボリュームが空のときだけ**実行されます。作り直すときは `docker compose down -v` でボリュームを消します。

## テスト

[`test_db.py`](../../backend/tests/test_db.py)（4件、`db` の印付き）：

| テスト | 担保すること |
|---|---|
| マイグレーションでテーブルと空間インデックスができる | `alembic upgrade head` だけで取り込みの準備がそろう |
| 保存した点の経度・緯度が元のまま | PostGIS の (X=経度, Y=緯度) の順を取り違えていない |
| 「◯m 以内」の検索がメートル単位で働く | 3b の割り当て（交差点から ◯m 以内）の前提 |
| 同じ事故を二重に登録できない | 同じ年を取り込み直しても件数が倍にならない |

- DB に接続できないときは、このファイルのテストだけ飛ばします（`pytest.skip`）。
- `uv run pytest -m "not db"` で、DB を使うテストを除いて実行できます。
- コンテナの中でも同じテストが通ることを確かめています（`TEST_DATABASE_URL` を `db:5432` に向ける）。
