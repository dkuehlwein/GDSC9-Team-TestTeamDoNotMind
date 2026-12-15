"""Build release/tables/units.parquet and release/tables/places.parquet (contracts.md).

Input : $GDSC_BUILD_DIR/curated/eez.parquet (pipeline/adapters/eez.py) and the UN M49
        table pipeline/data/m49.csv (tracked; required).
Output: units.parquet  one row per atomic unit (no geometry)
        places.parquet one row per searchable place:
          country:<ISO3>    sovereign (kind country, all its units incl. territories) or
                            territory with its own ISO3 (kind territory, parent country)
          eez:<MRGID>       one EEZ (all its IHO pieces)
          iho:<slug>        one IHO sea, EEZ and high-seas pieces
          highseas:<slug>   the high-seas piece of one IHO sea; highseas:all for all 26
          region:<slug>     UN M49 region; plus region:latin-america-and-the-caribbean
                            (M49 sub-region, aliases "Latin America", "LAC") and
                            region:arctic (our grouping, see ARCTIC_SEAS)
          subregion:<slug>  UN M49 sub-region and intermediate region
Regions and sub-regions hold national waters only (the high seas have no M49 region).
bbox may cross the antimeridian (minx > maxx).

Run: uv run --project pipeline python -m pipeline.build.places
"""
from __future__ import annotations

import argparse
import os
import unicodedata
from collections import defaultdict
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import MultiPolygon, box

from pipeline.adapters import common as C

# IHO S-23 Arctic Ocean and its marginal seas, as named in the EEZ x IHO file. Our
# grouping for the requirement's "Arctic" example; not an official region.
ARCTIC_SEAS = ["Arctic Ocean", "Lincoln Sea", "Greenland Sea", "Norwegian Sea", "Barentsz Sea", "White Sea",
               "Kara Sea", "Laptev Sea", "East Siberian Sea", "Chukchi Sea", "Beaufort Sea",
               "The Northwestern Passages", "Baffin Bay", "Davis Strait", "Hudson Bay", "Hudson Strait"]
LAC = "Latin America and the Caribbean"
UNIT_COLUMNS = ["unit_id", "eez_mrgid", "eez_name", "iho_sea", "iho_mrgid", "sovereigns", "territories",
                "un_region", "un_subregion", "un_intermediate_region", "is_high_seas", "area_km2"]


def ascii_fold(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def _aliases(*names) -> list[str]:
    out: list[str] = []
    for n in names:
        if C.is_blank(n):
            continue
        for v in (str(n), ascii_fold(str(n))):
            if v and v not in out:
                out.append(v)
    return out


def _bbox(geoms) -> list[float] | None:
    parts = []
    for g in geoms:
        parts.extend(box(*b) for b in shapely.bounds(shapely.get_parts(g)))
    return C.bbox_antimeridian(MultiPolygon(parts)) if parts else None


def build(curated: Path, release: Path, m49_csv: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    units = gpd.read_parquet(curated / "eez.parquet")
    attrs = units["attrs"].map(__import__("json").loads)
    if not m49_csv.exists():
        raise FileNotFoundError(f"UN M49 table missing: {m49_csv} (regions would silently vanish)")
    m49 = pd.read_csv(m49_csv, dtype=str, keep_default_na=False).set_index("alpha-3")

    tables = release / "tables"
    tables.mkdir(parents=True, exist_ok=True)
    ut = pd.DataFrame(units[UNIT_COLUMNS])
    ut["unit_id"] = ut["unit_id"].astype("int32")
    ut.to_parquet(tables / "units.parquet", index=False)

    geom = dict(zip(units["unit_id"].astype(int), units.geometry.values))
    places: list[dict] = []

    def add(pid, kind, name, uids, iso3=None, parents=(), aliases=()):
        uids = sorted(set(int(u) for u in uids))
        if not uids:
            return
        places.append({"place_id": pid, "kind": kind, "name": name, "iso3": iso3,
                       "unit_ids": np.array(uids, dtype="int32"), "bbox": _bbox(geom[u] for u in uids),
                       "parent_ids": list(dict.fromkeys(parents)), "aliases": _aliases(*aliases)})

    def m49_row(iso):
        return m49.loc[iso] if m49 is not None and iso in m49.index else None

    def region_parents(iso):
        r = m49_row(iso)
        if r is None or not r["region"]:  # e.g. TWN is listed without a region
            fb = __import__("pipeline.adapters.eez", fromlist=["M49_FALLBACK"]).M49_FALLBACK.get(iso)
            if not fb:
                return []
            reg, sub, inter = fb
        else:
            reg, sub, inter = r["region"], r["sub-region"], r["intermediate-region"]
        out = []
        if reg:
            out.append(f"region:{C.slug(reg)}")
        if sub:
            out.append(f"region:{C.slug(LAC)}" if sub == LAC else f"subregion:{C.slug(sub)}")
        if inter:
            out.append(f"subregion:{C.slug(inter)}")
        return out

    # --- countries and territories
    sov_units, ter_units = defaultdict(set), defaultdict(set)
    sov_names, ter_names = {}, {}
    for uid, sovs, ters, a in zip(units["unit_id"], units["sovereigns"], units["territories"], attrs):
        for i, s in enumerate(sovs):
            sov_units[s].add(uid)
            nm = a.get(f"SOVEREIGN{i + 1}")
            if nm and len(sovs) == 1:
                sov_names.setdefault(s, nm)
        for i, t in enumerate(ters):
            ter_units[t].add(uid)
            nm = a.get(f"TERRITORY{i + 1}")
            if nm and len(ters) == 1:
                ter_names.setdefault(t, nm)
    sov_of_ter = defaultdict(set)
    for sovs, ters in zip(units["sovereigns"], units["territories"]):
        for t in ters:
            sov_of_ter[t].update(sovs)
    for iso in sorted(set(sov_units) | set(ter_units)):
        r = m49_row(iso)
        m49_name = r["name"] if r is not None else None
        if iso in sov_units:
            name = sov_names.get(iso) or m49_name or iso
            add(f"country:{iso}", "country", name, sov_units[iso], iso, region_parents(iso),
                (iso, m49_name, ter_names.get(iso)))
        else:
            name = ter_names.get(iso) or m49_name or iso
            parents = [f"country:{s}" for s in sorted(sov_of_ter[iso]) if s != iso] + region_parents(iso)
            add(f"country:{iso}", "territory", name, ter_units[iso], iso, parents, (iso, m49_name))

    # --- EEZs
    eez = units[~units["is_high_seas"]]
    for mrgid, grp in eez.groupby("eez_mrgid"):
        sovs = list(dict.fromkeys(s for l in grp["sovereigns"] for s in l))
        add(f"eez:{int(mrgid)}", "eez", grp["eez_name"].iloc[0], grp["unit_id"], sovs[0] if len(sovs) == 1 else None,
            [f"country:{s}" for s in sovs], (grp["eez_name"].iloc[0],))

    # --- IHO seas and high seas
    for sea, grp in units.groupby("iho_sea"):
        add(f"iho:{C.slug(sea)}", "iho", sea, grp["unit_id"], aliases=(sea,))
        hs = grp[grp["is_high_seas"]]
        if len(hs):
            nm = hs["name"].iloc[0]
            add(f"highseas:{C.slug(sea)}", "highseas", nm, hs["unit_id"], parents=["highseas:all", f"iho:{C.slug(sea)}"],
                aliases=(nm, f"ABNJ {sea}"))
    hs_all = units[units["is_high_seas"]]
    add("highseas:all", "highseas", "High seas (ABNJ)", hs_all["unit_id"],
        aliases=("High seas", "ABNJ", "Areas beyond national jurisdiction", "International waters"))

    # --- UN M49 regions, sub-regions, intermediate regions
    for col, kind in (("un_region", "region"), ("un_subregion", "subregion"),
                      ("un_intermediate_region", "subregion")):
        for name, grp in units[units[col].notna()].groupby(col):
            if col == "un_subregion" and name == LAC:
                add(f"region:{C.slug(LAC)}", "region", LAC, grp["unit_id"], parents=["region:americas"],
                    aliases=(LAC, "Latin America", "LAC", "Latin America & Caribbean"))
                continue
            parents = []
            if col != "un_region":
                parents = [f"region:{C.slug(r)}" for r in grp["un_region"].dropna().unique()]
                if col == "un_intermediate_region":
                    parents += [f"region:{C.slug(LAC)}" if s == LAC else f"subregion:{C.slug(s)}"
                                for s in grp["un_subregion"].dropna().unique()]
            add(f"{kind}:{C.slug(name)}", kind, name, grp["unit_id"], parents=parents, aliases=(name,))

    arctic = units[units["iho_sea"].isin(ARCTIC_SEAS)]
    add("region:arctic", "region", "Arctic", arctic["unit_id"], aliases=("Arctic", "Arctic Ocean", "Arctic region"))

    pl = pd.DataFrame(places)
    assert pl["place_id"].is_unique, pl["place_id"][pl["place_id"].duplicated()].tolist()
    pl.to_parquet(tables / "places.parquet", index=False)
    return ut, pl


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m pipeline.build.places")
    ap.add_argument("--curated", type=Path, default=C.build_dir() / "curated")
    ap.add_argument("--release", type=Path, default=C.release_dir())
    ap.add_argument("--m49", type=Path, default=Path(os.environ.get("GDSC_M49_CSV", Path(__file__).resolve().parents[1] / "data" / "m49.csv")))
    a = ap.parse_args(argv)
    ut, pl = build(a.curated, a.release, a.m49)
    print(f"units: {len(ut)}; places: {len(pl)} {pl['kind'].value_counts().to_dict()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
