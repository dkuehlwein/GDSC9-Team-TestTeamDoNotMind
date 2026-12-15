"""Ocean Health Index, global 2025 assessment -> `ohi` (country/territory context).

Input: resources/ocean-health-index/OHI_final_formatted_scores_2025-12-03.csv (scenario =
assessment year 2012-2025, goal, dimension, region_id, region_name, value 0-100) and
rgn_labels.csv. We keep dimension "score" only, per goal (the 0-100 goal score), for the
220 OHI regions (region 0 = global average is left out).
OHI regions are EEZs of countries and territories; region names -> ISO3 by name. Regions that
are part of a country (e.g. Macquarie Island, Azores, Hawaii) or uninhabited are kept with
their region id but no ISO3 (they would otherwise overwrite the country's own score).
"""
from __future__ import annotations

import pandas as pd

from pipeline.adapters import common as C
from pipeline.v2 import common as V
from pipeline.v2.adapters._tabular import metric, write_values

DATASET_ID = "ohi"
FILE = "OHI_final_formatted_scores_2025-12-03.csv"
GOALS = {
    "Index": ("Ocean Health Index score", "ecological_value"),
    "AO": ("Artisanal fishing opportunities", "use_pressure"),
    "FIS": ("Fisheries (wild-caught seafood)", "use_pressure"),
    "FP": ("Food provision", "use_pressure"),
    "MAR": ("Mariculture", "use_pressure"),
    "LE": ("Coastal livelihoods and economies", "use_pressure"),
    "LIV": ("Livelihoods", "use_pressure"),
    "TR": ("Tourism and recreation", "use_pressure"),
    "NP": ("Natural products", "use_pressure"),
    "BD": ("Biodiversity", "ecological_value"),
    "HAB": ("Habitats", "ecological_value"),
    "SPP": ("Species", "ecological_value"),
    "CS": ("Carbon storage", "ecological_value"),
    "CP": ("Coastal protection", "ecological_value"),
    "CW": ("Clean waters", "ecological_value"),
    "SP": ("Sense of place", "ecological_value"),
    "ICO": ("Iconic species", "ecological_value"),
    "LSP": ("Lasting special places", "ecological_value"),
}
METRICS = [metric(f"ohi.{g.lower()}", DATASET_ID, card, f"OHI: {label}", "score (0-100)", "higher_is_better",
                  "country", f"Ocean Health Index goal score '{label}' (0-100, 100 = goal fully met).")
           for g, (label, card) in GOALS.items()]
DATASETS = {
    DATASET_ID: {
        "title": "Ocean Health Index (global assessment 2025)",
        "description": "Scores from 0 to 100 for how well each country's ocean delivers benefits people want, per goal, 2012-2025. Includes artisanal fishing opportunities, food provision and coastal livelihoods.",
        "category": "context", "card": "use_pressure", "layers": [], "as_of": "2025",
        "caveats": ["ohi_region_match", "country_metric_high_seas", "v2_our_addition"],
    }
}
COMMON_META = {"source_id": "ohi", "source_url": "https://github.com/OHI-Science/ohi-global",
               "version": "global2025 (2025-12-03)", "release_date": "2025-12-03",
               "citation": V.LICENCES["ohi"]["attribution"]}

# ECO (Economies) is not in GOALS: the 2025 file has no ECO scores at all (only pressures and
# resilience), so it would be an empty metric; LE and LIV carry the livelihoods signal.

# Sub-national or uninhabited OHI regions: no ISO3 of their own (see docstring).
NO_ISO3 = {n: None for n in ("macquarie island", "azores", "madeira", "canary islands", "hawaii", "alaska",
                             "galapagos islands", "jan mayen", "andaman and nicobar", "prince edward islands",
                             "crozet islands", "kerguelen islands", "amsterdam island and saint paul island",
                             "ile europa", "glorioso islands", "juan de nova island", "bassas da india",
                             "tromelin island", "clipperton island", "wake island", "johnston atoll",
                             "howland island and baker island", "palmyra atoll", "jarvis island",
                             "northern saint martin", "oecussi ambeno", "easter island", "line islands kiribati",
                             "phoenix islands kiribati", "gilbert islands kiribati", "antarctica",
                             "global average")}
EXTRA_NAMES = {**NO_ISO3, "r union": "REU", "curacao": "CUW", "republique du congo": "COG",
               "democratic republic of the congo": "COD", "micronesia": "FSM", "east timor": "TLS",
               "northern mariana islands and guam": None, "puerto rico and virgin islands of the united states": None,
               "british indian ocean territory": "IOT", "bonaire": "BES", "saba": "BES", "sint eustatius": "BES"}


def read_raw(raw_root=None) -> pd.DataFrame:
    return pd.read_csv((raw_root or V.raw_dir()) / "ocean-health-index" / FILE)


def curate(raw: pd.DataFrame, q: C.Quality) -> pd.DataFrame:
    df = raw[(raw["dimension"] == "score") & (raw["region_id"] != 0)].copy()
    unknown_goal = sorted(set(df.goal) - set(GOALS))
    if unknown_goal:
        q.add("referential_consistency", "unknown_goal", "flagged", unknown_goal, DATASET_ID)
        df = df[df.goal.isin(GOALS)]
    names = df.drop_duplicates("region_id").set_index("region_id")["region_name"]
    iso = {rid: V.iso3_for_name(n, EXTRA_NAMES) for rid, n in names.items()}
    no_code = sorted(names[[rid for rid, c in iso.items() if c is None]].astype(str))
    q.add("referential_consistency", "region_without_own_iso3", "flagged", no_code, DATASET_ID,
          "kept by OHI region id only (part of a country, uninhabited or unmatched)")
    df["iso3"] = df["region_id"].map(iso)
    # Two OHI regions mapping to one ISO3 would mean we merged a territory into a country.
    clash = df.dropna(subset=["iso3"]).groupby("iso3")["region_id"].nunique()
    for code in clash[clash > 1].index:
        rids = sorted(df.loc[df.iso3 == code, "region_id"].unique())
        q.add("uniqueness", "several_regions_one_iso3", "flagged", [code], DATASET_ID,
              f"OHI regions {rids}; the first is used for the country")
        df = df[(df.iso3 != code) | (df.region_id == rids[0])]
    out = pd.DataFrame({
        "metric_id": "ohi." + df["goal"].str.lower(), "scope": "country",
        "key": df["iso3"].fillna("ohi-rgn-" + df["region_id"].astype(int).astype(str)),
        "name": df["region_name"], "year": df["scenario"].astype(int), "period": df["scenario"].astype(int).astype(str),
        "value": pd.to_numeric(df["value"], errors="coerce"),
        "note": "OHI region " + df["region_id"].astype(int).astype(str)})
    bad = out["value"].notna() & ~out["value"].between(0, 100)
    if bad.any():
        q.add("outliers", "score_out_of_range", "quarantined", out.loc[bad, "key"], DATASET_ID)
        out = out[~bad]
    q.note(DATASET_ID, f"{len(names)} regions, {sum(c is not None for c in iso.values())} with an ISO3")
    return out


def run(raw_root=None) -> dict:
    raw = read_raw(raw_root)
    q = C.Quality()
    df = curate(raw, q)
    table = write_values(DATASET_ID, df)
    qual = V.write_quality(DATASET_ID, q, len(raw), len(df), 0)
    return {"tables": {DATASET_ID: table}, "metrics": METRICS, "quality": {DATASET_ID: qual},
            "counts": {DATASET_ID: (len(raw), len(df))},
            "source_counts": {DATASET_ID: {"record_count": len(raw), "regions": int(raw["region_id"].nunique())}},
            "datasets": DATASETS, "meta": COMMON_META}
