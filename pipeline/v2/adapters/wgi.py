"""World Bank Worldwide Governance Indicators, 2026 release -> `wgi` (country context).

Input: resources/world-bank-wgi/wgidataset_with_sourcedata-2026.xlsx, sheets va pv ge rq rl cc
(one per dimension, 1996-2025, ~214 economies). We keep the estimate (approx. -2.5..+2.5) with
its standard error and 90% interval, never a single combined governance score.
Non-ISO economy codes (e.g. XKX Kosovo) are kept and flagged: they match no place.
"""
from __future__ import annotations

import pandas as pd

from pipeline.adapters import common as C
from pipeline.v2 import common as V
from pipeline.v2.adapters._tabular import metric, write_values

DATASET_ID = "wgi"
FILE = "wgidataset_with_sourcedata-2026.xlsx"
DIMENSIONS = {
    "rl": ("Rule of Law", "Confidence in and abiding by the rules of society: contract enforcement, property rights, the police and the courts."),
    "ge": ("Government Effectiveness", "Quality of public services and the civil service, and the credibility of the government's commitment to its policies."),
    "rq": ("Regulatory Quality", "Ability of the government to formulate and implement sound policies and regulations."),
    "cc": ("Control of Corruption", "Extent to which public power is exercised for private gain."),
    "pv": ("Political Stability and Absence of Violence/Terrorism", "Likelihood of political instability or politically motivated violence."),
    "va": ("Voice and Accountability", "Extent to which citizens can participate in selecting their government, and freedom of expression and association."),
}
COLS = {"Economy (code)": "key", "Economy (name)": "name", "Year": "year",
        "Governance estimate (approx. -2.5 to +2.5)": "value", "Standard error (estimate)": "se",
        "Lower threshold (90% conf. int. estimate)": "lower", "Upper threshold (90% conf. int. estimate)": "upper"}

METRICS = [metric(f"wgi.{d}", DATASET_ID, "governance", label, "estimate (about -2.5 to +2.5)",
                  "higher_is_better", "country", desc + " Estimate with standard error; overlapping 90% intervals mean "
                  "two countries are not reliably different.") for d, (label, desc) in DIMENSIONS.items()]
DATASETS = {
    DATASET_ID: {
        "title": "Worldwide Governance Indicators (World Bank, 2026)",
        "description": "Six dimensions of national governance, 1996-2025, each an estimate with a standard error. Shown as separate values, never combined.",
        "category": "context", "card": "governance", "layers": [], "as_of": "2025",
        "caveats": ["wgi_uncertainty", "country_metric_high_seas", "territory_inherits_sovereign", "v2_our_addition"],
    }
}
COMMON_META = {"source_id": "wgi", "source_url": "https://www.worldbank.org/en/publication/worldwide-governance-indicators",
               "version": "2026 release (1996-2025)", "release_date": "2026",
               "citation": V.LICENCES["wgi"]["attribution"]}


def read_raw(raw_root=None) -> pd.DataFrame:
    path = (raw_root or V.raw_dir()) / "world-bank-wgi" / FILE
    frames = []
    for dim in DIMENSIONS:
        df = pd.read_excel(path, sheet_name=dim, usecols=list(COLS), na_values=[".."])
        frames.append(df.rename(columns=COLS).assign(dimension=dim))
    return pd.concat(frames, ignore_index=True)


def curate(raw: pd.DataFrame, q: C.Quality) -> pd.DataFrame:
    df = raw.copy()
    df["key"] = df["key"].astype(str).str.strip().str.upper()
    non_iso = sorted(set(df.key) - C.ISO3_CODES)
    if non_iso:
        q.add("referential_consistency", "non_iso3_economy_code", "flagged", non_iso, DATASET_ID,
              "kept; matches no place")
    for c in ("value", "se", "lower", "upper"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    missing = df["value"].isna()
    q.note(DATASET_ID, f"{int(missing.sum())} economy-years without an estimate (no source data) left out")
    df = df[~missing]
    bad = (df.value.abs() > 5) | (df.se < 0)
    if bad.any():
        q.add("outliers", "estimate_out_of_range", "quarantined",
              (df.loc[bad, "key"] + ":" + df.loc[bad, "dimension"] + ":" + df.loc[bad, "year"].astype(str)), DATASET_ID)
        df = df[~bad]
    dup = df.duplicated(["key", "dimension", "year"], keep="first")
    if dup.any():
        q.add("uniqueness", "duplicate_row", "quarantined", df.loc[dup, "key"], DATASET_ID)
        df = df[~dup]
    df["metric_id"] = "wgi." + df["dimension"]
    df["scope"] = "country"
    df["period"] = df["year"].astype(int).astype(str)
    return df


def run(raw_root=None) -> dict:
    raw = read_raw(raw_root)
    q = C.Quality()
    df = curate(raw, q)
    table = write_values(DATASET_ID, df)
    qual = V.write_quality(DATASET_ID, q, len(raw), len(df), len(raw) - len(df) - int(raw["value"].isna().sum()))
    return {"tables": {DATASET_ID: table}, "metrics": METRICS, "quality": {DATASET_ID: qual},
            "counts": {DATASET_ID: (len(raw), len(df))},
            "source_counts": {DATASET_ID: {"record_count": len(raw), "economies": int(raw["key"].nunique())}},
            "datasets": DATASETS, "meta": COMMON_META}
