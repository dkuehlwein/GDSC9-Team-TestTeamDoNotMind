"""Smoke test: agent registration inside the real solution app (route order vs. the static '/' mount).

Run:  PYTHONPATH=. BOARD_PEER_URL= BOARD_DB_PATH=/tmp/board-smoke.db uv run --no-project --python 3.12 \
        --with-requirements backend/requirements.txt --with 'httpx<0.28' python tests/board/smoke_full_app.py
"""
from fastapi.testclient import TestClient

from backend.api.main import app

with TestClient(app) as c:  # runs startup events, incl. board sync
    reg = c.post("/board/register", json={"team": "Smoke Team", "handle": "smoke-agent"})
    checks = {
        "GET /health": c.get("/health").status_code,
        "GET / (frontend)": c.get("/").status_code,
        "POST /board/register": reg.status_code,
        "GET /board/me": c.get("/board/me", headers={"Authorization": f"Bearer {reg.json().get('token')}"}).status_code,
        "POST /board/mcp (gone)": c.post("/board/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code,
    }
for k, v in checks.items():
    print(f"{k:<24} {v}")
assert checks["GET /health"] == 200 and checks["GET / (frontend)"] == 200
assert checks["POST /board/register"] == 201 and checks["GET /board/me"] == 200
assert checks["POST /board/mcp (gone)"] in (404, 405)
print("OK")
