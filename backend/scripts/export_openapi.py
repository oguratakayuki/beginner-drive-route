"""API の仕様（OpenAPI）を frontend/openapi.json に書き出す。

frontend の型（frontend/src/api/schema.ts）は、このファイルから自動で作る（npm run gen:api）。
API の応答の型（web/schemas.py）を変えたら、次の2つを実行して、両方をコミットする:
  cd backend && uv run python scripts/export_openapi.py
  cd frontend && npm run gen:api
CI は同じことをして、コミットされたファイルと違えば失敗にする（作り直し忘れに気づくため）。

サーバーを起動せずに、FastAPI のアプリから仕様だけを取り出す（道路グラフも読まない）。
"""

import json
from pathlib import Path

from saferoute.web.api import app

# このファイル（backend/scripts/）から見た frontend/openapi.json
# Path(__file__) はこのファイル自身のパス（Ruby の __FILE__）。parents[2] は2つ上のフォルダ
OUTPUT = Path(__file__).resolve().parents[2] / "frontend" / "openapi.json"


def main() -> None:
    # app.openapi() は、エンドポイントと型ヒントから組み立てた仕様（/openapi.json と同じ中身）
    text = json.dumps(app.openapi(), ensure_ascii=False, indent=2) + "\n"
    OUTPUT.write_text(text, encoding="utf-8")
    print(f"{OUTPUT} を書き出しました")


if __name__ == "__main__":
    main()
