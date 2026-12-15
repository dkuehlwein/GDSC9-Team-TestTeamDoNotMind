"""Helpers shared by the v2 spatial adapters."""
from __future__ import annotations

import datetime as dt
import re

import geopandas as gpd
import pandas as pd

from pipeline.adapters import common as C
from pipeline.v2 import common as V


def frame(rows: list[dict]) -> gpd.GeoDataFrame:
    if not rows:
        return C.empty_frame()
    return gpd.GeoDataFrame(pd.DataFrame(rows), geometry="geometry", crs="EPSG:4326")


def finish(dataset_id: str, rows: list[dict], quarantine: list[dict], q: C.Quality, raw_count: int,
           dedupe_keys: list[str] | None = None) -> C.DatasetResult:
    """Generic checks (geometry, duplicates) and write into the v2 build/release folders."""
    gdf = frame(rows)
    gdf, q1 = C.clean_geometries(gdf, q)
    parts = [pd.DataFrame(quarantine), q1]
    if dedupe_keys is not None:
        gdf, q2 = C.dedupe(gdf, q, dedupe_keys)
        parts.append(q2)
    parts = [p for p in parts if len(p)]
    qd = pd.concat(parts) if parts else pd.DataFrame()
    return C.write_dataset(dataset_id, gdf, qd, q, raw_count, build_root=V.build_root(),
                           release_root=V.release_root())


_DATE = re.compile(r"^\s*(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})\s*$")


def us_date(v) -> str | None:
    """'05/06/15', ' 2/12/2018' (month/day/year, as in the GEOMAR ISA tables) -> ISO date."""
    if C.is_blank(v):
        return None
    m = _DATE.match(str(v))
    if not m:
        return None
    mo, d, y = (int(x) for x in m.groups())
    if y < 100:
        y += 2000
    try:
        return dt.date(y, mo, d).isoformat()
    except ValueError:
        return None


def clean_text(v) -> str | None:
    """Blank and the source's placeholders ('n_a', 'nn', '/') -> None."""
    if C.is_blank(v):
        return None
    s = str(v).strip()
    return None if s.lower() in {"n_a", "nn", "/", "-", "not reported"} else s
