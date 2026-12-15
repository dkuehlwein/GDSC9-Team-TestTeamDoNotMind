"""CLI for the v2 datasets:
  python -m pipeline.v2 download {all|tiles|<name> ...} [--verify] [--list] [--no-shipping]
  python -m pipeline.v2 adapters {all|<name> ...}
  python -m pipeline.v2 species-redlist   refresh pipeline/data/species_redlist.csv from S3
  python -m pipeline.v2 species-rescore   apply it to the built species tables (no full re-run)

Writes (release/v2/, never the v1 files):
  datasets.json        one row per v2 dataset: counts, quality, licence + 5 permissions, card,
                       as-of date, caveats; "v2_addition": true
  caveats.json         caveat texts
  metrics.json         context metric definitions (card, unit, direction, scope)
  source_counts.json   raw record counts per source
  quality/<id>.json    quality reports
  tables/features_<id>.parquet, tables/context_<id>.parquet
and $GDSC_BUILD_DIR/v2/curated/<id>.parquet for the spatial datasets (input of
pipeline.v2.build.*). Rows of datasets not run this time are kept from the existing files.
`all` runs every adapter except `shipping` (a 9.8 GB raster: run it on its own).
"""
from __future__ import annotations

import argparse
import sys
import time

from pipeline.adapters import common as C
from pipeline.v2 import common as V
from pipeline.v2.adapters import coral, darksar, isa, iuu, meow, ohi, ports, seamounts, shipping, species, vents, wdi, wgi

ADAPTERS = {"isa": isa, "seamounts": seamounts, "vents": vents, "meow": meow, "coral": coral,
            "wgi": wgi, "iuu": iuu, "darksar": darksar, "ohi": ohi, "wdi": wdi, "ports": ports,
            "shipping": shipping, "species": species}
HEAVY = {"shipping", "species"}
ORDER = ["isa-nodules", "isa-sulfides", "isa-crusts", "isa-apei", "seamounts", "vents", "meow-ppow",
         "coral-reefs", "species", "shipping", "ports", "wgi", "iuu-index", "dark-sar", "ohi", "wdi"]

CAVEATS = {
    "v2_our_addition": "Added by our team for v2; not one of the official challenge datasets.",
    "isa_as_of_dates": "Each ISA layer has its own date: nodules February 2022, sulphides and crusts July 2024, "
                       "APEIs May 2022. Later contracts and relinquishments are missing.",
    "isa_reserved_areas_missing": "ISA reserved areas are not in the source and are not shown.",
    "isa_exploration_not_mining": "These are exploration contracts; no commercial deep-sea mining has been licensed.",
    "isa_apei_not_mpa": "APEIs are areas the ISA keeps free of mining contracts. They are not marine protected "
                        "areas and are left out of % protected unless you choose to include them.",
    "seamounts_modelled": "Seamounts are mapped from global bathymetry; small or uncharted seamounts are missing "
                          "and outlines are approximate.",
    "seamounts_min_height": "Only features at least 1,000 m high count as seamounts in this map.",
    "vents_inactive_incomplete": "The source is meant to be complete for active vent fields only; inactive fields "
                                 "are partly listed.",
    "vents_inferred": "About half of the active vent fields are inferred (e.g. from water-column plumes), not seen.",
    "licence_nc_sa": "Licensed CC BY-NC-SA 4.0: non-commercial use, and statistics we derive are shared alike.",
    "licence_unep_wcmc_nc": "UNEP-WCMC non-commercial licence: no raw downloads; maps are generalised.",
    "meow_ppow_overlap_rule": "MEOW covers coasts and shelves to 200 m depth, PPOW the open ocean; each sea area "
                              "belongs to one of them.",
    "coral_points_no_area": "Reefs known only as points have no area: they are counted, not measured.",
    "coral_mapping_varies": "Reef mapping detail and age vary by region; absence of a reef on the map does not "
                            "mean there is none.",
    "ports_commercial_only": "Ports of the World Port Index are commercial ports, not coastguard or patrol bases.",
    "shipping_window": "Commercial shipping covers January 2015 to February 2021, a different window from fishing "
                       "(2020-2024).",
    "shipping_ais_only": "Shipping density counts AIS positions; ships without AIS are missing.",
    "shipping_no_fishing": "Commercial ships only: fishing vessels are left out (fishing comes from Global Fishing "
                           "Watch), so nothing is counted twice.",
    "wgi_uncertainty": "WGI values are estimates with a standard error; small differences between countries are "
                       "often not meaningful.",
    "iuu_derived_means": "Scores are our means of the published indicator scores (1 best, 5 worst) and can differ "
                         "from the index's headline scores.",
    "iuu_raw_not_redistributed": "The index's indicator rows are not redistributed; see iuufishingindex.net.",
    "dark_sar_regime_break": "Radar coverage changed when Sentinel-1B failed in December 2021: compare years "
                             "within 2017-2021 or within 2022-2025, never across.",
    "dark_sar_not_illegal": "Fishing not matched to AIS is not proof of illegal fishing: small vessels need no "
                            "AIS, some report by VMS, and reception fails.",
    "dark_sar_peer_review": "A recent data deposit (2026); its peer-review status is still to be confirmed.",
    "licence_nc_upstream": "Built on Global Fishing Watch radar data (CC BY-NC 4.0): non-commercial use only.",
    "ohi_region_match": "OHI regions are matched to countries and territories by name; regions that are part of a "
                        "country (e.g. Azores, Hawaii) have no country value of their own.",
    "wdi_latest_year_varies": "The latest year with data differs by country and indicator; each value shows its year.",
    "country_metric_high_seas": "A country value does not apply to the high seas: shown as 'not applicable', never 0.",
    "territory_inherits_sovereign": "Where a territory has no value of its own, its sovereign country's value is "
                                    "shown and marked as inherited.",
    "species_survey_bias": "Observation records are biased towards coasts and well-funded regions; a short species list "
                           "usually means little sampling, not an empty ocean.",
    "species_redlist_snapshot": "Red List categories are global assessments from the IUCN Red List 2023-1 snapshot; "
                                "some individual species assessments are older.",
}


def _order(r: dict) -> tuple:
    k = r["dataset_id"]
    return (ORDER.index(k) if k in ORDER else 99, k)


def _row(dataset_id: str, out: dict, counts: tuple[int, int], quality: dict, extra: dict) -> dict:
    meta = out["datasets"][dataset_id]
    return {
        "dataset_id": dataset_id, "title": meta["title"], "description": meta["description"],
        "category": meta["category"], "card": meta["card"], "v2_addition": True,
        **{k: out["meta"][k] for k in ("source_id", "source_url", "version", "release_date", "citation")},
        "as_of": meta["as_of"], **V.licence(dataset_id), "status": "available",
        "raw_count": counts[0], "kept_count": counts[1], "quarantined_count": extra.get("quarantined_count", 0),
        "quality": quality, "layers": meta["layers"], "caveats": meta["caveats"],
        "quality_report": f"quality/{dataset_id}.json", **{k: v for k, v in extra.items() if k != "quarantined_count"},
    }


def main(argv=None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    if args_list and args_list[0] == "download":
        from pipeline.v2 import download
        return download.main(args_list[1:])
    if args_list and args_list[0] == "species-redlist":
        print(f"[species] Red List table refreshed: {species.refresh_redlist()}", flush=True)
        return 0
    if args_list and args_list[0] == "species-rescore":
        print(f"[species] rescored: {species.rescore_tables(V.release_root() / 'tables')}", flush=True)
        return 0

    ap = argparse.ArgumentParser(prog="python -m pipeline.v2")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a_ad = sub.add_parser("adapters", help="run v2 source adapters")
    a_ad.add_argument("targets", nargs="+", choices=["all", *ADAPTERS])
    sub.add_parser("download", help="download raw v2 datasets (run with --help for options)")
    a = ap.parse_args(args_list)

    targets = [t for t in ADAPTERS if t not in HEAVY] if "all" in a.targets else a.targets
    print(f"raw={V.raw_dir()}\nbuild={V.build_root()}\nrelease={V.release_root()}", flush=True)
    rows, metrics, source_counts, timings = [], [], {}, {}
    for name in targets:
        t0 = time.time()
        out = ADAPTERS[name].run()
        timings[name] = round(time.time() - t0, 1)
        source_counts.update(out["source_counts"])
        for res in out.get("results", []):
            rows.append(_row(res.dataset_id, out, (res.raw_count, res.kept_count), res.quality, {
                "quarantined_count": res.quarantined_count, "geometry_kinds": res.geometry_kinds,
                "layer_counts": res.layer_counts, "features_table": f"tables/features_{res.dataset_id}.parquet"}))
            print(f"[{name}] {res.dataset_id}: raw={res.raw_count} kept={res.kept_count} "
                  f"quarantined={res.quarantined_count} kinds={res.geometry_kinds}", flush=True)
        for dataset_id, table in out.get("tables", {}).items():
            rows.append(_row(dataset_id, out, out["counts"][dataset_id], out["quality"][dataset_id],
                             {"context_table": table}))
            print(f"[{name}] {dataset_id}: {out['counts'][dataset_id]} -> {table}", flush=True)
        if name == "shipping":
            rows.append(_row("shipping", out, out["counts"]["shipping"], out["quality"]["shipping"],
                             {"cells": "build-cache v2/shipping/shipping_cells.parquet"}))
        metrics.extend(out.get("metrics", []))
        print(f"[{name}] {timings[name]}s", flush=True)

    root = V.release_root()
    old = V.read_json(root / "datasets.json", [])
    new_ids = {r["dataset_id"] for r in rows}
    V.write_json(root / "datasets.json", sorted([r for r in old if r["dataset_id"] not in new_ids] + rows, key=_order))
    old_m = V.read_json(root / "metrics.json", {"metrics": []})["metrics"]
    new_m = {m["metric_id"] for m in metrics}
    V.write_json(root / "metrics.json", {"cards": list(V.CARDS), "composite_score": None,
                                         "metrics": [m for m in old_m if m["metric_id"] not in new_m] + metrics})
    V.write_json(root / "caveats.json", {**V.read_json(root / "caveats.json", {}), **CAVEATS})
    sc = V.read_json(root / "source_counts.json", {"sources": {}})
    sc["sources"] = {**sc.get("sources", {}), **source_counts}
    sc["generated_at"] = C.now_iso()
    V.write_json(root / "source_counts.json", sc)
    print(f"timings: {timings}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
