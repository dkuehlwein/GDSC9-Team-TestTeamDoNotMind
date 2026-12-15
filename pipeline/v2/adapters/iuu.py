"""IUU Fishing Risk Index, 2025 update (GI-TOC & Poseidon) -> `iuu-index` (country context).

Input: resources/iuu-fishing-index/iuu_fishing_index_2025-data_and_disclaimer.zip, the flat CSV
(40 indicators x 152 coastal states x editions 2019/2021/2023/2025; columns Indicator ID,
Indicator name, Country, Region, Ocean, Resp, Type, Year, Score; 1 = best, 5 = worst).
The source has country names only: ISO3 via pipeline.v2.common.iso3_for_name; unmatched
names are quarantined (listed in the quality report).
Raw indicator rows may not be redistributed (no open licence): we publish only our derived
means per country and edition: overall, per responsibility (coastal, flag, port, general)
and per type (vulnerability, prevalence, response). These are our computation (mean of the
indicator scores in the group) and can differ from the index's published headline scores.
"""
from __future__ import annotations

import io
import zipfile

import pandas as pd

from pipeline.adapters import common as C
from pipeline.v2 import common as V
from pipeline.v2.adapters._tabular import metric, write_values

DATASET_ID = "iuu-index"
ZIP = "iuu_fishing_index_2025-data_and_disclaimer.zip"
GROUPS = {
    "overall": ("All indicators", None, None),
    "coastal": ("Coastal state responsibility", "resp", "Coastal"),
    "flag": ("Flag state responsibility", "resp", "Flag"),
    "port": ("Port state responsibility", "resp", "Port"),
    "general": ("General (all states)", "resp", "General"),
    "vulnerability": ("Vulnerability", "type", "Vulnerability"),
    "prevalence": ("Prevalence of IUU fishing", "type", "Prevalence"),
    "response": ("Response (compliance and enforcement)", "type", "Response"),
}
METRICS = [metric(f"iuu.{g}", DATASET_ID, "governance", f"IUU fishing risk: {label}", "mean score (1 best - 5 worst)",
                  "higher_is_worse", "country",
                  f"Mean of the IUU Fishing Risk Index indicator scores ({label.lower()}), our computation from the "
                  "published indicator scores.") for g, (label, _, _) in GROUPS.items()]
DATASETS = {
    DATASET_ID: {
        "title": "IUU Fishing Risk Index (2025 update)",
        "description": "Risk of illegal, unreported and unregulated fishing for 152 coastal states, from 40 indicators (1 = best, 5 = worst). We show the mean scores for coastal-state duties and for response (compliance and enforcement), each on its own.",
        "category": "context", "card": "governance", "layers": [], "as_of": "2025",
        "caveats": ["iuu_derived_means", "iuu_raw_not_redistributed", "country_metric_high_seas",
                    "territory_inherits_sovereign", "v2_our_addition"],
    }
}
COMMON_META = {"source_id": "iuu-index", "source_url": "https://www.iuufishingindex.net/",
               "version": "2025 update (2019, 2021, 2023, 2025)", "release_date": "2025",
               "citation": V.LICENCES["iuu-index"]["attribution"]}

# Index spellings the generic matcher does not know.
EXTRA_NAMES = {"china": "CHN", "cabo verde": "CPV", "guinea bissau": "GNB", "korea south": "KOR",
               "korea north": "PRK", "micronesia federated states of": "FSM", "st kitts nevis": "KNA",
               "trinidad tobago": "TTO", "antigua barbuda": "ATG", "sao tome principe": "STP",
               "bosnia herzegovina": "BIH", "brunei darussalam": "BRN", "cote divoire": "CIV",
               "timor leste": "TLS", "u s a": "USA", "u k": "GBR"}


def read_raw(raw_root=None) -> pd.DataFrame:
    z = zipfile.ZipFile((raw_root or V.raw_dir()) / "iuu-fishing-index" / ZIP)
    name = next(n for n in z.namelist() if n.endswith(".csv") and not n.startswith("__MACOSX"))
    data = z.read(name)
    for enc in ("utf-8", "cp1252"):
        try:
            return pd.read_csv(io.BytesIO(data), encoding=enc)
        except UnicodeDecodeError:
            continue
    raise SystemExit(f"cannot decode {name}")


def curate(raw: pd.DataFrame, q: C.Quality) -> pd.DataFrame:
    df = raw.rename(columns={"Indicator ID": "indicator", "Country": "name", "Resp": "resp", "Type": "type",
                             "Year": "year", "Score": "score"}).copy()
    df["score"] = pd.to_numeric(df["score"], errors="coerce")
    df["key"] = [V.iso3_for_name(n, EXTRA_NAMES) for n in df["name"]]
    unmatched = sorted(df.loc[df.key.isna(), "name"].dropna().unique())
    if unmatched:
        q.add("referential_consistency", "unmatched_country_name", "quarantined", unmatched, DATASET_ID,
              "no ISO3 for this name")
    bad = df["score"].notna() & ~df["score"].between(1, 5)
    if bad.any():
        q.add("outliers", "score_out_of_range", "quarantined", df.loc[bad, "name"].astype(str), DATASET_ID)
    df = df[df.key.notna() & ~bad & df.score.notna()]
    dup = df.duplicated(["key", "indicator", "year"], keep="first")
    if dup.any():
        q.add("uniqueness", "duplicate_indicator_row", "quarantined", df.loc[dup, "key"], DATASET_ID)
        df = df[~dup]
    rows = []
    for g, (_, col, val) in GROUPS.items():
        sub = df if col is None else df[df[col] == val]
        agg = sub.groupby(["key", "year"], as_index=False).agg(value=("score", "mean"), n=("score", "size"),
                                                              name=("name", "first"))
        agg["metric_id"] = f"iuu.{g}"
        agg["note"] = agg["n"].map(lambda n: f"mean of {n} indicator scores")
        rows.append(agg)
    out = pd.concat(rows, ignore_index=True)
    out["scope"] = "country"
    out["period"] = out["year"].astype(int).astype(str)
    q.note(DATASET_ID, f"{df.key.nunique()} countries matched, {len(unmatched)} names unmatched")
    return out


def run(raw_root=None) -> dict:
    raw = read_raw(raw_root)
    q = C.Quality()
    df = curate(raw, q)
    table = write_values(DATASET_ID, df)
    n_unmatched = int(raw["Country"].map(lambda n: V.iso3_for_name(n, EXTRA_NAMES) is None).sum())
    qual = V.write_quality(DATASET_ID, q, len(raw), len(raw) - n_unmatched, n_unmatched)
    return {"tables": {DATASET_ID: table}, "metrics": METRICS, "quality": {DATASET_ID: qual},
            "counts": {DATASET_ID: (len(raw), len(raw) - n_unmatched)},
            "source_counts": {DATASET_ID: {"record_count": len(raw), "countries": int(raw["Country"].nunique())}},
            "datasets": DATASETS, "meta": COMMON_META}
