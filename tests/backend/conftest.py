"""Backend tests run against the synthetic release from fixtures/make_fixture.py.

Run:  uv run --no-project --python 3.12 --with-requirements backend/requirements.txt \
        --with-requirements tests/backend/requirements.txt pytest tests/backend -q
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).parent / "fixtures"))

_TMP = Path(tempfile.mkdtemp(prefix="gdsc-backend-tests-"))
os.environ["RELEASE_DIR"] = str(_TMP / "release")
os.environ["UPLOAD_DIR"] = str(_TMP / "uploads")
os.environ["BOARD_PEER_URL"] = ""
os.environ["CHAT_ANSWER_CACHE"] = "0"  # tests/backend/test_chat_cache.py turns it on per test
os.environ["CHAT_WARM_CACHE"] = "0"
os.environ["BOARD_DB_PATH"] = str(_TMP / "board.db")
os.environ["EVIDENCE_DB_PATH"] = str(_TMP / "evidence.db")
os.environ["EVIDENCE_PEER_URL"] = ""
os.environ.pop("PUBLIC_BASE_URL", None)

import make_fixture  # noqa: E402

make_fixture.build(_TMP / "release")


@pytest.fixture(scope="session")
def rel():
    import ocean_core
    ocean_core.reset()
    return ocean_core.get_release()


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from backend.api.main import app
    with TestClient(app) as c:
        yield c
