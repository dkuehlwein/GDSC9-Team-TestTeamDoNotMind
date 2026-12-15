"""World Bank World Development Indicators, maritime economy subset -> `wdi` (country context).

Input: resources/world-bank-wdi-marine/wb_wdi_*.zip, one bulk CSV per indicator (World Bank
"API_<code>" layout: 4 header lines, one row per economy, one column per year).
Regional and income aggregates (codes that are not ISO 3166 alpha-3, e.g. AFE, WLD) are left
out and listed in the quality report. Values are kept per year as published.
"""
from __future__ import annotations

import zipfile

import pandas as pd

from pipeline.adapters import common as C
from pipeline.v2 import common as V
from pipeline.v2.adapters._tabular import metric, write_values

DATASET_ID = "wdi"
INDICATORS = {
    "NY.GDP.PCAP.CD": ("gdp_per_capita_usd", "GDP per capita", "current US$", "neutral", "governance",
                       "wb_wdi_gdp_per_capita_usd_NY.GDP.PCAP.CD.zip"),
    "ER.FSH.CAPT.MT": ("capture_fisheries_t", "Capture fisheries production", "metric tons", "neutral",
                       "use_pressure", "wb_wdi_capture_fisheries_mt_ER.FSH.CAPT.MT.zip"),
    "ER.FSH.AQUA.MT": ("aquaculture_t", "Aquaculture production", "metric tons", "neutral", "use_pressure",
                       "wb_wdi_aquaculture_production_mt_ER.FSH.AQUA.MT.zip"),
    "SP.POP.TOTL": ("population", "Population", "people", "neutral", "use_pressure",
                    "wb_wdi_population_total_SP.POP.TOTL.zip"),
    "ER.MRN.PTMR.ZS": ("mpa_pct_territorial_waters", "Marine protected areas (World Bank)",
                       "% of territorial waters", "neutral", "ecological_value",
                       "wb_wdi_marine_protected_areas_pct_ER.MRN.PTMR.ZS.zip"),
}
METRICS = [metric(f"wdi.{mid}", DATASET_ID, card, label, unit, d, "country",
                  f"{label} (World Bank WDI {code})." + (" An official reference figure, computed by the World Bank, "
                  "not our protected-area statistic." if code == "ER.MRN.PTMR.ZS" else ""))
           for code, (mid, label, unit, d, card, _) in INDICATORS.items()]
DATASETS = {
    DATASET_ID: {
        "title": "World Development Indicators: maritime economy (World Bank)",
        "description": "GDP per capita, population, capture fisheries and aquaculture production, and the World Bank's own marine protected area share, per country and year.",
        "category": "context", "card": "use_pressure", "layers": [], "as_of": "2025",
        "caveats": ["wdi_latest_year_varies", "country_metric_high_seas", "territory_inherits_sovereign",
                    "v2_our_addition"],
    }
}
COMMON_META = {"source_id": "wdi", "source_url": "https://data.worldbank.org",
               "version": "bulk download 2026-12-11", "release_date": "2026",
               "citation": V.LICENCES["wdi"]["attribution"]}


def read_raw(raw_root=None) -> pd.DataFrame:
    frames = []
    for code, (*_, fname) in INDICATORS.items():
        z = zipfile.ZipFile((raw_root or V.raw_dir()) / "world-bank-wdi-marine" / fname)
        name = next(n for n in z.namelist() if n.startswith("API_"))
        df = pd.read_csv(z.open(name), skiprows=4)
        frames.append(df.assign(indicator=code))
    return pd.concat(frames, ignore_index=True)


def curate(raw: pd.DataFrame, q: C.Quality) -> pd.DataFrame:
    years = [c for c in raw.columns if str(c).isdigit()]
    long = raw.melt(id_vars=["Country Name", "Country Code", "indicator"], value_vars=years, var_name="year",
                    value_name="value").dropna(subset=["value"])
    aggregates = sorted(set(long["Country Code"]) - C.ISO3_CODES)
    q.note(DATASET_ID, f"left out {len(aggregates)} regional/income aggregates and non-ISO codes: {', '.join(aggregates)}")
    long = long[long["Country Code"].isin(C.ISO3_CODES)]
    neg = long["value"] < 0
    if neg.any():
        q.add("outliers", "negative_value", "quarantined", long.loc[neg, "Country Code"], DATASET_ID)
        long = long[~neg]
    pct = (long.indicator == "ER.MRN.PTMR.ZS") & (long.value > 100)
    if pct.any():
        q.add("outliers", "percent_over_100", "quarantined", long.loc[pct, "Country Code"], DATASET_ID)
        long = long[~pct]
    return pd.DataFrame({
        "metric_id": "wdi." + long["indicator"].map(lambda c: INDICATORS[c][0]), "scope": "country",
        "key": long["Country Code"], "name": long["Country Name"], "year": long["year"].astype(int),
        "period": long["year"].astype(str), "value": long["value"].astype(float)})


def run(raw_root=None) -> dict:
    raw = read_raw(raw_root)
    q = C.Quality()
    df = curate(raw, q)
    table = write_values(DATASET_ID, df)
    qual = V.write_quality(DATASET_ID, q, len(raw), int(raw["Country Code"].isin(C.ISO3_CODES).sum()), 0)
    return {"tables": {DATASET_ID: table}, "metrics": METRICS, "quality": {DATASET_ID: qual},
            "counts": {DATASET_ID: (len(raw), int(raw["Country Code"].isin(C.ISO3_CODES).sum()))},
            "source_counts": {DATASET_ID: {"record_count": len(raw), "indicators": list(INDICATORS)}},
            "datasets": DATASETS, "meta": COMMON_META}
