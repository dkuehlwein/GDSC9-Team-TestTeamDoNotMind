"""Build the frontend's development mock (fixtures + GeoJSON stand-ins for the tiles).

Dev-only. The real data comes from release/ via the backend; this just gives the UI
realistic shapes and contract-shaped JSON while the pipeline is being built.

    uv run --no-project --with pyshp --with shapely python frontend/mock/build_fixtures.py
    node frontend/mock/build_land.mjs      # needs `npm install` in frontend/

Inputs: ../resources/Datasets/EEZ/Intersect_EEZ_IHO_v5_20241010.shp (read-only).
Outputs: frontend/mock/fixtures/*.json and frontend/mock/geo/*.geojson.
The protected areas, OECMs, MPAtlas zones and EBSAs are SYNTHETIC circles, not real sites.
"""
from __future__ import annotations

import json
import math
import random
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

import shapefile
from shapely.geometry import Point, mapping, shape
from shapely.ops import unary_union

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SHP = ROOT / "resources/Datasets/EEZ/Intersect_EEZ_IHO_v5_20241010.shp"
FIX = HERE / "fixtures"
GEO = HERE / "geo"
TOL = 0.15
RELEASE = "mock-2026-11-14.1"

# UN M49 "Latin America and the Caribbean" (sovereign ISO3 codes that hold an EEZ).
LAC = set(
    "ATG ARG BHS BRB BLZ BRA CHL COL CRI CUB DMA DOM ECU SLV GRD GTM GUY HTI HND JAM MEX "
    "NIC PAN PER KNA LCA VCT SUR TTO URY VEN".split()
)
EUROPE = set(
    "ALB BEL BGR HRV CYP DNK EST FIN FRA DEU GRC ISL IRL ITA LVA LTU MLT MNE NLD NOR POL "
    "PRT ROU RUS SVN ESP SWE UKR GBR BIH GEO MCO".split()
)
ARCTIC_SEAS = {
    "Arctic Ocean", "Barentsz Sea", "Kara Sea", "Laptev Sea", "East Siberian Sea",
    "Chukchi Sea", "Beaufort Sea", "Greenland Sea", "Lincoln Sea", "Baffin Bay",
    "White Sea", "The Northwestern Passages", "Davis Strait", "Hudson Bay", "Norwegian Sea",
}


def slug(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def rnd(geom_json):
    """Round coordinates to 3 decimals to keep fixtures small."""
    def r(c):
        if isinstance(c[0], (int, float)):
            return [round(c[0], 3), round(c[1], 3)]
        return [r(x) for x in c]
    geom_json["coordinates"] = r(geom_json["coordinates"])
    return geom_json


def bbox_am(geoms) -> list[float]:
    """bbox that may cross the antimeridian (minx > maxx) when that is narrower."""
    lons, lats = [], []
    for g in geoms:
        polys = getattr(g, "geoms", [g])
        for p in polys:
            xs, ys = p.exterior.coords.xy
            lons += list(xs)
            lats += list(ys)
    a_min, a_max = min(lons), max(lons)
    shifted = [x + 360 if x < 0 else x for x in lons]
    s_min, s_max = min(shifted), max(shifted)
    if (s_max - s_min) + 1 < (a_max - a_min):
        minx = s_min - 360 if s_min > 180 else s_min
        maxx = s_max - 360 if s_max > 180 else s_max
        return [round(minx, 3), round(min(lats), 3), round(maxx, 3), round(max(lats), 3)]
    return [round(a_min, 3), round(min(lats), 3), round(a_max, 3), round(max(lats), 3)]


def km2(geom) -> float:
    """Rough area: degrees^2 scaled by cos(latitude). Good enough for a mock."""
    if geom.is_empty:
        return 0.0
    lat = geom.centroid.y
    return geom.area * 111.32 * 111.32 * max(math.cos(math.radians(lat)), 0.05)


def clean(g):
    """Drop holes and slivers; return a (Multi)Polygon or None."""
    from shapely.geometry import MultiPolygon, Polygon
    parts = [Polygon(p.exterior) for p in getattr(g, "geoms", [g])
             if isinstance(p, Polygon) and p.area > 0.02]
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else MultiPolygon(parts)


def fc(features):
    return {"type": "FeatureCollection", "features": features}


def write(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, separators=(",", ":"), ensure_ascii=False))
    print(f"{path.relative_to(ROOT)}  {path.stat().st_size / 1024:.0f} KB")


def main():
    r = shapefile.Reader(str(SHP))
    names = [f[0] for f in r.fields[1:]]
    units, un_iso = [], {}
    for i, sr in enumerate(r.iterShapeRecords()):
        rec = dict(zip(names, sr.record))
        g = clean(shape(sr.shape.__geo_interface__).simplify(TOL, preserve_topology=False).buffer(0))
        if g is None:
            continue
        for k in ("1", "2", "3"):
            if rec[f"UN_SOV{k}"] and rec[f"ISO_SOV{k}"]:
                un_iso[int(rec[f"UN_SOV{k}"])] = rec[f"ISO_SOV{k}"]
            if rec[f"UN_TER{k}"] and rec[f"ISO_TER{k}"]:
                un_iso[int(rec[f"UN_TER{k}"])] = rec[f"ISO_TER{k}"]
        sovs = [rec[f"ISO_SOV{k}"] for k in "123" if rec[f"ISO_SOV{k}"]]
        if not sovs:
            continue
        units.append({
            "unit_id": i, "geom": g, "eez_mrgid": int(rec["EEZ_MRGID"]), "eez_name": rec["EEZ"],
            "iho_sea": rec["IHO_Sea"], "iho_mrgid": int(rec["IHO_MRGID"]), "sovereigns": sovs,
            "sov_name": rec["SOVEREIGN1"], "territory": rec["TERRITORY1"],
        })

    # ---- geo stand-ins for tiles ----
    write(GEO / "units.geojson", fc([
        {"type": "Feature", "properties": {"unit_id": u["unit_id"], "iho_sea": u["iho_sea"],
                                           "is_high_seas": False},
         "geometry": rnd(mapping(u["geom"]))} for u in units]))

    by_eez = defaultdict(list)
    for u in units:
        by_eez[u["eez_mrgid"]].append(u)
    eez_feats, eez_geom = [], {}
    for mrgid, us in by_eez.items():
        g = clean(unary_union([u["geom"].buffer(0.01) for u in us]).buffer(-0.01).simplify(TOL / 2))
        if g is None:
            continue
        eez_geom[mrgid] = g
        eez_feats.append({"type": "Feature", "properties": {
            "place_id": f"eez:{mrgid}", "country_id": f"country:{us[0]['sovereigns'][0]}",
            "name": us[0]["eez_name"], "sovereigns": ",".join(us[0]["sovereigns"])},
            "geometry": rnd(mapping(g))})
    write(GEO / "eez.geojson", fc(eez_feats))
    write(HERE / "un_iso.json", {str(k): v for k, v in sorted(un_iso.items())})

    # ---- synthetic sites ----
    rng = random.Random(20261114)
    mpa, oecm, mpat, ebsa = [], [], [], []
    designations = ["Marine Park", "Nature Reserve", "Marine Protected Area", "National Park",
                    "Marine Reserve", "Ramsar Site"]
    big = sorted(by_eez, key=lambda m: -eez_geom[m].area)
    n = 0
    for mrgid in big[:140]:
        g = eez_geom[mrgid]
        us = by_eez[mrgid]
        iso = us[0]["sovereigns"][0]
        minx, miny, maxx, maxy = g.bounds
        span = max(maxx - minx, maxy - miny)
        for kind in ("mpa", "mpa", "oecm", "mpatlas", "ebsa", "ebsa"):
            for _ in range(20):
                p = Point(rng.uniform(minx, maxx), rng.uniform(miny, maxy))
                if g.contains(p):
                    break
            else:
                continue
            c = p.buffer(span * rng.uniform(0.04, 0.12), 12).intersection(g)
            if c.is_empty:
                continue
            n += 1
            geom = rnd(mapping(c))
            if kind == "mpa":
                status = rng.choice(["Designated", "Designated", "Designated", "Proposed"])
                mpa.append((c, {"feature_id": f"wdpa:{555000000 + n}",
                                "name": f"{us[0]['sov_name']} {rng.choice(['Reef', 'Bank', 'Bay', 'Shelf', 'Canyon'])} {rng.choice(designations)}",
                                "status": status, "designation": rng.choice(designations), "iso3": iso,
                                "layer_id": "wdpa.mpa.designated" if status == "Designated" else "wdpa.mpa.proposed"}, geom))
            elif kind == "oecm":
                oecm.append((c, {"feature_id": f"wdpa:{556000000 + n}", "name": f"{us[0]['sov_name']} Fisheries Closure {n}",
                                 "status": "Designated", "designation": "Fisheries management area",
                                 "iso3": iso, "layer_id": "wdpa.oecm"}, geom))
            elif kind == "mpatlas":
                lvl = rng.choice(["full", "high", "light", "minimal"])
                mpat.append((c, {"feature_id": f"mpatlas:{9000 + n}", "name": f"{us[0]['sov_name']} Zone {n}",
                                 "protection_level": lvl,
                                 "layer_id": f"mpatlas.{lvl if lvl in ('full', 'high') else 'other'}"}, geom))
            else:
                ebsa.append((c, {"feature_id": f"ebsa:{slug(us[0]['eez_name'])}-{n}",
                                 "name": f"{us[0]['iho_sea']} Ecologically Significant Area {n}"}, geom))

    protected_union = unary_union([c for c, p, _ in mpa if p["status"] == "Designated"] + [c for c, _, _ in oecm])
    for c, p, _ in ebsa:
        share = km2(c.intersection(protected_union)) / max(km2(c), 1e-9)
        p["protected_share"] = round(min(share, 1.0), 3)
        p["is_gap"] = share <= 0.0
    for name, rows in (("wdpa-mpa", mpa), ("wdpa-oecm", oecm), ("mpatlas", mpat), ("ebsa", ebsa)):
        write(GEO / f"{name}.geojson", fc([{"type": "Feature", "properties": p, "geometry": g} for _, p, g in rows]))

    highly_union = unary_union([c for c, p, _ in mpat if p["layer_id"] in ("mpatlas.full", "mpatlas.high")])
    important_union = unary_union([c for c, _, _ in ebsa])
    mpatlas_isos = {"FRA", "AUS", "USA", "GBR", "BRA", "MEX", "CHL", "NZL", "ESP", "PRT", "CAN", "NOR"}

    # ---- places ----
    places = []

    def add_place(pid, kind, name, iso3, us, aliases=(), parents=()):
        places.append({"place_id": pid, "kind": kind, "name": name, "iso3": iso3,
                       "unit_ids": sorted(u["unit_id"] for u in us),
                       "bbox": bbox_am([u["geom"] for u in us]),
                       "parent_ids": list(parents), "aliases": list(aliases)})

    by_country = defaultdict(list)
    country_name = {}
    for u in units:
        by_country[u["sovereigns"][0]].append(u)
        country_name.setdefault(u["sovereigns"][0], u["sov_name"])
    for iso, us in by_country.items():
        parents = ["region:latin-america-and-the-caribbean"] if iso in LAC else []
        parents += ["region:europe"] if iso in EUROPE else []
        aliases = {"FRA": ["France métropolitaine", "French Republic"], "GBR": ["UK", "Britain"],
                   "USA": ["US", "America"]}.get(iso, [])
        add_place(f"country:{iso}", "country", country_name[iso], iso, us, aliases, parents)
    for mrgid, us in by_eez.items():
        add_place(f"eez:{mrgid}", "eez", us[0]["eez_name"], us[0]["sovereigns"][0], us,
                  parents=[f"country:{us[0]['sovereigns'][0]}"])
    by_iho = defaultdict(list)
    for u in units:
        by_iho[u["iho_sea"]].append(u)
    for sea, us in by_iho.items():
        add_place(f"iho:{slug(sea)}", "iho", sea, None, us)
    add_place("region:arctic", "region", "Arctic", None,
              [u for u in units if u["iho_sea"] in ARCTIC_SEAS], aliases=["Arctic region", "Arctic Ocean and adjacent seas"])
    add_place("region:latin-america-and-the-caribbean", "region", "Latin America and the Caribbean", None,
              [u for u in units if u["sovereigns"][0] in LAC], aliases=["Latin America", "LAC"])
    add_place("region:europe", "region", "Europe", None, [u for u in units if u["sovereigns"][0] in EUROPE])
    write(FIX / "places.json", {"places": places})

    # ---- indicators per place (combined in the mock server by summing km2) ----
    unit_area = {u["unit_id"]: km2(u["geom"]) for u in units}
    ugeom = {u["unit_id"]: u["geom"] for u in units}
    per_unit = {}
    for uid, g in ugeom.items():
        prot = g.intersection(protected_union) if g.intersects(protected_union) else None
        high = g.intersection(highly_union) if g.intersects(highly_union) else None
        imp = g.intersection(important_union) if g.intersects(important_union) else None
        imp_prot = imp.intersection(protected_union) if imp is not None and not imp.is_empty else None
        per_unit[uid] = {
            "area": unit_area[uid],
            "prot": km2(prot) if prot is not None else 0.0,
            "high": km2(high) if high is not None else 0.0,
            "imp": km2(imp) if imp is not None else 0.0,
            "imp_prot": km2(imp_prot) if imp_prot is not None else 0.0,
        }
    unit_iso = {u["unit_id"]: u["sovereigns"][0] for u in units}
    write(FIX / "unit_stats.json", {
        "release": RELEASE,
        "mpatlas_iso3": sorted(mpatlas_isos),
        "units": {str(k): {**{kk: round(vv, 1) for kk, vv in v.items()}, "iso3": unit_iso[k]}
                  for k, v in per_unit.items()},
    })


if __name__ == "__main__":
    main()
