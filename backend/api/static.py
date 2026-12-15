"""Static release files (/tiles, /stac) with HTTP Range + Cache-Control, and the UI at /."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from ocean_core import release_dir

REPO = Path(__file__).resolve().parents[2]
TILE_CACHE = "public, max-age=86400, stale-while-revalidate=604800"
STAC_CACHE = "public, max-age=300"
MEDIA = {".pmtiles": "application/vnd.pmtiles", ".json": "application/json", ".geojson": "application/geo+json",
         ".parquet": "application/vnd.apache.parquet"}

router = APIRouter(include_in_schema=False)


def _safe_file(sub: str, rel_path: str) -> Path:
    base = (release_dir() / sub).resolve()
    p = (base / rel_path).resolve()
    if not p.is_relative_to(base) or not p.is_file():
        raise HTTPException(404, f"/{sub}/{rel_path} not found")
    return p


def _serve(sub: str, path: str, cache: str) -> FileResponse:
    p = _safe_file(sub, path)
    # Starlette's FileResponse answers Range requests (206 + Content-Range) itself.
    return FileResponse(p, media_type=MEDIA.get(p.suffix, "application/octet-stream"),
                        headers={"Cache-Control": cache, "Access-Control-Allow-Origin": "*",
                                 "Access-Control-Expose-Headers": "Content-Range, Content-Length, ETag"})


@lru_cache(maxsize=1)
def tiles_base() -> str:
    """Where clients fetch PMTiles. Local /tiles/ when the release has a tiles/ folder
    (dev, tests), else the CDN prefix in manifest.json (deployed image: tiles live on S3
    behind CloudFront, see docs/wiki/decisions/0001-tiles-on-s3.md)."""
    if (release_dir() / "tiles").is_dir() and any((release_dir() / "tiles").glob("*.pmtiles")):
        return "/tiles/"
    try:
        url = json.loads((release_dir() / "manifest.json").read_text(encoding="utf-8")).get("tiles_base_url")
    except (OSError, ValueError):
        url = None
    return url or "/tiles/"


@lru_cache(maxsize=1)
def tiles_layers() -> list[str] | None:
    """Tile layers that exist for this release, so the UI never asks for a missing file
    (a missing key on the CDN answers 403). Local: the *.pmtiles in tiles/. CDN: the
    tiles/<name>.pmtiles entries in manifest.json "files". None when unknown: the UI then
    probes every layer, as before. v2 tiles (release/v2/tiles/, same CDN prefix, names never
    clash with v1) are added: local v2/tiles/*.pmtiles, else "tiles" in v2/manifest.json."""
    if tiles_base() == "/tiles/":
        d = release_dir() / "tiles"
        if not d.is_dir():
            return None
        v2 = release_dir() / "v2" / "tiles"
        return sorted({p.stem for p in d.glob("*.pmtiles")} | {p.stem for p in v2.glob("*.pmtiles")})
    try:
        files = json.loads((release_dir() / "manifest.json").read_text(encoding="utf-8")).get("files")
    except (OSError, ValueError):
        return None
    if not isinstance(files, list):
        return None
    v1 = {f[len("tiles/"):-len(".pmtiles")] for f in files
          if isinstance(f, str) and f.startswith("tiles/") and f.endswith(".pmtiles")}
    try:
        v2 = json.loads((release_dir() / "v2" / "manifest.json").read_text(encoding="utf-8")).get("tiles") or []
    except (OSError, ValueError):
        v2 = []
    return sorted(v1 | {t for t in v2 if isinstance(t, str) and t})


@router.get("/api/tiles.json")
def tiles_config():
    body: dict = {"base_url": tiles_base()}
    layers = tiles_layers()
    if layers is not None:
        body["layers"] = layers
    return JSONResponse(body, headers={"Cache-Control": STAC_CACHE})


def _mcp_discovery(request) -> dict:
    """What an MCP client needs to find the server: name, transport and the tool list."""
    from backend.api.mcp_server import TOOL_NAMES
    from backend.api.routes.api import public_base
    base = public_base(request).rstrip("/")
    return {
        "name": "Ocean Protection Gaps",
        "description": "How much of the ocean is protected, how well, and which important areas are gaps.",
        "mcpServers": {
            "ocean-protection-gaps": {
                "url": f"{base}/mcp" if base else "/mcp",
                "transport": "streamable-http",
                "type": "http",
            }
        },
        "transport": "streamable-http",
        "endpoint": f"{base}/mcp" if base else "/mcp",
        "tools": list(TOOL_NAMES),
    }


@router.get("/.well-known/mcp.json", include_in_schema=False)
@router.get("/.well-known/mcp", include_in_schema=False)
def well_known_mcp(request: Request):
    return JSONResponse(_mcp_discovery(request),
                        headers={"Cache-Control": STAC_CACHE, "Access-Control-Allow-Origin": "*"})


@router.api_route("/tiles/{path:path}", methods=["GET", "HEAD"])
def tiles(path: str):
    base = tiles_base()
    if base.startswith("http") and "/" not in path and ".." not in path:
        # Agents and old links keep working; the UI goes to the CDN directly.
        return RedirectResponse(base + path, status_code=307, headers={"Cache-Control": STAC_CACHE})
    if not (release_dir() / "tiles" / path).is_file() and (release_dir() / "v2" / "tiles" / path).is_file():
        return _serve("v2/tiles", path, TILE_CACHE)  # v2 layers share the /tiles/ URL space
    return _serve("tiles", path, TILE_CACHE)


def _stac_dir_has_files() -> bool:
    d = release_dir() / "stac"
    return d.is_dir() and (d / "catalog.json").exists()


def _derived_stac(path: str, request) -> JSONResponse:
    """STAC built from datasets.json when the release ships no stac/ folder (the current
    build does not). One Catalog at catalog.json, one Collection per available dataset."""
    from ocean_core import catalog, get_release
    from backend.api.routes.api import public_base
    rel = get_release()
    base = public_base(request)
    p = (path or "catalog.json").strip("/")
    if p in ("", "catalog.json"):
        body = catalog.stac_catalog(rel, base)
    elif p.startswith("collections/") and p.endswith(".json"):
        ds = p[len("collections/"):-len(".json")]
        body = catalog.stac_collection(rel, ds, base)
    else:
        raise HTTPException(404, f"/stac/{p} not found")
    return JSONResponse(body, headers={"Cache-Control": STAC_CACHE, "Access-Control-Allow-Origin": "*"})


@router.api_route("/stac/{path:path}", methods=["GET", "HEAD"])
def stac(path: str, request: Request):
    if _stac_dir_has_files():
        return _serve("stac", path or "catalog.json", STAC_CACHE)
    return _derived_stac(path, request)


@router.get("/stac")
def stac_root(request: Request):
    if _stac_dir_has_files():
        return _serve("stac", "catalog.json", STAC_CACHE)
    return _derived_stac("catalog.json", request)


def frontend_dir() -> Path | None:
    dist, src = REPO / "frontend" / "dist", REPO / "frontend"
    if (dist / "index.html").exists():
        return dist
    # A plain static frontend/ (starter style) is served as is; an unbuilt Vite tree is not
    # (its index.html needs the build, and node_modules/ must not be exposed).
    if (src / "index.html").exists() and not (src / "package.json").exists():
        return src
    return None


def _canonical_link() -> str:
    import os
    base = (os.environ.get("PUBLIC_BASE_URL") or "").rstrip("/")
    return f'<link rel="canonical" href="{base}/">' if base else ""


def landing_html() -> str:
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<title>Ocean Protection Gaps</title>{_canonical_link()}'
            '</head><body><main><h1>Ocean Protection Gaps</h1>'
            '<p>The map UI is not built in this image.</p>'
            '<ul><li><a href="/llms.txt">How to use the API (llms.txt)</a></li>'
            '<li><a href="/api/docs">API docs</a></li>'
            '<li><a href="/api/places?q=France">Search places</a></li></ul></main></body></html>')


def app_index() -> Path | None:
    """Main SPA entry at frontend/dist/index.html."""
    d = frontend_dir()
    if d is None:
        return None
    p = d / "index.html"
    return p if p.is_file() else None


def v1_index() -> Path | None:
    """Classic v1 view at frontend/dist/v1/index.html (or frontend/v1/index.html)."""
    p = REPO / "frontend" / "dist" / "v1" / "index.html"
    if p.is_file():
        return p
    d = frontend_dir()
    if d is not None:
        q = d / "v1" / "index.html"
        if q.is_file():
            return q
    return None


def v2_index() -> Path | None:
    """Legacy alias kept for tests; main app is at app_index()."""
    return app_index()


_V2_PAGE_TARGET = {
    "priorities": "/plan",
    "plan": "/plan",
    "agents": "/research",
    "research": "/research",
    "data": "/data",
    "map": "/map",
}


@router.api_route("/v1", methods=["GET", "HEAD"])
def v1_slash(request: Request):
    qs = request.url.query
    return RedirectResponse(f"/v1/{f'?{qs}' if qs else ''}", status_code=301)


@router.api_route("/v1/", methods=["GET", "HEAD"])
@router.api_route("/v1/index.html", methods=["GET", "HEAD"])
def v1_page():
    p = v1_index()
    if p is None:
        raise HTTPException(404, "Classic v1 is not built in this image (frontend/dist/v1/index.html)")
    return FileResponse(p, media_type="text/html")


@router.api_route("/map", methods=["GET", "HEAD"])
@router.api_route("/map/", methods=["GET", "HEAD"])
@router.api_route("/plan", methods=["GET", "HEAD"])
@router.api_route("/plan/", methods=["GET", "HEAD"])
@router.api_route("/research", methods=["GET", "HEAD"])
@router.api_route("/research/", methods=["GET", "HEAD"])
@router.api_route("/data", methods=["GET", "HEAD"])
@router.api_route("/data/", methods=["GET", "HEAD"])
@router.api_route("/play", methods=["GET", "HEAD"])
@router.api_route("/play/", methods=["GET", "HEAD"])
@router.api_route("/methods", methods=["GET", "HEAD"])
@router.api_route("/methods/", methods=["GET", "HEAD"])
def spa_page():
    p = app_index()
    if p is None:
        raise HTTPException(404, "The web UI is not built in this image (frontend/dist/index.html)")
    return FileResponse(p, media_type="text/html")


@router.api_route("/v2", methods=["GET", "HEAD"])
@router.api_route("/v2/{path:path}", methods=["GET", "HEAD"])
def v2_page(request: Request, path: str = ""):
    """Backward-compatible redirect from /v2?page=... to real routes (/map, /plan, /research, /data)."""
    from urllib.parse import parse_qsl, urlencode
    params = [(k, v) for k, v in parse_qsl(request.url.query, keep_blank_values=True)]
    page = next((v for k, v in params if k == "page"), None)
    sub = path.strip("/").split("/")[0] if path else ""
    target = _V2_PAGE_TARGET.get(page or sub or "map", "/map")
    kept = []
    for k, v in params:
        if k == "page":
            continue
        if k == "view" and target == "/research" and v.startswith("brief:"):
            kept.append(("brief", v[6:]))
            continue
        kept.append((k, v))
    qs = urlencode(kept, safe=":,")
    return RedirectResponse(f"{target}{f'?{qs}' if qs else ''}", status_code=302)


ASSET_CACHE = "public, max-age=31536000, immutable"


class _FrontendFiles(StaticFiles):
    """StaticFiles, plus a long cache on Vite's content-hashed /assets/ files (a new build gets
    new names), so browsers and CloudFront (ADR 0005) keep them. Other files get no header."""

    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        if path.replace("\\", "/").startswith("assets/") and resp.status_code == 200:
            resp.headers["Cache-Control"] = ASSET_CACHE
        return resp


def mount_frontend(app) -> None:
    """frontend/dist if built, else a frontend/ with an index.html, else a small landing page.
    (Never serves a source tree without index.html: that would expose node_modules.)

    When a built index.html IS present (frontend worker's), we do NOT rewrite it: a
    rel=canonical there belongs to the frontend build. We add rel=canonical only on the
    landing page we own. See the report: canonical on the built UI is the frontend's job."""
    d = frontend_dir()
    if d is not None:
        app.mount("/", _FrontendFiles(directory=d, html=True), name="frontend")
        return
    from fastapi.responses import HTMLResponse

    @app.get("/", include_in_schema=False)
    async def _landing():
        return HTMLResponse(landing_html())
