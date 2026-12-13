"""Alembic がマイグレーションを実行するときに読み込む設定。

接続先は次の順で決める:
  1. コードから渡された URL（テストで、テスト用のデータベースを指定するとき）
  2. 環境変数 DATABASE_URL（コンテナの中）
  3. 既定値（手元から localhost:5432 の saferoute）
"""

from logging.config import fileConfig

from alembic import context

from saferoute.infra.db import Base, make_engine

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# モデルの定義（Base.metadata）。`alembic revision --autogenerate` で差分を調べるときに使う
target_metadata = Base.metadata


def include_object(obj, name, type_, reflected, compare_to) -> bool:
    """autogenerate・alembic check で比べる対象を、自分のモデルにあるものだけに絞る。

    PostGIS のイメージは、住所検索（tiger）などの拡張機能のテーブルを最初から作っている。
    「DB にだけあって、モデルにはないもの」（reflected=True で compare_to=None）を
    比べる対象から外さないと、    それらを削除するマイグレーションが提案されてしまう。
    """
    return not (reflected and compare_to is None)


def run_migrations_online() -> None:
    # get_main_option は alembic.ini の [alembic] の値、またはコードから設定した値を読む
    engine = make_engine(config.get_main_option("sqlalchemy.url"))
    # `with A as a:` は、ブロックを抜けると自動で後片付け（接続を閉じる）をする
    # （Ruby の File.open(...) { |f| ... } と同じ考え方）
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=include_object,
        )
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
