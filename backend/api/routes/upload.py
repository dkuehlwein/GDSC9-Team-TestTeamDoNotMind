"""POST /api/upload - accept a GeoJSON FeatureCollection and return it for immediate
map rendering, with an upload id and data-quality findings.

GeoJSON is the ONLY supported format; other files get a clear error. Limits: 5 MB and
5,000 features. Each upload is stored on its own under a temp dir for 24 h; there is no
shared list, so parallel users never see each other's data.
"""
from __future__ import annotations

import anyio
from fastapi import APIRouter, File, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from ocean_core import OceanError, get_release
from ocean_core import uploads as up

router = APIRouter(prefix="/api", tags=["upload"])
# A 5 MB upload peaks at roughly 50 MB of Python objects while it is parsed and checked. The
# task has 512 MB, so only a few run at once; the rest wait their turn instead of risking an
# out-of-memory restart (which would drop every visitor's session).
MAX_PARALLEL_UPLOADS = 2
_UPLOAD_SLOTS = anyio.CapacityLimiter(MAX_PARALLEL_UPLOADS)


def _known_iso3() -> set[str] | None:
    try:
        rel = get_release()
    except OceanError:
        return None  # no release: skip the ISO3 check, keep the other checks
    codes = {c for u in rel.units.values() for c in (u.sovereigns + u.territories)}
    codes.update(p.iso3 for p in rel.places.values() if p.iso3)
    return codes


def _process(filename: str, raw: bytes) -> dict:
    features = up.parse_geojson(filename, raw)
    quality = up.quality_check(features, _known_iso3())
    return up.store_upload(filename, features, quality)


@router.post("/upload")
async def upload_dataset(file: UploadFile = File(..., description="GeoJSON FeatureCollection (.geojson/.json)")):
    """Accept a GeoJSON FeatureCollection and echo it back for immediate map rendering."""
    async with _UPLOAD_SLOTS:
        raw = await file.read(up.MAX_BYTES + 1)
        rec = await run_in_threadpool(_process, file.filename or "", raw)
    n = rec["feature_count"]
    issues = rec["quality"]["issue_count"]
    return JSONResponse(status_code=200, content={
        "status": "ok",
        "upload_id": rec["upload_id"],
        "message": (f"Uploaded '{rec['filename']}' successfully: {n} feature(s) added to the map."
                    + (f" {issues} data-quality issue(s) flagged." if issues else "")),
        "feature_count": n,
        "expires": rec["expires"],
        "limits": {"max_bytes": up.MAX_BYTES, "max_features": up.MAX_FEATURES, "formats": ["GeoJSON"]},
        "quality": rec["quality"],
        "untrusted_content_note": up.UNTRUSTED_NOTE,
        "geojson": rec["geojson"],
    })


@router.get("/upload")
def list_uploaded_dataset(upload_id: str | None = Query(None, description="Id returned by POST /api/upload")) -> dict:
    """One upload's features. Without an id: an empty collection (uploads are never shared)."""
    if not upload_id:
        return {"type": "FeatureCollection", "features": [],
                "note": "Uploads are private to the uploader; pass ?upload_id=<id> from POST /api/upload."}
    return up.load_upload(upload_id)["geojson"]


@router.get("/upload/{upload_id}")
def get_upload(upload_id: str) -> dict:
    rec = up.load_upload(upload_id)
    return {k: rec[k] for k in ("upload_id", "filename", "created", "expires", "feature_count", "quality")} | {
        "untrusted_content_note": up.UNTRUSTED_NOTE, "geojson": rec["geojson"]}
