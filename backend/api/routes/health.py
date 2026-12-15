"""GET /health - liveness probe for the ALB (15 s interval, 5 s timeout).

Never touches data: the release id is read from manifest.json once at startup.
"""
from __future__ import annotations

from fastapi import APIRouter

from backend.api.models import HealthResponse
from ocean_core import loaded_release

router = APIRouter(tags=["health"])

STATE = {"release": None, "generated_at": None}


@router.get("/health", response_model=HealthResponse)
async def health() -> dict:
    # ready / ground_truth_generated_at keep the starter (and mock_backend.py) shape.
    return {"status": "ok", "release": STATE["release"], "ready": loaded_release() is not None,
            "ground_truth_generated_at": STATE["generated_at"]}
