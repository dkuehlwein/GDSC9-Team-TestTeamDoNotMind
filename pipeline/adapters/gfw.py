"""Global Fishing Watch AIS apparent fishing effort -> dataset `gfw` (pressure, ADR 0006).

Input: `fleet-monthly-csvs-10-v3-<year>.zip` (GFW v3.0.0, Zenodo 10.5281/zenodo.14982712;
the organizers' download instructions point to the same dataset). One CSV per month inside
each zip, columns `date, year, month, cell_ll_lat, cell_ll_lon, flag, geartype, hours,
fishing_hours, mmsi_present`, on a 0.1 degree grid given by the cell's lower-left corner.

Found in, first that exists: $GDSC_GFW_DIR, <raw>/GFW, ../resources/global-fishing-watch/
fishing-effort-v3. The zips are read once, never unzipped to disk, and summed per cell,
month and gear type (flag is dropped: MID-based flags are unreliable, see the source's
README-known-issues-v3.txt) into $GDSC_BUILD_DIR/gfw/cells_monthly.parquet:

    year, month (int16), ix, iy (int16 cell index: lon = ix/10 - 180, lat = iy/10 - 90,
    lower-left corner), geartype (categorical), fishing_hours (float32)

The cache is reused while the input zips (names and sizes) are unchanged. Rows the
pipeline cannot use are dropped and counted in quality/gfw.json: cells off the grid,
negative or missing hours, exact duplicate rows. Licence: CC BY-NC 4.0; only derived
values and tiles are published.
"""
from __future__ import annotations

import io
import json
import os
import re
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.csv as pacsv

from . import common as C

SOURCE_ID = "gfw"
DATASET_ID = "gfw"
FILE_RE = re.compile(r"fleet-monthly-csvs-10-v3-(\d{4})\.zip$")
CELL_DEG = 0.1
# Read every source column: the exact-duplicate check must see flag, hours and
# mmsi_present, or rows that differ only by flag would look like duplicates.
COLUMNS = ["date", "year", "month", "cell_ll_lat", "cell_ll_lon", "flag", "geartype", "hours", "fishing_hours",
           "mmsi_present"]
# Years whose data the source marks provisional (Zenodo record, March 2025 release).
PROVISIONAL_YEARS = (2024,)

DATASETS = {
    DATASET_ID: {
        "title": "Global Fishing Watch fishing effort (pressure)",
        "description": "Apparent fishing effort estimated by Global Fishing Watch from vessel tracking (AIS), in "
                       "fishing hours per 0.1 degree cell and month: the pressure layer. Only part of the world's "
                       "fishing vessels carry AIS, so low values can mean untracked fishing.",
        "category": "pressure",
        "layers": [],
        "caveats": ["gfw_ais_coverage", "gfw_apparent_fishing", "gfw_provisional_year", "gfw_cell_resolution",
                    "licence_restricted_raw"],
    }
}
COMMON_META = {
    "source_id": SOURCE_ID,
    "source_url": "https://globalfishingwatch.org/data-download/datasets/public-fishing-effort",
    "licence": "CC BY-NC 4.0 (non-commercial; attribution: Powered by Global Fishing Watch)",
    "version": "3.0.0",
    "release_date": "2026-11-29",
    "citation": "Global Fishing Watch (2025). Global AIS-based Apparent Fishing Effort Dataset, version 3.0.0. "
                "https://doi.org/10.5281/zenodo.14982712. Method: Kroodsma et al. (2018), Tracking the global "
                "footprint of fisheries, Science 359(6378), 904-908. Powered by Global Fishing Watch.",
}


def find_dir(raw_root: Path | None = None) -> Path | None:
    cands = []
    if os.environ.get("GDSC_GFW_DIR"):
        cands.append(Path(os.environ["GDSC_GFW_DIR"]))
    raw = raw_root or C.raw_dir()
    cands += [raw / "GFW", raw.parent / "global-fishing-watch" / "fishing-effort-v3",
              C.REPO_ROOT.parent / "resources" / "global-fishing-watch" / "fishing-effort-v3"]
    for d in cands:
        if d.is_dir() and any(FILE_RE.search(p.name) for p in d.iterdir()):
            return d
    return None


def find_zips(d: Path) -> list[Path]:
    return sorted(p for p in d.iterdir() if FILE_RE.search(p.name))


def cache_path() -> Path:
    return C.build_dir() / "gfw" / "cells_monthly.parquet"


# Bump when curation changes, so an old cache is rebuilt instead of reused.
CACHE_VERSION = 2


def _signature(zips: list[Path]) -> list:
    return [CACHE_VERSION] + [[p.name, p.stat().st_size] for p in zips]


def read_month(raw: bytes) -> pd.DataFrame:
    t = pacsv.read_csv(io.BytesIO(raw), convert_options=pacsv.ConvertOptions(
        include_columns=COLUMNS, include_missing_columns=True))
    return t.to_pandas()


def curate_month(df: pd.DataFrame, q: C.Quality, tag: str, gears: dict[str, int] | None = None
                 ) -> tuple[pd.DataFrame, int]:
    """Sum one month to (year, month, ix, iy, geartype). Returns (rows, dropped count).
    With `gears`, geartype comes back as an int16 code into that (growing) dict, which keeps
    13 years of months small in memory."""
    n0 = len(df)
    dup = df.duplicated()
    if dup.any():
        q.add("uniqueness", "exact_duplicate", "quarantined", [f"gfw:{tag}:row{i}" for i in np.flatnonzero(dup)],
              DATASET_ID)
        df = df[~dup]
    lat, lon = df["cell_ll_lat"].to_numpy(float), df["cell_ll_lon"].to_numpy(float)
    bad_xy = ~(np.isfinite(lat) & np.isfinite(lon) & (lat >= -90) & (lat < 90) & (lon >= -180) & (lon < 180))
    if bad_xy.any():
        q.add("outliers", "coordinates_out_of_range", "quarantined",
              [f"gfw:{tag}:{a},{b}" for a, b in zip(lat[bad_xy], lon[bad_xy])], DATASET_ID)
    fh = df["fishing_hours"].to_numpy(float)
    bad_h = ~bad_xy & ~(np.isfinite(fh) & (fh >= 0))
    if bad_h.any():
        q.add("outliers", "invalid_fishing_hours", "quarantined",
              [f"gfw:{tag}:{a},{b}" for a, b in zip(lat[bad_h], lon[bad_h])], DATASET_ID)
    keep = ~(bad_xy | bad_h)
    df = df[keep]
    gear = df["geartype"].astype("string").fillna("unknown").str.strip().replace("", "unknown")
    out = pd.DataFrame({
        "year": df["year"].to_numpy("int16"), "month": df["month"].to_numpy("int16"),
        "ix": np.floor((df["cell_ll_lon"].to_numpy(float) + 180) / CELL_DEG + 1e-6).astype("int16"),
        "iy": np.floor((df["cell_ll_lat"].to_numpy(float) + 90) / CELL_DEG + 1e-6).astype("int16"),
        "geartype": (gear.map(lambda g: gears.setdefault(g, len(gears))).to_numpy("int16") if gears is not None
                     else gear.to_numpy(object)),
        "fishing_hours": df["fishing_hours"].to_numpy("float64"),
    })
    out = out.groupby(["year", "month", "ix", "iy", "geartype"], as_index=False, sort=False)["fishing_hours"].sum()
    out["fishing_hours"] = out["fishing_hours"].astype("float32")
    return out, int(n0 - int(keep.sum()))


def _year_table(parts: list[pd.DataFrame], gears: dict[str, int]):
    import pyarrow as pa
    cells = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(
        {c: pd.Series(dtype="int16") for c in ("year", "month", "ix", "iy", "geartype")}
        | {"fishing_hours": pd.Series(dtype="float32")})
    names = sorted(gears, key=gears.get)
    return pa.table({
        **{c: pa.array(cells[c].to_numpy("int16")) for c in ("year", "month", "ix", "iy")},
        "geartype": pa.DictionaryArray.from_arrays(pa.array(cells["geartype"].to_numpy("int16")),
                                                   pa.array(names, pa.string())),
        "fishing_hours": pa.array(cells["fishing_hours"].to_numpy("float32")),
    })


def build_cache(zips: list[Path], q: C.Quality, out: Path) -> dict:
    """Curate every month and write `out` one row group per year, so peak memory is one
    year of curated rows (the whole 2012-2024 set no longer has to fit at once)."""
    import pyarrow.parquet as pq
    stats = {"raw_rows": 0, "dropped_rows": 0, "months": 0, "fishing_hours": 0.0, "files": {}, "cells_rows": 0}
    gears: dict[str, int] = {}
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".parquet.tmp")
    writer = None
    try:
        for z in zips:
            year_rows, parts = 0, []
            with zipfile.ZipFile(z) as zf:
                for name in sorted(n for n in zf.namelist() if n.endswith(".csv")):
                    df = read_month(zf.read(name))
                    stats["raw_rows"] += len(df)
                    year_rows += len(df)
                    stats["fishing_hours"] += float(
                        pd.to_numeric(df["fishing_hours"], errors="coerce").clip(lower=0).sum())
                    cur, dropped = curate_month(df, q, Path(name).stem, gears)
                    del df
                    stats["dropped_rows"] += dropped
                    stats["months"] += 1
                    parts.append(cur)
            t = _year_table(parts, gears)
            del parts
            if writer is None:
                writer = pq.ParquetWriter(tmp, t.schema, compression="zstd")
            writer.write_table(t)
            stats["cells_rows"] += t.num_rows
            stats["files"][z.name] = year_rows
            print(f"[gfw] {z.name}: {year_rows} rows", flush=True)
        if writer is None:
            writer = pq.ParquetWriter(tmp, _year_table([], gears).schema, compression="zstd")
            writer.write_table(_year_table([], gears))
    finally:
        if writer is not None:
            writer.close()
    tmp.replace(out)
    stats["geartypes"] = sorted(gears, key=gears.get)
    return stats


def load_cells(columns: list[str] | None = None) -> pd.DataFrame:
    p = cache_path()
    if not p.exists():
        raise SystemExit(f"{p} missing: run `python -m pipeline.adapters gfw` first")
    return pd.read_parquet(p, columns=columns)


def run(raw_root=None) -> dict:
    d = find_dir(raw_root)
    if d is None:
        raise SystemExit("GFW fishing effort zips not found: set GDSC_GFW_DIR or put "
                         "fleet-monthly-csvs-10-v3-<year>.zip in resources/global-fishing-watch/fishing-effort-v3")
    zips = find_zips(d)
    q = C.Quality()
    cp, meta_p = cache_path(), cache_path().with_suffix(".json")
    sig = _signature(zips)
    meta = json.loads(meta_p.read_text()) if meta_p.exists() else {}
    if cp.exists() and meta.get("signature") == sig:
        print(f"[gfw] cache up to date: {cp}", flush=True)
        stats = meta["stats"]
        q.entries = meta.get("quality_entries", [])
    else:
        stats = build_cache(zips, q, cp)
        meta_p.write_text(json.dumps({"signature": sig, "stats": stats, "quality_entries": q.entries,
                                      "generated_at": C.now_iso()}, indent=2))
    years = sorted(int(FILE_RE.search(p.name).group(1)) for p in zips)
    q.note(DATASET_ID, f"{len(zips)} yearly files ({years[0]}-{years[-1]}), {stats['months']} months, "
                       f"{stats['raw_rows']} rows; {stats['fishing_hours']:.0f} fishing hours in total")
    q.note(DATASET_ID, "Flag state dropped (MID-based flags are unreliable); summed per 0.1 degree cell, month and gear.")
    prov = [y for y in years if y in PROVISIONAL_YEARS]
    if prov:
        q.note(DATASET_ID, f"Provisional year(s) in the source: {', '.join(map(str, prov))}.")
    kept = stats["raw_rows"] - stats["dropped_rows"]
    report = q.report(DATASET_ID, checked=stats["raw_rows"])
    report.update(raw_count=stats["raw_rows"], kept_count=kept, quarantined_count=stats["dropped_rows"],
                  quarantine_file=None, years=years, cells_file=str(cp))
    rdir = C.release_dir()
    (rdir / "quality").mkdir(parents=True, exist_ok=True)
    qual_path = rdir / "quality" / f"{DATASET_ID}.json"
    qual_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    res = C.DatasetResult(
        dataset_id=DATASET_ID, raw_count=stats["raw_rows"], kept_count=kept,
        quarantined_count=stats["dropped_rows"],
        quality={c: {k: report["categories"][c][k] for k in ("count", "fixed", "flagged", "quarantined")}
                 for c in C.QUALITY_CATEGORIES},
        layer_counts={}, geometry_kinds={"grid_cell_0.1deg": kept},
        paths={"curated": str(cp), "quality": str(qual_path), "features": None, "quarantine": None})
    return {"results": [res],
            "source_counts": {"gfw": {"record_count": stats["raw_rows"], "files": stats["files"]}},
            "datasets": DATASETS, "meta": COMMON_META}
