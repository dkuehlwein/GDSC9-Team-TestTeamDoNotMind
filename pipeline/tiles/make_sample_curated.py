"""Throwaway curated sample for testing build_tiles.py before the real adapters land.

Reads the raw WDPA / MPAtlas / EBSA sources with minimal columns and writes
<out>/{wdpa-mpa,wdpa-oecm,mpatlas,ebsa}.parquet in the curated column layout
(plan.md). Not a real adapter: no quality checks, no sea clipping, no point buffering.

  uv run --python 3.12 --no-project --with-requirements requirements.txt \
    python make_sample_curated.py [--out $TMPDIR/gdsc-build/sample-curated]
"""

from __future__ import annotations

import argparse
import os
import re
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pyogrio

DS = Path(__file__).resolve().parents[3] / "resources" / "Datasets"
WDPA = DS / "WDPA_WDOECM_Nov2026_Public_marine" / "WDPA_WDOECM_Nov2026_Public_marine.gdb"
MPATLAS = DS / "mpatlas_export_geo_w_tables_2026-09-14.gdb" / "mpatlas_published_summary_export_2026-09-14.gdb"
EBSA = DS / "EBSA_Workshop"


def curated(gdf, dataset_id, feature_id, name, category, status, designation, iso3, level):
    out = gpd.GeoDataFrame({
        "feature_id": feature_id, "dataset_id": dataset_id, "source_id": feature_id,
        "name": name, "category": category, "status": status, "designation": designation,
        "iso3": iso3, "protection_level": level, "valid_from": None,
    }, geometry=gdf.geometry.values, crs=4326)
    return out


def wdpa():
    cols = ["SITE_PID", "SITE_TYPE", "NAME_ENG", "NAME", "DESIG_ENG", "STATUS", "ISO3"]
    parts = [pyogrio.read_dataframe(WDPA, layer=l, columns=cols)
             for l in ("WDPA_WDOECM_poly_Nov2026_marine", "WDPA_WDOECM_point_Nov2026_marine")]
    g = gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), crs=parts[0].crs).to_crs(4326)
    iso = [[x for x in re.split(r"[;,]", s or "") if x] for s in g["ISO3"]]
    res = {}
    for ds, mask in (("wdpa-mpa", g.SITE_TYPE == "PA"), ("wdpa-oecm", g.SITE_TYPE == "OECM")):
        s = g[mask]
        lid = ("wdpa.oecm" if ds == "wdpa-oecm" else
               s.STATUS.eq("Proposed").map({True: "wdpa.mpa.proposed", False: "wdpa.mpa.designated"}))
        c = curated(s, ds, "wdpa:" + s.SITE_PID.astype(str), s.NAME_ENG.fillna(s.NAME), "protected",
                    s.STATUS.values, s.DESIG_ENG.values, [iso[i] for i in s.index], None)
        c["layer_id"] = lid if isinstance(lid, str) else lid.values
        res[ds] = c
    return res


def mpatlas():
    g = pyogrio.read_dataframe(MPATLAS, layer="MPA_zone_designated_implemented_poly",
                               columns=["zone_id", "name", "site_name", "designation", "country",
                                        "establishment_stage", "protection_mpaguide_level"]).to_crs(4326)
    lvl = g.protection_mpaguide_level
    c = curated(g, "mpatlas", "mpatlas:" + g.zone_id.astype("int64").astype(str),
                g.name.fillna(g.site_name), "protected", g.establishment_stage.values,
                g.designation.values, [[x] if x else [] for x in g.country], lvl.values)
    c["layer_id"] = (
        lvl.map({"full": "mpatlas.full", "high": "mpatlas.high", "unknown": "mpatlas.unassessed"})
        .fillna("mpatlas.other").values
    )
    return c


def ebsa():
    parts = [pyogrio.read_dataframe("/vsizip/" + str(z)) for z in sorted(EBSA.glob("*.zip"))]
    g = gpd.GeoDataFrame(pd.concat([p.to_crs(4326) for p in parts], ignore_index=True), crs=4326)
    c = curated(g, "ebsa", "ebsa:" + g.GLOBAL_ID.astype(str), g.NAME, "important", None,
                "EBSA", [[] for _ in range(len(g))], None)
    c["layer_id"] = "ebsa"
    return c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path,
                    default=Path(os.environ.get("TMPDIR", "/tmp")) / "gdsc-build" / "sample-curated")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    data = {**wdpa(), "mpatlas": mpatlas(), "ebsa": ebsa()}
    for k, v in data.items():
        v.to_parquet(a.out / f"{k}.parquet")
        print(k, len(v), "->", a.out / f"{k}.parquet")


if __name__ == "__main__":
    main()
