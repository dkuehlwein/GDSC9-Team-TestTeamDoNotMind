"""AIS-unmatched ("dark") fishing per EEZ from Sentinel-1 SAR (Zenodo 23488899) -> `dark-sar`.

Input: resources/dark-fishing-sar-eez/eez_year_panel_2017_2025.csv (285 EEZs x 2017-2025,
eez_id = Marine Regions MRGID) and country_longrun_analysis_dataset.csv (202 countries).
Rules from SOURCE.md and the review:
- SAR and seafood-dependence columns only. The panel's WGI and WDI copies
  (rule_of_law, ..., gdp_per_capita_current_usd, population) are dropped: those come from
  the `wgi` and `wdi` datasets, never twice.
- 2017-2021 and 2022-2025 are two coverage regimes (Sentinel-1B failed Dec 2021): every
  row carries its regime in `note`; never draw a trend across them.
- Not evidence of illegal fishing (vessels below AIS thresholds, VMS, reception gaps).
- The source is CC BY 4.0 but built on GFW SAR (CC BY-NC 4.0): non-commercial.
"""
from __future__ import annotations

import pandas as pd

from pipeline.adapters import common as C
from pipeline.v2 import common as V
from pipeline.v2.adapters._tabular import metric, write_values

DATASET_ID = "dark-sar"
PANEL = "eez_year_panel_2017_2025.csv"
LONGRUN = "country_longrun_analysis_dataset.csv"
DROPPED = ("rule_of_law", "government_effectiveness", "regulatory_quality", "control_of_corruption",
           "governance_mean", "governance_n_dimensions", "gdp_per_capita_current_usd", "log_gdp_per_capita",
           "population", "log_population")
REGIME = {"reference_2017_2021": "SAR coverage regime 2017-2021 (Sentinel-1A+B reference)",
          "reconstructed_2022_2025": "SAR coverage regime 2022-2025 (reconstructed after Sentinel-1B failure)",
          # Zenodo 23488899 as downloaded on 2026-12-12 labels the same regime this way.
          "validated_stac_2022_2025": "SAR coverage regime 2022-2025 (reconstructed after Sentinel-1B failure)"}

EEZ_METRICS = {
    "dark_fleet_share": ("Share of SAR-detected likely fishing vessels not matched to AIS", "share (0-1)", "higher_is_worse"),
    "likely_fishing_sar": ("Likely fishing vessel detections (SAR)", "detections per year", "neutral"),
    "unmatched_likely_fishing": ("Likely fishing detections not matched to AIS", "detections per year", "higher_is_worse"),
    "dark_per_1000km2_eez": ("AIS-unmatched likely fishing detections per 1,000 km2 of EEZ", "detections per 1,000 km2 per year", "higher_is_worse"),
    "norm_unmatched_likely_fishing_share": ("Coverage-normalised AIS-unmatched share", "share (0-1)", "higher_is_worse"),
}
COUNTRY_METRICS = {
    "unmatched_likely_fishing_share_2017_2025": ("dark_fleet_share_2017_2025", "Share of likely fishing not matched to AIS, 2017-2025 (all EEZs of the country)", "share (0-1)", "higher_is_worse", "use_pressure"),
    "normalized_unmatched_likely_fishing_share_2017_2025": ("norm_unmatched_share_2017_2025", "Coverage-normalised AIS-unmatched share, 2017-2025", "share (0-1)", "higher_is_worse", "use_pressure"),
    "mean_fish_supply_kg_capita_year": ("fish_supply_kg_capita", "Fish and seafood supply per person (FAO, mean 2017-2025)", "kg per person per year", "neutral", "use_pressure"),
    "mean_fish_share_animal_protein_pct": ("fish_share_animal_protein", "Fish share of animal protein supply (FAO, mean 2017-2025)", "%", "neutral", "use_pressure"),
    "un_sids": ("un_sids", "Small Island Developing State (UN list)", "1 = yes, 0 = no", "neutral", "governance"),
}
METRICS = (
    [metric(f"dark.{c}", DATASET_ID, "governance", label, unit, d, "eez",
            label + ". From Sentinel-1 radar detections; AIS-unmatched is not proof of illegal fishing.")
     for c, (label, unit, d) in EEZ_METRICS.items()]
    + [metric(f"dark.{mid}", DATASET_ID, card, label, unit, d, "country", label + ".")
       for _, (mid, label, unit, d, card) in COUNTRY_METRICS.items()]
)
DATASETS = {
    DATASET_ID: {
        "title": "Dark fishing exposure per EEZ (Sentinel-1 SAR, 2017-2025)",
        "description": "How much of the fishing seen by satellite radar in each EEZ is missing from public AIS vessel tracking: a surveillance blind spot, not proof of illegal fishing.",
        "category": "context", "card": "governance", "layers": [], "as_of": "2025",
        "caveats": ["dark_sar_regime_break", "dark_sar_not_illegal", "dark_sar_peer_review", "licence_nc_upstream",
                    "country_metric_high_seas", "v2_our_addition"],
    }
}
COMMON_META = {"source_id": "zenodo-23488899", "source_url": "https://doi.org/10.5281/zenodo.23488899",
               "version": "Zenodo 23488899 (2026)", "release_date": "2026",
               "citation": V.LICENCES["dark-sar"]["attribution"]}


def read_raw(raw_root=None) -> tuple[pd.DataFrame, pd.DataFrame]:
    base = (raw_root or V.raw_dir()) / "dark-fishing-sar-eez"
    return pd.read_csv(base / PANEL), pd.read_csv(base / LONGRUN)


def curate(panel: pd.DataFrame, longrun: pd.DataFrame, q: C.Quality) -> pd.DataFrame:
    panel = panel.drop(columns=[c for c in DROPPED if c in panel.columns])
    longrun = longrun.drop(columns=[c for c in longrun.columns if c.startswith("mean_") and
                                    any(d in c for d in DROPPED)])
    q.note(DATASET_ID, f"dropped WGI/WDI copies: {', '.join(DROPPED)} (from the wgi and wdi datasets instead)")
    missing_id = panel["eez_id"].isna()
    if missing_id.any():
        q.add("completeness", "missing_eez_id", "quarantined", panel.index[missing_id].astype(str), DATASET_ID)
        panel = panel[~missing_id]
    dup = panel.duplicated(["eez_id", "year"], keep="first")
    if dup.any():
        q.add("uniqueness", "duplicate_eez_year", "quarantined", panel.loc[dup, "eez_id"].astype(str), DATASET_ID)
        panel = panel[~dup]
    rows = []
    for col in EEZ_METRICS:
        sub = panel[["eez_id", "eez_name", "year", "coverage_method", col]].dropna(subset=[col])
        bad = sub[col] < 0
        if col.endswith("share"):
            bad |= sub[col] > 1
        if bad.any():
            q.add("outliers", f"{col}_out_of_range", "quarantined", sub.loc[bad, "eez_id"].astype(str), DATASET_ID)
            sub = sub[~bad]
        rows.append(pd.DataFrame({
            "metric_id": f"dark.{col}", "scope": "eez", "key": sub["eez_id"].astype(int).astype(str),
            "name": sub["eez_name"], "year": sub["year"].astype(int), "period": sub["year"].astype(int).astype(str),
            "value": sub[col], "note": sub["coverage_method"].map(lambda m: REGIME.get(m, m))}))
    lr = longrun.dropna(subset=["iso3"])
    for col, (mid, *_rest) in COUNTRY_METRICS.items():
        if col not in lr.columns:
            q.note(DATASET_ID, f"column {col} missing in {LONGRUN}")
            continue
        sub = lr[["iso3", "country_name", col]].dropna(subset=[col])
        rows.append(pd.DataFrame({"metric_id": f"dark.{mid}", "scope": "country", "key": sub["iso3"].astype(str),
                                  "name": sub["country_name"], "year": None, "period": "2017-2025",
                                  "value": sub[col].astype(float),
                                  "note": "summary over both SAR coverage regimes" if "share" in col else None}))
    special = panel.get("special_or_unassigned_eez")
    if special is not None and (special == 1).any():
        q.note(DATASET_ID, f"{panel.loc[special == 1, 'eez_id'].nunique()} joint/disputed EEZs kept per EEZ only")
    return pd.concat(rows, ignore_index=True)


def run(raw_root=None) -> dict:
    panel, longrun = read_raw(raw_root)
    q = C.Quality()
    df = curate(panel, longrun, q)
    table = write_values(DATASET_ID, df)
    raw_n = len(panel) + len(longrun)
    qual = V.write_quality(DATASET_ID, q, raw_n, raw_n, 0)
    return {"tables": {DATASET_ID: table}, "metrics": METRICS, "quality": {DATASET_ID: qual},
            "counts": {DATASET_ID: (raw_n, raw_n)},
            "source_counts": {DATASET_ID: {"record_count": raw_n, "eez_years": len(panel), "countries": len(longrun)}},
            "datasets": DATASETS, "meta": COMMON_META}
