"""End-to-end check: serve the real app (release/ + frontend/dist) in-process and run
the Playwright suite against it. Exits with Playwright's status.

    uv run --no-project --python 3.12 --with-requirements backend/requirements.txt python tests/e2e_local.py
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("RELEASE_DIR", str(ROOT / "release"))
sys.path.insert(0, str(ROOT))

PORT = int(os.environ.get("E2E_PORT", "8766"))
WORKERS = int(os.environ.get("E2E_WORKERS", str(min(4, max(2, (os.cpu_count() or 2) // 2)))))
BASE = f"http://127.0.0.1:{PORT}"


def main() -> int:
    server_env = dict(os.environ, PYTHONPATH=str(ROOT), RELEASE_DIR=os.environ["RELEASE_DIR"])
    # A fresh evidence record per run: the default /tmp/gdsc-board/evidence.db outlives the run,
    # so a second run's Research Lab review hits 409 (already reviewed) and the test fails.
    tmp = tempfile.mkdtemp(prefix="e2e-evidence-")
    server_env.setdefault("EVIDENCE_DB_PATH", str(Path(tmp) / "evidence.db"))
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "backend.api.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(PORT),
            "--workers",
            str(WORKERS),
            "--log-level",
            "warning",
        ],
        cwd=ROOT,
        env=server_env,
    )
    try:
        for _ in range(60):
            if proc.poll() is not None:
                print("server exited early")
                return 2
            try:
                if urllib.request.urlopen(BASE + "/health", timeout=1).status == 200:
                    break
            except OSError:
                time.sleep(0.5)
        else:
            print("server did not start")
            return 2
        for path in ["/health", "/api/indicators?place_id=country:BRA", "/stats/summary"]:
            print(path, urllib.request.urlopen(BASE + path).read()[:200])
        env = dict(os.environ, BASE_URL=BASE)
        pw_cli = ROOT / "tests" / "frontend" / "node_modules" / "@playwright" / "test" / "cli.js"
        if pw_cli.is_file():
            args = [shutil.which("node") or "node", str(pw_cli), "test", "--reporter=line", *sys.argv[1:]]
        else:
            args = [shutil.which("npx") or "npx", "playwright", "test", "--reporter=line", *sys.argv[1:]]
        return subprocess.call(args, cwd=ROOT / "tests" / "frontend", env=env)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
