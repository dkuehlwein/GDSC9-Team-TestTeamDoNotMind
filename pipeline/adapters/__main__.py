"""CLI: `python -m pipeline.adapters {all|eez|wdpa|mpatlas|ebsa|imma|kba|gfw} [...]`.

Writes per dataset:
  $GDSC_BUILD_DIR/curated/<dataset_id>.parquet      curated GeoParquet (EPSG:4326)
  $GDSC_BUILD_DIR/quarantine/<dataset_id>.parquet   quarantined rows + reason
  release/quality/<dataset_id>.json                 quality report
  release/tables/features_<dataset_id>.parquet      features without geometry
and once: release/tables/source_counts.json, release/datasets.json, release/caveats.json
(rows of datasets not run this time are kept from the existing files).
gfw is gridded, not features: it writes $GDSC_BUILD_DIR/gfw/cells_monthly.parquet and its
quality report only (pipeline.build.pressure turns it into release tables). `all` skips it,
with a note, when the GFW zips are not on this machine.
$GDSC_BUILD_DIR defaults to solution/.build-cache/gdsc-build (persistent, gitignored).
"""
from __future__ import annotations

import argparse
import json
import sys
import time


from . import common as C
from . import ebsa, eez, gfw, imma, isra, kba, mpatlas, wdpa

# eez runs first: kba and isra clip to the sea with the curated units.
ADAPTERS = {"eez": eez, "wdpa": wdpa, "mpatlas": mpatlas, "ebsa": ebsa, "imma": imma, "kba": kba,
            "isra": isra, "gfw": gfw}

# ISRA was announced for 2026-11-28; the organizers moved it to 2026-12-05 (wiki requirements.md).
ISRA_RELEASE_DATE = "2026-12-05"

UPCOMING = [
    # Only while the GFW zips have not been built (pipeline.adapters gfw).
    {"dataset_id": "gfw", "title": "Global Fishing Watch fishing effort (pressure)",
     "description": "Fishing effort estimated by Global Fishing Watch from vessel tracking (AIS): the pressure layer. Only part of the world's fishing vessels carry AIS.",
     "category": "pressure",
     "source_id": "gfw", "source_url": "https://globalfishingwatch.org/",
     "release_date": "2026-11-29", "layers": [], "caveats": ["not_available_yet", "pressure_not_available_yet"]},
]

CAVEATS = {
    "not_available_yet": "This dataset has not been released to the challenge yet; values that depend on it are "
                         "reported as not available yet, never as 0.",
    "pressure_not_available_yet": "Pressure indicators need the Global Fishing Watch data, which this release does "
                                  "not include yet.",
    "gfw_ais_coverage": "Fishing effort comes from AIS vessel tracking. Most small vessels carry no AIS and coverage "
                        "varies by region, so a low value can mean untracked fishing, not no fishing.",
    "gfw_apparent_fishing": "Global Fishing Watch estimates 'apparent' fishing from vessel movements with a model; "
                            "it includes searching and gear handling and has false positives.",
    "gfw_provisional_year": "The source marks its latest year (2024) as provisional.",
    "gfw_cell_resolution": "Fishing hours come on a 0.1 degree grid (about 11 km) and are spread evenly over the sea "
                           "part of each cell, so values for small areas are approximate.",
    "gfw_flag_unreliable": "Vessel flags in the source come from radio identifiers and are often wrong, so we do "
                           "not report fishing by flag state.",
    "licence_restricted_raw": "The source licence restricts redistribution of raw features; we publish maps and "
                              "derived statistics, not raw downloads.",
    "wdpa_points_buffered": "WDPA sites reported only as points are drawn as circles of their reported area "
                            "(Protected Planet method); points without a reported area are shown but left out of "
                            "area statistics.",
    "wdpa_proposed_excluded_by_default": "Proposed sites (and the one site with status Not Reported) are a separate "
                                         "layer and are left out of protected-area statistics by default.",
    "wdpa_unesco_mab": "UNESCO-MAB biosphere reserves are marked; Protected Planet leaves them out of coverage "
                       "statistics.",
    "wdpa_land_parts": "Coastal WDPA sites include land; coverage statistics only count the parts at sea (inside the "
                       "EEZ x IHO pieces).",
    "wdpa_no_take_unreported": "WDPA NO_TAKE is 'Not Reported' for most sites, so highly/fully protected figures use "
                               "MPAtlas instead.",
    "mpatlas_partial_coverage": "MPAtlas has rated the level of only part of the recorded protection (records in about "
                                "78 countries and some high-seas MPAs); where protection has no rated level, the "
                                "strict share counts it as not confirmed (see data_coverage), not as zero protection.",
    "mpatlas_unknown_level": "Zones that are designated but not yet implemented have level of protection 'unknown' "
                             "in MPAtlas.",
    "mpatlas_shared_zone_geometry": "Some MPAtlas zones are drawn with the boundary of their whole site, so several "
                                    "zones share one shape; areas must be dissolved, not summed per zone.",
    "mpatlas_unresolved_shared_geometry": "A few MPAtlas zones share one identical shape with zones of a different "
                                          "level (e.g. a no-take zone drawn with the boundary of its whole park). Where "
                                          "the source cannot say which part is fully or highly protected, the area is "
                                          "'unresolved': counted neither as strict nor as less protected, and reported "
                                          "apart (share_unresolved, unresolved_records).",
    "no_protection_recorded": "No protected area is recorded in WDPA or MPAtlas in this scope. That is the absence of a "
                              "record, not proof that no protection exists.",
    "mpatlas_proposed_excluded": "MPAtlas proposed zones are not included: their boundaries are estimates and not "
                                 "to be shared as official.",
    "ebsa_no_iso3": "EBSAs carry no country codes; countries come from overlaying the EEZ pieces.",
    "ebsa_high_seas": "Many EBSAs lie partly or wholly on the high seas.",
    "important_areas_partial": "Important areas are EBSAs, IMMAs, KBAs and ISRAs.",
    "imma_high_seas": "Some IMMAs extend into areas beyond national jurisdiction (ABNJ).",
    "imma_not_protected_status": "An IMMA is an expert-identified important area, not a protected area or a management designation.",
    "eez_no_legal_value": "Marine Regions boundaries have no legal value and are not meant for legal or "
                          "navigational use.",
    "eez_overlapping_claims": "Overlapping claims are separate pieces listing every claimant as a sovereign.",
    "eez_joint_regimes": "Joint regimes are separate pieces listing every party as a sovereign.",
    "high_seas_units": "The high seas are the 26 pieces without an EEZ, one per IHO sea.",
    "kba_land_clip": "KBAs cover land, freshwater and sea. Only the part of each site at sea is used, and only "
                     "sites with at least 1 km2 and 5% of their area at sea count as marine KBAs. The 5 KBAs known only "
                     "as points without an area are shown but left out of area statistics and gap status.",
    "kba_not_protected_status": "A KBA is a site identified as important for biodiversity, not a protected area "
                                "or a management designation.",
    "kba_legacy_class": "About a quarter of marine KBAs are legacy sites ('Global/Regional TBD') not yet reassessed under "
                        "the 2016 KBA Standard; they are included, with their class shown.",
    "isra_buffers_excluded": "Each ISRA comes with a recommended buffer around it. Buffers are not ISRAs and are "
                             "left out of maps and statistics.",
    "isra_inland_clip": "Some ISRAs lie in rivers and lakes (South American Inland Waters). Only the part of each "
                        "ISRA at sea is used, and only ISRAs with at least 0.01 km2 (1 ha) and 5% of their area at "
                        "sea count.",
    "isra_not_protected_status": "An ISRA is an expert-identified important area for sharks and rays, not a "
                                 "protected area or a management designation.",
    # 2026-12-06: the organizers told us to add ISRA as a map layer (wiki isra.md#licence).
    "isra_no_public_map": "ISRA shapes are shown here with the challenge organizers' permission; the ISRA "
                          "licence does not allow reusing or republishing them. The official map is the ISRA "
                          "e-atlas at sharkrayareas.org.",
    "status_missing_not_unimportant": "A site with no status or classification is not assumed unimportant.",
    "indicative_only": "Figures are indicative and computed with our published method; they can differ from "
                       "official national statistics.",
}


def _merge_rows(path, rows: list[dict], key: str) -> list[dict]:
    old = json.loads(path.read_text()) if path.exists() else []
    new_ids = {r[key] for r in rows}
    merged = [r for r in old if r.get(key) not in new_ids] + rows
    order = ["eez", "wdpa-mpa", "wdpa-oecm", "mpatlas", "ebsa", "imma", "kba", "isra", "gfw"]
    return sorted(merged, key=lambda r: (order.index(r[key]) if r[key] in order else 99, r[key]))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m pipeline.adapters")
    ap.add_argument("targets", nargs="+", choices=["all", *ADAPTERS])
    a = ap.parse_args(argv)
    targets = list(ADAPTERS) if "all" in a.targets else a.targets
    print(f"raw={C.raw_dir()}\nbuild={C.build_dir()}\nrelease={C.release_dir()}", flush=True)

    rows, source_counts, timings = [], {}, {}
    for name in targets:
        t0 = time.time()
        mod = ADAPTERS[name]
        if name == "gfw" and "all" in a.targets and gfw.find_dir() is None:
            print("[gfw] zips not found, skipped (pressure stays 'not available yet')", flush=True)
            continue
        if name == "mpatlas":
            out = mod.run(wdpa_pids=wdpa.read_site_pids())
        else:
            out = mod.run()
        timings[name] = round(time.time() - t0, 1)
        source_counts.update(out["source_counts"])
        for res in out["results"]:
            meta = out["datasets"][res.dataset_id]
            rows.append({
                "dataset_id": res.dataset_id, "title": meta["title"], "description": meta.get("description"),
                "category": meta["category"],
                **{k: out["meta"][k] for k in ("source_id", "source_url", "licence", "version",
                                               "release_date", "citation")},
                "status": "available", "raw_count": res.raw_count, "kept_count": res.kept_count,
                "quarantined_count": res.quarantined_count, "geometry_kinds": res.geometry_kinds,
                "layer_counts": res.layer_counts, "caveats": meta["caveats"], "quality": res.quality,
                "layers": meta["layers"], "adapter_version": C.ADAPTER_VERSION,
                "quality_report": f"quality/{res.dataset_id}.json",
                "features_table": f"tables/features_{res.dataset_id}.parquet",
            })
            print(f"[{name}] {res.dataset_id}: raw={res.raw_count} kept={res.kept_count} "
                  f"quarantined={res.quarantined_count} kinds={res.geometry_kinds} layers={res.layer_counts}",
                  flush=True)
        print(f"[{name}] {timings[name]}s", flush=True)

    rdir = C.release_dir()
    (rdir / "tables").mkdir(parents=True, exist_ok=True)
    old_rows = {r.get("dataset_id"): r for r in (json.loads((rdir / "datasets.json").read_text())
                                                if (rdir / "datasets.json").exists() else [])}
    done = {r["dataset_id"] for r in rows} | {k for k, r in old_rows.items() if r.get("status") == "available"}
    for u in UPCOMING:
        if u["dataset_id"] in done:
            continue
        rows.append({**u, "licence": None, "version": None, "citation": None, "status": "upcoming",
                     "raw_count": None, "kept_count": None, "quarantined_count": None, "quality": None})

    # {"generated_at", "sources": {name: raw record count}} as the backend's /stats/summary
    # expects; upcoming datasets count 0 and are listed in "upcoming". Per-source detail
    # (missing fields, duplicates, layer counts) goes in "details".
    sc_path = rdir / "tables" / "source_counts.json"
    old = json.loads(sc_path.read_text()) if sc_path.exists() else {}
    details = {**old.get("details", {}), **source_counts}
    sources = {k: int(v["record_count"]) for k, v in details.items()}
    upcoming = {}
    for u in UPCOMING:
        if u["dataset_id"] not in details:
            sources[u["dataset_id"]] = 0
            upcoming[u["dataset_id"]] = u["release_date"]
    total = sum(v for k, v in sources.items() if k != "eez_units")
    sc_path.write_text(json.dumps({"generated_at": C.now_iso(), "sources": sources,
                                   "total_record_count": total, "upcoming": upcoming,
                                   "details": details}, indent=2) + "\n")

    ds_path = rdir / "datasets.json"
    ds_path.write_text(json.dumps(_merge_rows(ds_path, rows, "dataset_id"), indent=2, ensure_ascii=False) + "\n")
    cv_path = rdir / "caveats.json"
    old_cv = json.loads(cv_path.read_text()) if cv_path.exists() else {}
    cv_path.write_text(json.dumps({**old_cv, **CAVEATS}, indent=2, ensure_ascii=False) + "\n")
    print(f"timings: {timings}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
