"""World Bank / IMF commercial shipping density (AIS, Jan 2015 - Feb 2021) -> `shipping` cells.

Input: resources/shipping-density/shipdensity_commercial.zip, member ShipDensity_Commercial1.tif:
int32, 72,006 x 33,998 pixels of 0.005 degrees, origin about (-180.0128, 85), nodata 2^31-1.
Each pixel is the number of hourly AIS positions of commercial ships (no fishing vessels) in it
over the whole period, so a sum of pixels is roughly vessel-hours.

Gridded, not features (like pipeline.adapters.gfw): the TIFF is extracted once into
$GDSC_BUILD_DIR/v2/shipping/ (random reads through /vsizip/ on the 9.8 GB deflate file are very
slow), then every pixel is assigned to the 0.1 degree cell that holds its centre (the origin
does not line up with 0.1 degree edges, so 20 x 20 blocks would be wrong). Output:
  $GDSC_BUILD_DIR/v2/shipping/shipping_cells.parquet  ix, iy, ais_positions, pixels
with ix = floor((lon + 180) / 0.1), iy = floor((lat + 90) / 0.1), the GFW cell convention.
pipeline.v2.build.grid spreads the cells over the sea grid and the faces.
"""
from __future__ import annotations

import shutil
import zipfile

import numpy as np
import pandas as pd

from pipeline.adapters import common as C
from pipeline.v2 import common as V

DATASET_ID = "shipping"
ZIP = "shipdensity_commercial.zip"
MEMBER = "ShipDensity_Commercial1.tif"
CELL = 0.1
NX, NY = 3600, 1800
WINDOW = ("2015-01", "2021-02")
YEARS = 6 + 2 / 12  # Jan 2015 .. Feb 2021 inclusive
ROWS_PER_READ = 512

DATASETS = {
    DATASET_ID: {
        "title": "Commercial shipping density (World Bank / IMF, 2015-2021)",
        "description": "How much commercial shipping (cargo ships, tankers, tugs, supply vessels; no fishing vessels) passes through each area, from hourly AIS positions between January 2015 and February 2021.",
        "category": "use", "card": "use_pressure", "layers": [], "as_of": "2021-02",
        "caveats": ["shipping_window", "shipping_ais_only", "shipping_no_fishing", "v2_our_addition"],
    }
}
COMMON_META = {"source_id": "wb-shipdensity", "source_url": "https://datacatalog.worldbank.org/search/dataset/0037580",
               "version": "ShipDensity_Commercial1 (2021-03)", "release_date": "2021-03-25",
               "citation": V.LICENCES["shipping"]["attribution"]}


def work_dir():
    d = V.build_root() / "shipping"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cells_path():
    return work_dir() / "shipping_cells.parquet"


def extract(raw_root=None):
    """Extract the TIFF once (~9.8 GB); later runs reuse it."""
    out = work_dir() / MEMBER
    src = (raw_root or V.raw_dir()) / "shipping-density" / ZIP
    with zipfile.ZipFile(src) as z:
        size = z.getinfo(MEMBER).file_size
        if out.exists() and out.stat().st_size == size:
            return out
        print(f"[shipping] extracting {MEMBER} ({size / 1e9:.1f} GB) to {out}", flush=True)
        with z.open(MEMBER) as f, open(out, "wb") as g:
            shutil.copyfileobj(f, g, length=64 * 1024 * 1024)
    return out


def cell_index(origin: float, step: float, n: int, base: float) -> np.ndarray:
    """0.1 degree cell of each pixel centre along one axis (x: base -180, y: base -90)."""
    centres = origin + (np.arange(n) + 0.5) * step
    return np.floor((centres - base) / CELL + 1e-9).astype("int64")


def aggregate(path, rows_per_read: int = ROWS_PER_READ) -> pd.DataFrame:
    import rasterio
    from rasterio.windows import Window

    with rasterio.open(path) as r:
        t = r.transform
        if abs(t.b) > 0 or abs(t.d) > 0:
            raise SystemExit("rotated raster not supported")
        ix = cell_index(t.c, t.a, r.width, -180.0) % NX  # centres west of -180 wrap to the east edge
        iy_all = np.clip(cell_index(t.f, t.e, r.height, -90.0), 0, NY - 1)
        nodata = r.nodata
        total = np.zeros(NX * NY, dtype="float64")
        count = np.zeros(NX * NY, dtype="int64")
        for row0 in range(0, r.height, rows_per_read):
            h = min(rows_per_read, r.height - row0)
            a = r.read(1, window=Window(0, row0, r.width, h))
            valid = a != nodata if nodata is not None else np.ones(a.shape, bool)
            valid &= a > 0
            if not valid.any():
                continue
            rr, cc = np.nonzero(valid)
            idx = iy_all[row0 + rr] * NX + ix[cc]
            total += np.bincount(idx, weights=a[rr, cc].astype("float64"), minlength=NX * NY)
            count += np.bincount(idx, minlength=NX * NY)
            if (row0 // rows_per_read) % 8 == 0:
                print(f"[shipping] rows {row0 + h}/{r.height}", flush=True)
    nz = np.nonzero(total)[0]
    return pd.DataFrame({"ix": (nz % NX).astype("int16"), "iy": (nz // NX).astype("int16"),
                         "ais_positions": total[nz], "pixels": count[nz].astype("int32")})


def run(raw_root=None) -> dict:
    q = C.Quality()
    tif = extract(raw_root)
    cells = aggregate(tif)
    cells.to_parquet(cells_path(), index=False)
    q.note(DATASET_ID, f"{len(cells)} 0.1 degree cells with commercial AIS positions; "
                       f"{cells.ais_positions.sum():,.0f} positions over {WINDOW[0]}..{WINDOW[1]}")
    qual = V.write_quality(DATASET_ID, q, int(cells.pixels.sum()), int(cells.pixels.sum()), 0)
    return {"tables": {}, "metrics": [], "quality": {DATASET_ID: qual},
            "counts": {DATASET_ID: (int(cells.pixels.sum()), int(cells.pixels.sum()))},
            "source_counts": {DATASET_ID: {"record_count": int(cells.pixels.sum()), "cells": len(cells)}},
            "datasets": DATASETS, "meta": COMMON_META}
