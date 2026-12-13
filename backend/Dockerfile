# backend（FastAPI）の開発用イメージ。compose.yaml から使う。
FROM python:3.12-slim

# uv（Python のパッケージ管理）を公式イメージからコピーする。手元と同じバージョンにそろえる
COPY --from=ghcr.io/astral-sh/uv:0.12.8 /uv /uvx /bin/

WORKDIR /app

# 仮想環境は /app の外に作る。compose.yaml で /app/src などをマウントしても隠れないようにするため
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1

# 依存ライブラリだけを先に入れる。pyproject.toml と uv.lock が変わらない限り、
# この層はキャッシュが使われ、コードを変えてもイメージの作り直しが速い（Gemfile を先に COPY するのと同じ考え方）
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-install-project

COPY src ./src
RUN uv sync --frozen

EXPOSE 8000
# --reload-dir src：コードの変更だけを監視する（data/ の大きなファイルは監視しない）
CMD ["uv", "run", "--no-sync", "uvicorn", "saferoute.web.api:app", "--host", "0.0.0.0", "--port", "8000", "--reload", "--reload-dir", "src"]
