"""OBIS + GBIF gridded marine species (`speciesgrids`, 20261014 snapshot) -> `species`.

Input (on the build laptop):
  $GDSC_V2_RAW_DIR/obis-speciesgrids/*.parquet  (64 GeoParquet files, ~1.5 GB, H3 res 7 ~5 km²)

Filters:
  - Keep Animalia (`kingdom == "Animalia"`), drop explicitly non-marine (`marine is False`)
    and rows without an accepted AphiaID or species name.
  - Spatial join: each H3 cell's point goes to the 0.1° sea grid cell it falls in
    (`grid_cells.parquet` for units/places, `site_cells.parquet` for important sites). A place or
    site gets every species of every 0.1° cell it touches, so small sites (down to 0.01 km² ISRAs)
    are never dropped but can include animals recorded just outside them.
  - Entities: places (same units as the API default scope, disputed waters left out), "world",
    important sites (EBSA, IMMA, KBA, ISRA, from `site_cells`) and, since 2026-12-13, MPAs, OECMs,
    seamounts and vent fields (build-only `species_site_cells.parquet` from
    `python -m pipeline.v2.build.grid --only species-sites`; vents and point-only MPAs get the
    one cell they fall in). Site keys as in docs/wiki/architecture.md ("wdpa-mpa:<pid>").

Outputs in `release/v2/tables/`:
  - `species_catalog.parquet`: one row per AphiaID (names, plain group, Red List category, optional Wikimedia photo)
  - `species_summaries.parquet`: one row per place_id / site_id (counts, survey effort, cell coverage, top 12 headline cards)
  - `species_lists.parquet`: sorted by `entity_id` for on-demand pyarrow filter pushdown (never loaded into RAM)

Licence: CC BY-NC 4.0 (cite OBIS, GBIF, WoRMS, IUCN Red List 2023-1).
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Iterable

import pyarrow as pa
import pyarrow.parquet as pq

from ocean_core.species import (
    GROUP_LABELS,
    REDLIST_LABELS,
    THREATENED_CATS,
    classify_group,
    clean_latin,
    headline_sort_key,
    is_headline_eligible,
    lookup_species_meta,
)

DATASET_ID = "species"
DIR = "obis-speciesgrids"

DATASETS = {
    DATASET_ID: {
        "title": "Marine species recorded (OBIS + GBIF speciesgrids)",
        "description": (
            "Gridded marine animal observations from OBIS (Oct 2023) and GBIF (May 2024) on an H3 "
            "resolution-7 grid (~5 km²), with IUCN Red List 2023-1 categories and survey-effort metrics."
        ),
        "category": "ecology",
        "card": "ecological_value",
        "layers": [],
        "as_of": "2026-10-14",
        "caveats": ["species_survey_bias", "species_redlist_snapshot", "v2_our_addition"],
    }
}

COMMON_META = {
    "source_id": "obis-speciesgrids",
    "source_url": "https://obis.org/data/access/",
    "version": "20261014 (OBIS 2023-10 · GBIF 2024-05 · Red List 2023-1)",
    "release_date": "2026-10-14",
    "citation": "OBIS & GBIF speciesgrids (20261014 snapshot); WoRMS Editorial Board (CC BY 4.0); IUCN Red List 2023-1.",
}

UNCERTAIN_TOKENS = (" sp.", " spp.", " cf.", " aff.", " indet", "?", "/")


# IUCN Red List categories ([Ours] 2026-12-13). The 20261014 speciesgrids snapshot we build from
# has no `category` column (the OBIS build adds it only when a Red List file is configured), so
# every species came out "not threatened". The categories come from the earlier speciesgrids
# build at s3://obis-products/speciesgrids/h3_7/ (IUCN Red List 2023-1, CC BY-NC 4.0), kept as
# a small table in pipeline/data/species_redlist.csv (AphiaID -> CR/EN/VU). Refresh it with
# `python -m pipeline.v2 species-redlist`; apply it to built tables with
# `python -m pipeline.v2 species-rescore` (no 1.5 GB re-run needed).
REDLIST_CSV = Path(__file__).resolve().parents[2] / "data" / "species_redlist.csv"
REDLIST_SOURCE = "s3://obis-products/speciesgrids/h3_7/"
_REDLIST_CACHE: dict[int, str] | None = None


def load_redlist(path: Path | None = None) -> dict[int, str]:
    """AphiaID -> threatened Red List category (CR, EN, VU) from the committed table."""
    global _REDLIST_CACHE
    if path is None and _REDLIST_CACHE is not None:
        return _REDLIST_CACHE
    out: dict[int, str] = {}
    src = Path(path or REDLIST_CSV)
    if src.exists():
        for line in src.read_text(encoding="utf-8").splitlines()[1:]:
            aid, _, cat = line.partition(",")
            cat = cat.strip().upper()
            if aid.strip().isdigit() and cat in THREATENED_CATS:
                out[int(aid)] = cat
    if path is None:
        _REDLIST_CACHE = out
    return out


def redlist_category(aphia_id: Any, raw: Any = None) -> str | None:
    """The row's own category if it has a known one, else the committed Red List table."""
    rl = (str(raw).strip().upper() if raw else "") or None
    if rl in REDLIST_LABELS:
        return rl
    try:
        return load_redlist().get(int(aphia_id))
    except (TypeError, ValueError):
        return None


def refresh_redlist(out: Path | None = None) -> dict[str, int]:
    """Rebuild pipeline/data/species_redlist.csv from the earlier speciesgrids build on S3
    (only the AphiaID and category columns are read; about 30 s)."""
    import pyarrow.compute as pc
    import pyarrow.fs as pafs

    s3 = pafs.S3FileSystem(anonymous=True, region="us-east-1")
    cats: dict[int, str] = {}
    for info in s3.get_file_info(pafs.FileSelector("obis-products/speciesgrids/h3_7")):
        if info.type != pafs.FileType.File:
            continue
        pf = pq.ParquetFile(info.path, filesystem=s3)
        if "category" not in pf.schema_arrow.names:
            continue
        t = pf.read(columns=["AphiaID", "category"])
        t = t.filter(pc.is_valid(t["category"]))
        for aid, cat in zip(t["AphiaID"].to_pylist(), t["category"].to_pylist()):
            cat = (cat or "").strip().upper()
            if aid and cat in THREATENED_CATS:
                cats[int(aid)] = cat
    dest = Path(out or REDLIST_CSV)
    dest.write_text("aphia_id,category\n" + "".join(f"{a},{cats[a]}\n" for a in sorted(cats)), encoding="utf-8")
    global _REDLIST_CACHE
    _REDLIST_CACHE = None
    return {c: sum(1 for v in cats.values() if v == c) for c in ("CR", "EN", "VU")}


def rescore_tables(table_dir: Path) -> dict[str, int]:
    """Apply the Red List table to already built species tables and rewrite them (catalog
    categories, threatened counts, headline order). Species lists and survey effort are kept."""
    table_dir = Path(table_dir)
    cat_rows = pq.read_table(table_dir / "species_catalog.parquet").to_pylist()
    catalog = {int(r["aphia_id"]): r for r in cat_rows}
    for aid, r in catalog.items():
        r["redlist_category"] = redlist_category(aid, r.get("redlist_category"))
    summaries = pq.read_table(table_dir / "species_summaries.parquet",
                              columns=["entity_id", "cells_sampled", "cells_total"]).to_pylist()
    sampled = {r["entity_id"]: r["cells_sampled"] for r in summaries}
    total = {r["entity_id"]: r["cells_total"] for r in summaries}
    entity_species: dict[str, dict[int, list[Any]]] = {eid: {} for eid in sampled}
    lists = pq.ParquetFile(table_dir / "species_lists.parquet")
    for rg in range(lists.metadata.num_row_groups):
        t = lists.read_row_group(rg)
        for eid, aid, rec, fy, ly in zip(*(t[c].to_pylist() for c in
                                           ("entity_id", "aphia_id", "records", "first_year", "last_year"))):
            entity_species.setdefault(eid, {})[int(aid)] = [rec, fy, ly]
    stats = _write_outputs(catalog, entity_species, sampled, total, table_dir)
    stats["threatened_species"] = sum(1 for r in catalog.values() if r["redlist_category"] in THREATENED_CATS)
    return stats


def _is_na(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, float) and math.isnan(v):
        return True
    return False


def filter_species_row(row: dict[str, Any]) -> dict[str, Any] | None:
    """Keep marine Animalia rows with a valid AphiaID and certain species name."""
    kingdom = (row.get("kingdom") or "").strip().lower()
    if kingdom and kingdom != "animalia":
        return None
    if row.get("marine") is False:
        return None
    aid = row.get("AphiaID") or row.get("aphia_id") or row.get("aphiaid")
    if _is_na(aid):
        return None
    try:
        aid_int = int(aid)
    except (ValueError, TypeError):
        return None
    if aid_int <= 0:
        return None

    raw_sci = str(row.get("species") or row.get("scientificName") or row.get("scientific_name") or "").strip()
    if not raw_sci or " " not in raw_sci:
        return None
    low_sci = raw_sci.lower()
    if any(tok in low_sci for tok in UNCERTAIN_TOKENS):
        return None
    sci = clean_latin(raw_sci)

    rl = redlist_category(
        aid_int,
        row.get("category") or row.get("redlist_category") or row.get("iucn_category"),
    )

    grp = classify_group(row.get("class"), row.get("order"), row.get("phylum"))
    meta = lookup_species_meta(sci, fallback_group=grp)
    common = (row.get("vernacularName") or row.get("common_name") or "").strip() or meta.get("common_name")
    if grp == "other" and meta.get("group") in GROUP_LABELS:
        grp = meta["group"]

    records = row.get("records")
    try:
        rec_int = max(1, int(records)) if not _is_na(records) else 1
    except (ValueError, TypeError):
        rec_int = 1

    def _year(v):
        if _is_na(v):
            return None
        try:
            y = int(v)
            return y if 1700 <= y <= 2100 else None
        except (ValueError, TypeError):
            return None

    return {
        "h3": str(row.get("h3") or row.get("cell") or ""),
        "aphia_id": aid_int,
        "scientific_name": sci,
        "common_name": common,
        "group": grp,
        "redlist_category": rl,
        "class_name": (row.get("class") or "").strip() or None,
        "order_name": (row.get("order") or "").strip() or None,
        "family_name": (row.get("family") or "").strip() or None,
        "records": rec_int,
        "first_year": _year(row.get("min_year") or row.get("first_year")),
        "last_year": _year(row.get("max_year") or row.get("last_year")),
        "photo_file": row.get("photo_file") or None,
        "photo_author": row.get("photo_author") or None,
        "photo_licence": row.get("photo_licence") or None,
    }


def build_species_tables(
    cell_rows: Iterable[dict[str, Any]],
    entity_cells: dict[str, set[str]],
    out_dir: Path,
    entity_total_cells: dict[str, int] | None = None,
) -> dict[str, int]:
    """Aggregate filtered speciesgrids cell rows into the three compact v2 Parquet tables.

    Args:
        cell_rows: iterable of raw or filtered cell-species dicts (must include `h3`).
        entity_cells: mapping `entity_id -> set[h3_cell_id]` (from H3 cell–polygon intersection).
        out_dir: directory to write `species_catalog.parquet`, `species_summaries.parquet`, `species_lists.parquet`.
        entity_total_cells: optional total sea H3 cells per entity for cell-coverage calculation.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Invert entity_cells -> cell_to_entities for single-pass streaming aggregation
    cell_to_entities: dict[str, list[str]] = {}
    for eid, cells in entity_cells.items():
        for c in cells:
            cell_to_entities.setdefault(c, []).append(eid)

    catalog: dict[int, dict[str, Any]] = {}
    # entity_id -> aphia_id -> {records, first_year, last_year}
    per_entity_sp: dict[str, dict[int, dict[str, Any]]] = {}
    # entity_id -> set of sampled h3 cells
    per_entity_sampled: dict[str, set[str]] = {}

    kept = 0
    for raw in cell_rows:
        rec = filter_species_row(raw)
        if rec is None:
            continue
        kept += 1
        h3_id = rec["h3"]
        eids = cell_to_entities.get(h3_id)
        if not eids:
            continue

        aid = rec["aphia_id"]
        if aid not in catalog:
            catalog[aid] = {
                "aphia_id": aid,
                "scientific_name": rec["scientific_name"],
                "common_name": rec["common_name"],
                "group": rec["group"],
                "redlist_category": rec["redlist_category"],
                "class_name": rec["class_name"],
                "order_name": rec["order_name"],
                "family_name": rec["family_name"],
                "photo_file": rec["photo_file"],
                "photo_author": rec["photo_author"],
                "photo_licence": rec["photo_licence"],
            }

        for eid in eids:
            per_entity_sampled.setdefault(eid, set()).add(h3_id)
            sp_map = per_entity_sp.setdefault(eid, {})
            cur = sp_map.get(aid)
            if cur is None:
                sp_map[aid] = {
                    "records": rec["records"],
                    "first_year": rec["first_year"],
                    "last_year": rec["last_year"],
                }
            else:
                cur["records"] += rec["records"]
                if rec["first_year"] and (cur["first_year"] is None or rec["first_year"] < cur["first_year"]):
                    cur["first_year"] = rec["first_year"]
                if rec["last_year"] and (cur["last_year"] is None or rec["last_year"] > cur["last_year"]):
                    cur["last_year"] = rec["last_year"]

    # Write species_catalog.parquet
    cat_schema = pa.schema([
        ("aphia_id", pa.int64()),
        ("scientific_name", pa.string()),
        ("common_name", pa.string()),
        ("group", pa.string()),
        ("redlist_category", pa.string()),
        ("class_name", pa.string()),
        ("order_name", pa.string()),
        ("family_name", pa.string()),
        ("photo_file", pa.string()),
        ("photo_author", pa.string()),
        ("photo_licence", pa.string()),
    ])
    cat_rows_sorted = sorted(catalog.values(), key=lambda r: r["aphia_id"])
    pq.write_table(pa.Table.from_pylist(cat_rows_sorted, schema=cat_schema), out_dir / "species_catalog.parquet", compression="zstd")

    # Build summaries & sorted entity-species list
    summary_rows: list[dict[str, Any]] = []
    list_rows: list[dict[str, Any]] = []

    for eid in sorted(entity_cells.keys()):
        sp_map = per_entity_sp.get(eid) or {}
        sampled_cells = len(per_entity_sampled.get(eid) or set())
        total_cells = (entity_total_cells or {}).get(eid, len(entity_cells[eid]))

        items = []
        groups: dict[str, int] = {}
        cr = en = vu = total_records = 0
        min_y: int | None = None
        max_y: int | None = None

        for aid, stats in sp_map.items():
            c = catalog[aid]
            rl = c.get("redlist_category")
            if rl == "CR":
                cr += 1
            elif rl == "EN":
                en += 1
            elif rl == "VU":
                vu += 1
            grp = c.get("group") or "other"
            groups[grp] = groups.get(grp, 0) + 1
            total_records += stats["records"]
            if stats["first_year"] and (min_y is None or stats["first_year"] < min_y):
                min_y = stats["first_year"]
            if stats["last_year"] and (max_y is None or stats["last_year"] > max_y):
                max_y = stats["last_year"]

            items.append({
                "aphia_id": aid,
                "scientific_name": c["scientific_name"],
                "common_name": c["common_name"],
                "group": grp,
                "redlist_category": rl,
                "records": stats["records"],
                "first_year": stats["first_year"],
                "last_year": stats["last_year"],
            })
            list_rows.append({
                "entity_id": eid,
                "aphia_id": aid,
                "records": stats["records"],
                "first_year": stats["first_year"],
                "last_year": stats["last_year"],
            })

        items.sort(key=headline_sort_key)
        headline = [
            {
                "aphia_id": x["aphia_id"],
                "records": x["records"],
                "first_year": x["first_year"],
                "last_year": x["last_year"],
            }
            for x in items
            if is_headline_eligible(x)
        ][:12]

        summary_rows.append({
            "entity_id": eid,
            "species_count": len(sp_map),
            "threatened_count": cr + en + vu,
            "cr_count": cr,
            "en_count": en,
            "vu_count": vu,
            "record_count": total_records,
            "cells_sampled": sampled_cells,
            "cells_total": total_cells,
            "first_year": min_y,
            "last_year": max_y,
            "groups_json": json.dumps(groups, sort_keys=True),
            "headline_json": json.dumps(headline),
        })

    sum_schema = pa.schema([
        ("entity_id", pa.string()),
        ("species_count", pa.int64()),
        ("threatened_count", pa.int64()),
        ("cr_count", pa.int64()),
        ("en_count", pa.int64()),
        ("vu_count", pa.int64()),
        ("record_count", pa.int64()),
        ("cells_sampled", pa.int64()),
        ("cells_total", pa.int64()),
        ("first_year", pa.int64()),
        ("last_year", pa.int64()),
        ("groups_json", pa.string()),
        ("headline_json", pa.string()),
    ])
    pq.write_table(pa.Table.from_pylist(summary_rows, schema=sum_schema), out_dir / "species_summaries.parquet", compression="zstd",
                   row_group_size=1_000)

    list_schema = pa.schema([
        ("entity_id", pa.string()),
        ("aphia_id", pa.int64()),
        ("records", pa.int64()),
        ("first_year", pa.int64()),
        ("last_year", pa.int64()),
    ])
    list_rows.sort(key=lambda r: (r["entity_id"], -(r["records"] or 0)))
    pq.write_table(pa.Table.from_pylist(list_rows, schema=list_schema), out_dir / "species_lists.parquet", compression="zstd",
                   row_group_size=100_000)

    return {
        "kept_rows": kept,
        "species_catalog": len(catalog),
        "entities_summarised": len(summary_rows),
        "entity_species_rows": len(list_rows),
    }


def _wkb_point_to_cell_key(wkb: bytes | None) -> int | None:
    """Decode a 21-byte WKB Point into our 0.1-degree grid cell key (iy * 3600 + ix)."""
    if not wkb or len(wkb) < 21:
        return None
    import struct

    bo = wkb[0]
    fmt = "<dd" if bo == 1 else ">dd"
    lon, lat = struct.unpack_from(fmt, wkb, 5)
    if not (math.isfinite(lon) and math.isfinite(lat)):
        return None
    ix = max(0, min(3599, int(math.floor((lon + 180.0) / 0.1))))
    iy = max(0, min(1799, int(math.floor((lat + 90.0) / 0.1))))
    return iy * 3600 + ix


def _write_outputs(
    catalog: dict[int, dict[str, Any]],
    entity_species: dict[str, dict[int, list[Any]]],
    entity_sampled_cells: dict[str, int],
    entity_total_cells: dict[str, int],
    out_dir: Path,
) -> dict[str, int]:
    """Write species_catalog.parquet, species_summaries.parquet, and species_lists.parquet."""
    out_dir.mkdir(parents=True, exist_ok=True)

    cat_schema = pa.schema([
        ("aphia_id", pa.int64()),
        ("scientific_name", pa.string()),
        ("common_name", pa.string()),
        ("group", pa.string()),
        ("redlist_category", pa.string()),
        ("class_name", pa.string()),
        ("order_name", pa.string()),
        ("family_name", pa.string()),
        ("photo_file", pa.string()),
        ("photo_author", pa.string()),
        ("photo_licence", pa.string()),
    ])
    cat_rows_sorted = [catalog[k] for k in sorted(catalog)]
    pq.write_table(
        pa.Table.from_pylist(cat_rows_sorted, schema=cat_schema),
        out_dir / "species_catalog.parquet",
        compression="zstd",
    )

    summary_rows: list[dict[str, Any]] = []
    list_rows: list[dict[str, Any]] = []

    for eid in sorted(entity_species):
        sp_map = entity_species[eid]
        sampled_cells = entity_sampled_cells.get(eid, 0)
        total_cells = entity_total_cells.get(eid)
        if not sp_map:
            summary_rows.append({
                "entity_id": eid,
                "species_count": 0,
                "threatened_count": 0,
                "cr_count": 0,
                "en_count": 0,
                "vu_count": 0,
                "record_count": 0,
                "cells_sampled": sampled_cells,
                "cells_total": total_cells,
                "first_year": None,
                "last_year": None,
                "groups_json": "{}",
                "headline_json": "[]",
            })
            continue

        groups: dict[str, int] = {}
        cr = en = vu = 0
        total_records = 0
        min_y: int | None = None
        max_y: int | None = None
        items: list[dict[str, Any]] = []

        for aid, agg in sp_map.items():
            rec, fy, ly = agg[0], agg[1], agg[2]
            cat = catalog[aid]
            grp = cat["group"] or "other"
            groups[grp] = groups.get(grp, 0) + 1
            rl = cat.get("redlist_category")
            if rl == "CR":
                cr += 1
            elif rl == "EN":
                en += 1
            elif rl == "VU":
                vu += 1
            total_records += rec
            if fy is not None and (min_y is None or fy < min_y):
                min_y = fy
            if ly is not None and (max_y is None or ly > max_y):
                max_y = ly

            items.append({
                "aphia_id": aid,
                "scientific_name": cat["scientific_name"],
                "common_name": cat["common_name"],
                "group": grp,
                "redlist_category": rl,
                "is_threatened": bool(rl in THREATENED_CATS),
                "records": rec,
                "first_year": fy,
                "last_year": ly,
            })
            list_rows.append({
                "entity_id": eid,
                "aphia_id": aid,
                "records": rec,
                "first_year": fy,
                "last_year": ly,
            })

        items.sort(key=headline_sort_key)
        headline = [
            {
                "aphia_id": x["aphia_id"],
                "records": x["records"],
                "first_year": x["first_year"],
                "last_year": x["last_year"],
            }
            for x in items
            if is_headline_eligible(x)
        ][:12]

        summary_rows.append({
            "entity_id": eid,
            "species_count": len(sp_map),
            "threatened_count": cr + en + vu,
            "cr_count": cr,
            "en_count": en,
            "vu_count": vu,
            "record_count": total_records,
            "cells_sampled": sampled_cells,
            "cells_total": total_cells,
            "first_year": min_y,
            "last_year": max_y,
            "groups_json": json.dumps(groups, sort_keys=True),
            "headline_json": json.dumps(headline),
        })

    sum_schema = pa.schema([
        ("entity_id", pa.string()),
        ("species_count", pa.int64()),
        ("threatened_count", pa.int64()),
        ("cr_count", pa.int64()),
        ("en_count", pa.int64()),
        ("vu_count", pa.int64()),
        ("record_count", pa.int64()),
        ("cells_sampled", pa.int64()),
        ("cells_total", pa.int64()),
        ("first_year", pa.int64()),
        ("last_year", pa.int64()),
        ("groups_json", pa.string()),
        ("headline_json", pa.string()),
    ])
    pq.write_table(
        pa.Table.from_pylist(summary_rows, schema=sum_schema),
        out_dir / "species_summaries.parquet",
        compression="zstd",
        # Small row groups, sorted by entity_id: the server reads one entity by filter pushdown.
        row_group_size=1_000,
    )

    list_schema = pa.schema([
        ("entity_id", pa.string()),
        ("aphia_id", pa.int64()),
        ("records", pa.int64()),
        ("first_year", pa.int64()),
        ("last_year", pa.int64()),
    ])
    list_rows.sort(key=lambda r: (r["entity_id"], -(r["records"] or 0)))
    pq.write_table(
        pa.Table.from_pylist(list_rows, schema=list_schema),
        out_dir / "species_lists.parquet",
        compression="zstd",
        # Small row groups, sorted by entity_id: the server reads one entity by filter pushdown.
        row_group_size=100_000,
    )

    return {
        "species_catalog": len(catalog),
        "entities_summarised": len(summary_rows),
        "entity_species_rows": len(list_rows),
    }


def run(raw_root=None) -> dict:
    """CLI entry point for `python -m pipeline.v2 adapters species` (requires local 1.5 GB snapshot).

    Uses the 0.1-degree sea grid (`grid_cells.parquet`, `site_cells.parquet`) and `places.parquet`
    to spatially assign every OBIS+GBIF speciesgrids row to units, places, and important sites.
    """
    from collections import defaultdict
    import time

    from pipeline.v2 import common as V

    base = Path(raw_root or V.raw_dir()) / DIR
    files = sorted(base.glob("*.parquet"))
    if not files:
        raise FileNotFoundError(
            f"No OBIS speciesgrids parquet files found in {base}. "
            "Run `python -m pipeline.v2 download species` first."
        )

    t0 = time.time()
    v2_tables = V.tables_dir()
    v1_tables = V.release_root().parent / "tables"

    grid_p = v2_tables / "grid_cells.parquet"
    site_p = v2_tables / "site_cells.parquet"
    places_p = v1_tables / "places.parquet"
    for p in (grid_p, site_p, places_p):
        if not p.exists():
            raise FileNotFoundError(f"Required release table missing: {p}")

    # 1. Build 0.1-degree cell_key -> unit_ids and site_ids lookups
    print(f"[species] loading grid/place/site cell maps...", flush=True)
    gc = pq.read_table(grid_p, columns=["ix", "iy", "unit_id"])
    cell_to_units: dict[int, list[int]] = defaultdict(list)
    unit_cells: dict[int, set[int]] = defaultdict(set)
    all_sea_cells: set[int] = set()
    for ix, iy, uid in zip(gc["ix"].to_pylist(), gc["iy"].to_pylist(), gc["unit_id"].to_pylist()):
        ck = iy * 3600 + ix
        all_sea_cells.add(ck)
        if ck not in unit_cells[uid]:
            unit_cells[uid].add(ck)
            cell_to_units[ck].append(uid)
    del gc

    cell_to_sites: dict[int, list[str]] = defaultdict(list)
    site_total_cells: dict[str, int] = defaultdict(int)
    # Important sites (release site_cells) plus, when built, MPAs, OECMs, seamounts and vent fields
    # (`python -m pipeline.v2.build.grid --only species-sites`, keyed by site key "wdpa-mpa:<pid>").
    extra_p = V.build_root() / "grid" / "species_site_cells.parquet"  # grid.species_site_cells_path()
    if not extra_p.exists():
        print(f"[species] {extra_p} missing: MPAs, OECMs, seamounts and vents get no counts "
              "(run `python -m pipeline.v2.build.grid --only species-sites` first)", flush=True)
    for cells_p in (site_p, extra_p):
        if not cells_p.exists():
            continue
        sc = pq.read_table(cells_p, columns=["ix", "iy", "feature_id"])
        for ix, iy, fid in zip(sc["ix"].to_pylist(), sc["iy"].to_pylist(), sc["feature_id"].to_pylist()):
            ck = iy * 3600 + ix
            cell_to_sites[ck].append(fid)
            site_total_cells[fid] += 1
        del sc

    # Same units as the API's default scope (ocean_core.places.place_units): a country or
    # territory leaves out disputed waters (ADR 0016), as /api/indicators does. Before 2026-12-13
    # this read places.parquet unit_ids raw, so country wildlife counts included the disputed
    # pieces the protection figures beside them leave out.
    from ocean_core.places import place_units as _scope_units
    from ocean_core.release import Release

    v1_rel = Release(v1_tables.parent)
    place_units: dict[str, list[int]] = {
        pid: list(_scope_units(v1_rel, pl)) for pid, pl in v1_rel.places.items()
    }
    print(
        f"[species] maps loaded in {time.time() - t0:.1f}s: "
        f"{len(unit_cells)} units, {len(place_units)} places, {len(site_total_cells)} sites",
        flush=True,
    )

    # 2. Stream speciesgrids parquet row groups and aggregate per unit_id and site_id
    catalog: dict[int, dict[str, Any]] = {}
    unit_species: dict[int, dict[int, list[Any]]] = defaultdict(dict)
    site_species: dict[str, dict[int, list[Any]]] = defaultdict(dict)
    unit_sampled: dict[int, set[int]] = defaultdict(set)
    site_sampled: dict[str, set[int]] = defaultdict(set)

    raw_rows = 0
    kept_rows = 0
    dropped_rows = 0

    for fp in files:
        pf = pq.ParquetFile(fp)
        avail = set(pf.schema_arrow.names)
        want = [
            c for c in (
                "species", "scientificName", "AphiaID", "aphia_id", "records",
                "min_year", "max_year", "kingdom", "marine", "phylum", "class",
                "order", "family", "vernacularName", "category", "geometry",
            )
            if c in avail
        ]
        for rg in range(pf.metadata.num_row_groups):
            tbl = pf.read_row_group(rg, columns=want)
            n = tbl.num_rows
            raw_rows += n

            col_sci = (tbl["species"] if "species" in avail else tbl["scientificName"]).to_pylist()
            col_aid = (tbl["AphiaID"] if "AphiaID" in avail else tbl["aphia_id"]).to_pylist()
            col_rec = tbl["records"].to_pylist() if "records" in avail else [1] * n
            col_fy = tbl["min_year"].to_pylist() if "min_year" in avail else [None] * n
            col_ly = tbl["max_year"].to_pylist() if "max_year" in avail else [None] * n
            col_k = tbl["kingdom"].to_pylist() if "kingdom" in avail else [None] * n
            col_m = tbl["marine"].to_pylist() if "marine" in avail else [None] * n
            col_ph = tbl["phylum"].to_pylist() if "phylum" in avail else [None] * n
            col_cl = tbl["class"].to_pylist() if "class" in avail else [None] * n
            col_or = tbl["order"].to_pylist() if "order" in avail else [None] * n
            col_fa = tbl["family"].to_pylist() if "family" in avail else [None] * n
            col_vn = tbl["vernacularName"].to_pylist() if "vernacularName" in avail else [None] * n
            col_rl = tbl["category"].to_pylist() if "category" in avail else [None] * n
            col_geom = tbl["geometry"].to_pylist()

            for i in range(n):
                k = col_k[i]
                if k and k.strip().lower() != "animalia":
                    dropped_rows += 1
                    continue
                if col_m[i] is False:
                    dropped_rows += 1
                    continue
                aid = col_aid[i]
                if aid is None or aid <= 0:
                    dropped_rows += 1
                    continue
                raw_sci = col_sci[i]
                if not raw_sci or " " not in raw_sci:
                    dropped_rows += 1
                    continue
                ck = _wkb_point_to_cell_key(col_geom[i])
                if ck is None:
                    dropped_rows += 1
                    continue
                uids = cell_to_units.get(ck)
                sids = cell_to_sites.get(ck)
                if not uids and not sids:
                    dropped_rows += 1
                    continue

                if aid not in catalog:
                    low_sci = raw_sci.lower()
                    if any(tok in low_sci for tok in UNCERTAIN_TOKENS):
                        dropped_rows += 1
                        continue
                    sci = clean_latin(raw_sci)
                    if " " not in sci:
                        dropped_rows += 1
                        continue
                    grp = classify_group(col_cl[i], col_or[i], col_ph[i])
                    meta = lookup_species_meta(sci, fallback_group=grp)
                    common = (col_vn[i] or "").strip() or meta.get("common_name")
                    if grp == "other" and meta.get("group") in GROUP_LABELS:
                        grp = meta["group"]
                    rl = redlist_category(aid, col_rl[i])
                    catalog[aid] = {
                        "aphia_id": int(aid),
                        "scientific_name": sci,
                        "common_name": common,
                        "group": grp,
                        "redlist_category": rl,
                        "class_name": (col_cl[i] or "").strip() or None,
                        "order_name": (col_or[i] or "").strip() or None,
                        "family_name": (col_fa[i] or "").strip() or None,
                        "photo_file": None,
                        "photo_author": None,
                        "photo_licence": None,
                    }

                rec = col_rec[i]
                rec_int = rec if (rec is not None and rec > 0) else 1
                fy = col_fy[i]
                if fy is not None and not (1700 <= fy <= 2100):
                    fy = None
                ly = col_ly[i]
                if ly is not None and not (1700 <= ly <= 2100):
                    ly = None

                kept_rows += 1
                if uids:
                    for uid in uids:
                        unit_sampled[uid].add(ck)
                        um = unit_species[uid]
                        agg = um.get(aid)
                        if agg is None:
                            um[aid] = [rec_int, fy, ly]
                        else:
                            agg[0] += rec_int
                            if fy is not None and (agg[1] is None or fy < agg[1]):
                                agg[1] = fy
                            if ly is not None and (agg[2] is None or ly > agg[2]):
                                agg[2] = ly
                if sids:
                    for sid in sids:
                        site_sampled[sid].add(ck)
                        sm = site_species[sid]
                        agg = sm.get(aid)
                        if agg is None:
                            sm[aid] = [rec_int, fy, ly]
                        else:
                            agg[0] += rec_int
                            if fy is not None and (agg[1] is None or fy < agg[1]):
                                agg[1] = fy
                            if ly is not None and (agg[2] is None or ly > agg[2]):
                                agg[2] = ly

            if (rg + 1) % 10 == 0 or rg + 1 == pf.metadata.num_row_groups:
                print(
                    f"[species] {fp.name} rg {rg + 1}/{pf.metadata.num_row_groups}: "
                    f"kept={kept_rows:,} catalog={len(catalog):,} ({time.time() - t0:.1f}s)",
                    flush=True,
                )

    # 3. Roll up unit_species into places + "world", and combine with site_species
    print(f"[species] rolling up places and writing tables...", flush=True)
    entity_species: dict[str, dict[int, list[Any]]] = {}
    entity_sampled_cells: dict[str, int] = {}
    entity_total_cells: dict[str, int] = {}

    def _merge_units(uids_list: Iterable[int]) -> tuple[dict[int, list[Any]], int, int]:
        merged: dict[int, list[Any]] = {}
        samp_union: set[int] = set()
        tot_union: set[int] = set()
        for uid in uids_list:
            samp_union.update(unit_sampled.get(uid, ()))
            tot_union.update(unit_cells.get(uid, ()))
            for aid, agg in unit_species.get(uid, {}).items():
                cur = merged.get(aid)
                if cur is None:
                    merged[aid] = [agg[0], agg[1], agg[2]]
                else:
                    cur[0] += agg[0]
                    if agg[1] is not None and (cur[1] is None or agg[1] < cur[1]):
                        cur[1] = agg[1]
                    if agg[2] is not None and (cur[2] is None or agg[2] > cur[2]):
                        cur[2] = agg[2]
        return merged, len(samp_union), len(tot_union)

    for pid, uids_list in place_units.items():
        sp_m, sc_n, tc_n = _merge_units(uids_list)
        entity_species[pid] = sp_m
        entity_sampled_cells[pid] = sc_n
        entity_total_cells[pid] = tc_n

    # Global "world" summary
    w_sp, w_sc, _ = _merge_units(unit_cells.keys())
    entity_species["world"] = w_sp
    entity_sampled_cells["world"] = w_sc
    entity_total_cells["world"] = len(all_sea_cells)

    # Important sites
    for sid, tc_n in site_total_cells.items():
        entity_species[sid] = site_species.get(sid, {})
        entity_sampled_cells[sid] = len(site_sampled.get(sid, ()))
        entity_total_cells[sid] = tc_n

    stats = _write_outputs(
        catalog,
        entity_species,
        entity_sampled_cells,
        entity_total_cells,
        v2_tables,
    )
    print(f"[species] wrote tables in {time.time() - t0:.1f}s: {stats}", flush=True)

    quality = {
        "kept": kept_rows,
        "dropped": dropped_rows,
        "species_catalog": stats["species_catalog"],
        "entities_summarised": stats["entities_summarised"],
        "entity_species_rows": stats["entity_species_rows"],
    }
    V.write_json(V.release_root() / "quality" / f"{DATASET_ID}.json", quality)
    return {
        "datasets": DATASETS,
        "meta": COMMON_META,
        "tables": {DATASET_ID: "tables/species_summaries.parquet"},
        "counts": {DATASET_ID: (raw_rows, kept_rows)},
        "quality": {DATASET_ID: quality},
        "source_counts": {"obis-speciesgrids": raw_rows},
    }
