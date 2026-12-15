"""Which sea units touch each other, from the shared 0.1 degree grid (partner theme PT-3.1,
"Ministers ask how their country compares with a neighbour").

Input : release/v2/tables/grid_cells.parquet   ix, iy, unit_id, ... (pipeline/v2/build/grid.py)
Output: release/v2/tables/unit_neighbours.parquet  unit_a < unit_b, shared_cells

Two units are neighbours when they share a 0.1 degree cell (a boundary runs through it) or sit
in side-by-side cells (east-west, wrapping at the antimeridian, or north-south), so a boundary
that runs exactly along a cell edge still counts. `shared_cells` counts those contacts: a rough
length of the shared boundary in cells of about 11 km, used only to order neighbours (longest
shared boundary first). Units are EEZ x IHO-sea pieces (`units.parquet`); the server maps them to
countries with `ocean_core.places.place_units`, so disputed waters follow the same rule as every
other figure. Units closer than about 11 km without touching can count as neighbours.

Only numpy and pyarrow: runs on the build laptop after the grid (build_release_v2.sh, via
`grid.build`) or on its own when only this table is missing:
  python -m pipeline.v2.build.neighbours [--tables release/v2/tables]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

NX = 3600  # cells around the globe at 0.1 degree (ix = floor((lon + 180) / 0.1))
_SHIFT = 1 << 20  # unit ids are below 2**20 (MRGID-based ids are ~5 digits)


def unit_pairs(grid_cells: Path) -> dict[tuple[int, int], int]:
    """(unit_a, unit_b) with unit_a < unit_b -> number of shared or side-by-side cells."""
    pf = pq.ParquetFile(grid_cells)
    parts = []
    for i in range(pf.metadata.num_row_groups):
        bt = pf.read_row_group(i, columns=["ix", "iy", "unit_id"])
        k = bt.column("iy").to_numpy().astype("int64") * NX + bt.column("ix").to_numpy().astype("int64")
        u = bt.column("unit_id").to_numpy().astype("int64")
        parts.append(np.unique(k * _SHIFT + u))
    codes = np.unique(np.concatenate(parts)) if parts else np.zeros(0, dtype="int64")
    key, unit = codes // _SHIFT, codes % _SHIFT
    out: dict[tuple[int, int], int] = {}
    ix = key % NX
    for name, target in (("same", key), ("east", np.where(ix == NX - 1, key - (NX - 1), key + 1)),
                         ("north", key + NX)):
        lo = np.searchsorted(key, target, "left")
        hi = np.searchsorted(key, target, "right")
        n = hi - lo
        has = n > 0
        if not has.any():
            continue
        src = np.repeat(np.nonzero(has)[0], n[has])
        first = np.repeat(lo[has], n[has])
        step = np.arange(int(n[has].sum())) - np.repeat(np.cumsum(n[has]) - n[has], n[has])
        a, b = unit[src], unit[first + step]
        diff = a != b
        a, b = a[diff], b[diff]
        pairs = np.stack([np.minimum(a, b), np.maximum(a, b)], axis=1)
        if name == "same":  # each same-cell pair was seen from both sides
            pairs = pairs[pairs[:, 0] == a]  # keep one direction
        uniq, cnt = np.unique(pairs, axis=0, return_counts=True)
        for (x, y), c in zip(uniq.tolist(), cnt.tolist()):
            out[(x, y)] = out.get((x, y), 0) + int(c)
    return out


def build(tables: Path) -> dict:
    src = tables / "grid_cells.parquet"
    if not src.exists():
        return {"status": "not_built", "reason": "no grid_cells.parquet"}
    pairs = unit_pairs(src)
    rows = sorted(pairs.items())
    t = pa.table({"unit_a": pa.array([a for (a, _), _n in rows], pa.int32()),
                  "unit_b": pa.array([b for (_a, b), _n in rows], pa.int32()),
                  "shared_cells": pa.array([n for _p, n in rows], pa.int32())})
    pq.write_table(t, tables / "unit_neighbours.parquet")
    return {"status": "built", "rows": len(rows)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tables", type=Path, default=None, help="release/v2/tables (default: the pipeline's)")
    a = ap.parse_args()
    tables = a.tables
    if tables is None:
        from pipeline.v2 import common as V
        tables = V.tables_dir()
    meta = build(tables)
    gm = tables / "grid_meta.json"
    if gm.exists():
        m = json.loads(gm.read_text(encoding="utf-8"))
        m["unit_neighbours"] = meta
        gm.write_text(json.dumps(m, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"unit_neighbours: {meta}")


if __name__ == "__main__":
    main()
