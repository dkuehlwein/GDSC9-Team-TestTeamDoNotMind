"""Split atomic units into faces by the set of layers that cover them.

Input : curated GeoParquet files (see docs/wiki/contracts.md and plan.md).
        - eez.parquet: one row per atomic unit (unit_id, geometry, ...).
        - every other dataset: rows with layer_id, geometry, geometry_kind.
Output: release/tables/{combos,faces}.parquet, release/layers.json and
        $SCRATCH/faces_geom.parquet (face geometries, kept for later split passes).
v2 (`--add-layer <id>`, ADR 0013): splits those faces again by our v2 layers (ISA, APEIs,
        seamounts) into release/v2/tables/{faces_v2,combos_v2}.parquet and release/v2/layers.json,
        one layer at a time, without touching any v1 output.

Method: for each unit, take the layer polygons that touch it (STRtree), union
them per layer inside the unit, and split the unit's faces into "inside" and
"outside" each layer in turn. Areas are geodesic (pyproj.Geod, WGS84).
Units run in parallel processes.
"""
from __future__ import annotations

import argparse
import json
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from pyproj import Geod

GEOD = Geod(ellps="WGS84")
MIN_FACE_KM2 = 1e-4  # drop slivers below 100 m2

# Layer registry: append-only. Category drives the indicator maths.
LAYER_META = {
    "wdpa.mpa.designated": ("wdpa-mpa", "protected", "WDPA marine protected areas (designated, inscribed, established)"),
    "wdpa.mpa.proposed": ("wdpa-mpa", "protected", "WDPA marine protected areas (proposed)"),
    "wdpa.oecm": ("wdpa-oecm", "protected", "OECMs (other effective area-based conservation measures)"),
    "mpatlas.full": ("mpatlas", "protected", "MPAtlas fully protected zones"),
    "mpatlas.high": ("mpatlas", "protected", "MPAtlas highly protected zones"),
    "mpatlas.other": ("mpatlas", "protected", "MPAtlas less protected zones (light, minimal or incompatible)"),
    "ebsa": ("ebsa", "important", "Ecologically or Biologically Significant Marine Areas"),
    "imma": ("imma", "important", "Important Marine Mammal Areas (IUCN)"),  # added 2026-11-14.2
    "kba": ("kba", "important", "Key Biodiversity Areas (marine part)"),  # added 2026-11-21.1
    "isra": ("isra", "important", "Important Shark and Ray Areas (marine part)"),  # added 2026-12-05.1
    # added 2026-12-13 (WWF office hours): MPAtlas zones with no protection level yet
    "mpatlas.unassessed": ("mpatlas", "protected", "MPAtlas zones with no protection level yet (unassessed)"),
    # added 2026-12-15 (scientific remediation): zones sharing one polygon with conflicting levels
    "mpatlas.unresolved": ("mpatlas", "protected",
                           "MPAtlas zones whose level cannot be placed (one shape, conflicting levels)"),
}

# v2 layers (our additions, ADR 0013): split into the v1 faces by the incremental --add-layer
# pass, written to release/v2/. They never enter LAYER_META, faces.parquet or combos.parquet,
# so every v1 number and bitmask stays byte-identical. Categories:
#   use            human use of the sea: a threat and a cost, never protection
#   other_measure  an area-based measure that is not an MPA (opt-in for % protected)
#   habitat        a mapped habitat (ecological value), like "important" but physical
V2_LAYER_META = {
    "isa.nodules": ("isa-nodules", "use", "ISA exploration contracts: polymetallic nodules (Feb 2022)"),
    "isa.sulfides": ("isa-sulfides", "use", "ISA exploration contracts: polymetallic sulphides (Jul 2024)"),
    "isa.crusts": ("isa-crusts", "use", "ISA exploration contracts: cobalt-rich crusts (Jul 2024)"),
    "isa.apei": ("isa-apei", "other_measure", "ISA Areas of Particular Environmental Interest (May 2022)"),
    "seamounts": ("seamounts", "habitat", "Seamounts (Harris et al. 2014)"),
}
V2_CATEGORIES = ("use", "other_measure", "habitat")


def geodesic_km2(geom) -> float:
    if geom is None or geom.is_empty:
        return 0.0
    # Clamp latitude off the poles: pyproj.Geod returns NaN for rings touching ±90°.
    geom = shapely.transform(shapely.force_2d(geom), lambda c: np.column_stack([c[:, 0], np.clip(c[:, 1], -89.9999, 89.9999)]))
    area, _ = GEOD.geometry_area_perimeter(geom)
    return abs(area) / 1e6


def _polys(geom):
    """Keep only polygonal parts of a geometry (overlay can return lines/points)."""
    if geom is None or geom.is_empty:
        return None
    if geom.geom_type in ("Polygon", "MultiPolygon"):
        return geom
    parts = [g for g in shapely.get_parts(geom) if g.geom_type in ("Polygon", "MultiPolygon")]
    return shapely.union_all(parts) if parts else None


# Worker state, filled once per process.
_LAYERS: dict[str, tuple[np.ndarray, shapely.STRtree]] = {}


def _init_worker(layer_files: dict[str, str]) -> None:
    for layer_id, path in layer_files.items():
        geoms = gpd.read_parquet(path).geometry.values
        _LAYERS[layer_id] = (geoms, shapely.STRtree(geoms))


def _split_unit(args):
    unit_id, unit_wkb, layer_order = args
    unit = shapely.from_wkb(unit_wkb)
    faces: list[tuple[shapely.Geometry, frozenset]] = [(unit, frozenset())]
    for layer_id in layer_order:
        geoms, tree = _LAYERS[layer_id]
        idx = tree.query(unit, predicate="intersects")
        if len(idx) == 0:
            continue
        cover = _polys(shapely.intersection(shapely.union_all(geoms[idx]), unit))
        if cover is None:
            continue
        cover_prep = cover
        shapely.prepare(cover_prep)
        nxt = []
        for g, combo in faces:
            if not shapely.intersects(g, cover_prep):
                nxt.append((g, combo))
                continue
            inside = _polys(shapely.intersection(g, cover_prep))
            outside = _polys(shapely.difference(g, cover_prep))
            if inside is not None:
                nxt.append((inside, combo | {layer_id}))
            if outside is not None:
                nxt.append((outside, combo))
        faces = nxt
    out = []
    for g, combo in faces:
        a = geodesic_km2(g)
        if a >= MIN_FACE_KM2:
            out.append((unit_id, tuple(sorted(combo)), a, shapely.to_wkb(g)))
    return out


def _prepare_layers(curated: Path, work: Path, only: set[str] | None = None, prefix: str = "layer_") -> dict[str, str]:
    """Write one geometry-only parquet per layer (polygons only; points excluded).
    `only` (v2 --add-layer): keep just these layer ids and ignore every other row."""
    work.mkdir(parents=True, exist_ok=True)
    frames = []
    for f in sorted(curated.glob("*.parquet")):
        if f.stem == "eez":
            continue
        df = gpd.read_parquet(f)
        if "layer_id" not in df.columns:
            continue
        if only is not None:
            df = df[df["layer_id"].isin(only)]
        if "geometry_kind" in df.columns:
            df = df[df["geometry_kind"] != "point"]
        frames.append(df[["layer_id", "geometry"]])
    allf = pd.concat(frames, ignore_index=True)
    unknown = sorted(set(allf.layer_id) - set(LAYER_META if only is None else V2_LAYER_META))
    if unknown:
        raise SystemExit(f"layer_id not in registry: {unknown}")
    files = {}
    for layer_id, grp in allf.groupby("layer_id"):
        geoms = shapely.make_valid(grp.geometry.values)
        geoms = np.array([_polys(g) for g in geoms], dtype=object)
        geoms = geoms[[g is not None for g in geoms]]
        p = work / f"{prefix}{layer_id}.parquet"
        gpd.GeoDataFrame(geometry=geoms, crs="EPSG:4326").to_parquet(p)
        files[layer_id] = str(p)
        print(f"layer {layer_id}: {len(geoms)} polygons")
    return files


def build(curated: Path, release: Path, work: Path, workers: int, release_id: str) -> None:
    units = gpd.read_parquet(curated / "eez.parquet")
    layer_files = _prepare_layers(curated, work)
    layer_order = sorted(layer_files)
    # Largest units first so the pool stays busy.
    units = units.assign(_n=shapely.get_num_coordinates(units.geometry.values)).sort_values("_n", ascending=False)
    jobs = [(int(u), shapely.to_wkb(g), layer_order) for u, g in zip(units.unit_id, units.geometry.values)]
    rows = []
    with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker, initargs=(layer_files,)) as ex:
        for i, res in enumerate(ex.map(_split_unit, jobs, chunksize=1)):
            rows.extend(res)
            if (i + 1) % 50 == 0:
                print(f"units done: {i + 1}/{len(jobs)}", flush=True)

    combos = sorted({r[1] for r in rows})
    combo_id = {c: i for i, c in enumerate(combos)}
    tables = release / "tables"
    tables.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"combo_id": np.arange(len(combos), dtype="int32"), "layers": [list(c) for c in combos]}).to_parquet(
        tables / "combos.parquet", index=False
    )
    faces = pd.DataFrame(
        {
            "unit_id": np.array([r[0] for r in rows], dtype="int32"),
            "combo_id": np.array([combo_id[r[1]] for r in rows], dtype="int32"),
            "area_km2": np.array([r[2] for r in rows], dtype="float64"),
        }
    )
    faces = faces.groupby(["unit_id", "combo_id"], as_index=False)["area_km2"].sum()
    faces.to_parquet(tables / "faces.parquet", index=False)
    gpd.GeoDataFrame(
        {"unit_id": [r[0] for r in rows], "combo_id": [combo_id[r[1]] for r in rows]},
        geometry=shapely.from_wkb([r[3] for r in rows]),
        crs="EPSG:4326",
    ).to_parquet(work / "faces_geom.parquet")

    # Keep the release a layer first appeared in; only new layers get this release id.
    old = {}
    if (release / "layers.json").exists():
        old = {l["layer_id"]: l.get("added_in") for l in json.loads((release / "layers.json").read_text())["layers"]}
    layers = [
        {"layer_id": lid, "dataset_id": m[0], "category": m[1], "label": m[2], "added_in": old.get(lid) or release_id}
        for lid, m in LAYER_META.items()
    ]
    (release / "layers.json").write_text(json.dumps({"layers": layers}, indent=2))

    # Self-check: faces of each unit must add up to the unit's area.
    unit_area = units.set_index("unit_id")["area_km2"] if "area_km2" in units else None
    if unit_area is not None:
        s = faces.groupby("unit_id")["area_km2"].sum()
        rel = ((s - unit_area.reindex(s.index)).abs() / unit_area.reindex(s.index)).max()
        print(f"max relative face-sum error vs unit area: {rel:.2e}")
    print(f"{len(faces)} faces, {len(combos)} combos")


# -- v2: incremental per-layer pass (ADR 0013) -----------------------------------------------
def _split_pieces(args):
    """Split the pieces of one unit by the given v2 layers. A piece is
    (combo_id, v2 layers tuple, area_km2, wkb). The part outside a layer keeps the piece's
    area minus the inside parts, so the pieces of a v1 face always add up to that face."""
    unit_id, pieces, layer_order = args
    out = []
    for combo_id, v2, area, wkb in pieces:
        parts = [(shapely.from_wkb(wkb), tuple(v2), float(area))]
        for layer_id in layer_order:
            geoms, tree = _LAYERS[layer_id]
            nxt = []
            for g, combo, a in parts:
                idx = tree.query(g, predicate="intersects")
                if len(idx) == 0:
                    nxt.append((g, combo, a))
                    continue
                cover = _polys(shapely.intersection(shapely.union_all(geoms[idx]), g))
                inside_a = geodesic_km2(cover) if cover is not None else 0.0
                if cover is None or inside_a < MIN_FACE_KM2:
                    nxt.append((g, combo, a))
                    continue
                inside_a = min(inside_a, a)
                nxt.append((cover, tuple(sorted(combo + (layer_id,))), inside_a))
                if a - inside_a >= MIN_FACE_KM2:
                    outside = _polys(shapely.difference(g, cover))
                    if outside is not None:
                        nxt.append((outside, combo, a - inside_a))
                elif a - inside_a > 0:
                    # sliver outside: give it to the inside part so the face total is kept
                    g2, c2, a2 = nxt[-1]
                    nxt[-1] = (g2, c2, a2 + (a - inside_a))
            parts = nxt
        out.extend((unit_id, combo_id, c, a, shapely.to_wkb(g)) for g, c, a in parts)
    return out


def add_layers(curated_v2: Path, release: Path, work: Path, workers: int, release_id: str,
               layers: list[str], rebuild: bool = False) -> None:
    """Split the v1 faces (faces_geom.parquet) by v2 layers into release/<v2>/tables/
    faces_v2.parquet (unit_id, combo_id, v2_combo_id, area_km2) + combos_v2.parquet and
    release/<v2>/layers.json. Incremental: an existing $work/faces_v2_geom.parquet is split
    only by the layers not yet in it; --rebuild starts again from the v1 faces."""
    unknown = sorted(set(layers) - set(V2_LAYER_META))
    if unknown:
        raise SystemExit(f"not v2 layers: {unknown} (known: {sorted(V2_LAYER_META)})")
    v2_geom = work / "faces_v2_geom.parquet"
    if v2_geom.exists() and not rebuild:
        base = gpd.read_parquet(v2_geom)
        have = sorted({lid for c in base["v2_layers"] for lid in c})
        done = json.loads((work / "faces_v2_layers.json").read_text()) if (work / "faces_v2_layers.json").exists() else have
        todo = [lid for lid in layers if lid not in done]
        skipped = sorted(set(layers) - set(todo))
        if skipped:
            print(f"already split, skipped (use --rebuild to redo): {skipped}")
        pieces_v2 = [tuple(c) for c in base["v2_layers"]]
    else:
        base = gpd.read_parquet(work / "faces_geom.parquet")
        done, todo = [], list(dict.fromkeys(layers))
        pieces_v2 = [()] * len(base)
        base["area_km2"] = [geodesic_km2(g) for g in base.geometry.values]
    if todo:
        files = _prepare_layers(curated_v2, work, only=set(todo), prefix="v2layer_")
        missing = sorted(set(todo) - set(files))
        if missing:
            raise SystemExit(f"no curated rows for {missing} in {curated_v2}: run python -m pipeline.v2 adapters")
        by_unit: dict[int, list] = {}
        for u, c, v2, a, g in zip(base.unit_id, base.combo_id, pieces_v2, base.area_km2, base.geometry.values):
            by_unit.setdefault(int(u), []).append((int(c), v2, float(a), shapely.to_wkb(g)))
        jobs = sorted(((u, p, sorted(files)) for u, p in by_unit.items()), key=lambda j: -sum(len(x[3]) for x in j[1]))
        rows = []
        with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker, initargs=(files,)) as ex:
            for i, res in enumerate(ex.map(_split_pieces, jobs, chunksize=1)):
                rows.extend(res)
                if (i + 1) % 100 == 0:
                    print(f"units done: {i + 1}/{len(jobs)}", flush=True)
        base = gpd.GeoDataFrame(
            {"unit_id": np.array([r[0] for r in rows], dtype="int32"),
             "combo_id": np.array([r[1] for r in rows], dtype="int32"),
             "v2_layers": [list(r[2]) for r in rows], "area_km2": np.array([r[3] for r in rows], dtype="float64")},
            geometry=shapely.from_wkb([r[4] for r in rows]), crs="EPSG:4326")
        base.to_parquet(v2_geom)
        done = sorted(set(done) | set(todo))
        (work / "faces_v2_layers.json").write_text(json.dumps(done))

    combos = sorted({tuple(c) for c in base["v2_layers"]})
    cid = {c: i for i, c in enumerate(combos)}
    tables = release / "tables"
    tables.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"v2_combo_id": np.arange(len(combos), dtype="int32"), "layers": [list(c) for c in combos]}).to_parquet(
        tables / "combos_v2.parquet", index=False)
    faces = pd.DataFrame({"unit_id": base.unit_id.to_numpy("int32"), "combo_id": base.combo_id.to_numpy("int32"),
                          "v2_combo_id": np.array([cid[tuple(c)] for c in base["v2_layers"]], dtype="int32"),
                          "area_km2": base.area_km2.to_numpy("float64")})
    faces = faces.groupby(["unit_id", "combo_id", "v2_combo_id"], as_index=False)["area_km2"].sum()
    faces.to_parquet(tables / "faces_v2.parquet", index=False)

    old = {}
    if (release / "layers.json").exists():
        old = {l["layer_id"]: l.get("added_in") for l in json.loads((release / "layers.json").read_text())["layers"]}
    reg = [{"layer_id": lid, "dataset_id": m[0], "category": m[1], "label": m[2],
            "added_in": old.get(lid) or release_id, "split": lid in done}
           for lid, m in V2_LAYER_META.items()]
    (release / "layers.json").write_text(json.dumps({"layers": reg, "categories": list(V2_CATEGORIES),
                                                     "joins": "faces_v2.(unit_id, combo_id) = faces.(unit_id, combo_id)"},
                                                    indent=2))
    # Self-check against the v1 faces: the v2 pieces of each v1 face add up to it.
    v1 = release.parent / "tables" / "faces.parquet"
    if v1.exists():
        f1 = pd.read_parquet(v1).set_index(["unit_id", "combo_id"])["area_km2"]
        f2 = faces.groupby(["unit_id", "combo_id"])["area_km2"].sum().reindex(f1.index)
        rel = ((f2 - f1).abs() / f1.clip(lower=1e-9)).max()
        print(f"max relative error of v2 pieces vs v1 faces: {rel:.2e}")
    print(f"{len(faces)} v2 face rows, {len(combos)} v2 combos, layers split: {done}")


def main() -> None:
    scratch = (Path(os.environ["GDSC_BUILD_DIR"]) if os.environ.get("GDSC_BUILD_DIR") else Path(__file__).resolve().parents[2] / ".build-cache" / "gdsc-build")  # persistent, gitignored
    ap = argparse.ArgumentParser()
    ap.add_argument("--curated", type=Path, default=scratch / "curated")
    ap.add_argument("--release", type=Path, default=Path(__file__).resolve().parents[2] / "release")
    ap.add_argument("--work", type=Path, default=scratch / "faces-work")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    ap.add_argument("--release-id", default="2026-11-14.1")
    ap.add_argument("--add-layer", action="append", default=[], metavar="LAYER_ID",
                    help="v2: split the v1 faces by this v2 layer (repeatable) into release/v2/ "
                         f"instead of a v1 build; one of {sorted(V2_LAYER_META)} or 'all'")
    ap.add_argument("--rebuild", action="store_true", help="v2: start again from the v1 faces")
    a = ap.parse_args()
    if a.add_layer:
        layers = sorted(V2_LAYER_META) if "all" in a.add_layer else a.add_layer
        add_layers(scratch / "v2" / "curated", a.release / "v2", a.work, a.workers, a.release_id, layers, a.rebuild)
        return
    build(a.curated, a.release, a.work, a.workers, a.release_id)


if __name__ == "__main__":
    main()
