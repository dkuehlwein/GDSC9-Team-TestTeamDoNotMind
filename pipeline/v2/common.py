"""Shared pieces of the v2 pipeline: paths, the licence matrix, country-name matching.

Paths (all overridable by the same env variables as v1):
  raw       $GDSC_V2_RAW_DIR, default <repo>/resources (one folder per dataset, SOURCE.md)
  build     $GDSC_BUILD_DIR/v2   curated/, quarantine/, grid/ (gitignored cache)
  release   $GDSC_RELEASE_DIR/v2 datasets.json, caveats.json, metrics.json, layers.json,
                                 quality/<dataset_id>.json, tables/*.parquet
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd

from pipeline.adapters import common as C

REPO_ROOT = C.REPO_ROOT  # solution/

# Context-tab cards (V2_ADDITIONAL_DATASETS.md "v2 Architecture & Framing"). No composite.
CARDS = ("ecological_value", "use_pressure", "governance")

# Status of a metric value for a place. A missing value is null with one of these, never 0.
STATUS_AVAILABLE = "available"
STATUS_NOT_APPLICABLE = "not_applicable"  # high seas for a country metric
STATUS_NOT_ASSESSED = "not_assessed"      # the source has no value for this country/year
STATUSES = (STATUS_AVAILABLE, STATUS_NOT_APPLICABLE, STATUS_NOT_ASSESSED)


def raw_dir() -> Path:
    return Path(os.environ.get("GDSC_V2_RAW_DIR", REPO_ROOT.parent / "resources"))


def build_root() -> Path:
    return C.build_dir() / "v2"


def release_root() -> Path:
    return C.release_dir() / "v2"


def curated_dir() -> Path:
    return build_root() / "curated"


def tables_dir() -> Path:
    d = release_root() / "tables"
    d.mkdir(parents=True, exist_ok=True)
    return d


# --------------------------------------------------------------------------------------
# Licence matrix (V2_ADDITIONAL_DATASETS.md "5-Field Licence Matrix"), one row per dataset.
# raw_download: allowed | blocked          (serve source features/rows as downloads)
# tiles:        allowed | capped | check | n/a   (capped = generalised, max zoom TILE_CAP_ZOOM)
# derived:      allowed | allowed_nc | share_alike   (statistics we compute)
# commercial:   yes | no | unknown
# "check" means: do not publish until the open licence question is answered (open-questions.md).
# --------------------------------------------------------------------------------------
TILE_CAP_ZOOM = 6

_ISA_ATTR = ("International Seabed Authority (ISA) exploration areas and CCZ APEIs, compiled by GEOMAR "
             "Helmholtz Centre for Ocean Research Kiel from public ISA Council decisions. "
             "https://www.isa.org.jm/exploration-contracts/")
_UNEP_NC = "UNEP-WCMC General Data License (non-commercial; full text to verify)"

LICENCES: dict[str, dict] = {
    "isa-nodules": {"licence": "CC BY 4.0", "raw_download": "allowed", "tiles": "allowed",
                    "derived": "allowed", "commercial": "yes", "attribution": _ISA_ATTR},
    "isa-sulfides": {"licence": "Not stated on the 2024 item page (2023 edition: CC BY 4.0)",
                     "raw_download": "blocked", "tiles": "check", "derived": "allowed",
                     "commercial": "unknown", "attribution": _ISA_ATTR},
    "isa-crusts": {"licence": "Not stated on the 2024 item page (2023 edition: CC BY 4.0)",
                   "raw_download": "blocked", "tiles": "check", "derived": "allowed",
                   "commercial": "unknown", "attribution": _ISA_ATTR},
    "isa-apei": {"licence": "ISA website terms and conditions of use", "raw_download": "blocked",
                 "tiles": "check", "derived": "allowed", "commercial": "unknown", "attribution": _ISA_ATTR},
    "seamounts": {"licence": "CC BY 4.0", "raw_download": "allowed", "tiles": "allowed", "derived": "allowed",
                  "commercial": "yes",
                  "attribution": "Harris, P.T. et al. (2014) Geomorphology of the oceans. Marine Geology 352: 4-24 "
                                 "(Blue Habitats / GRID-Arendal / Geoscience Australia)."},
    "vents": {"licence": "CC BY-NC-SA 4.0", "raw_download": "blocked", "tiles": "check",
              "derived": "share_alike", "commercial": "no",
              "attribution": "Beaulieu, S.E. & Szafranski, K.M. (2020) InterRidge Global Database of Active "
                             "Submarine Hydrothermal Vent Fields v3.4. PANGAEA, doi:10.1594/PANGAEA.917894."},
    "meow-ppow": {"licence": _UNEP_NC, "raw_download": "blocked", "tiles": "capped", "derived": "allowed_nc",
                  "commercial": "no",
                  "attribution": "The Nature Conservancy (2012) Marine Ecoregions and Pelagic Provinces of the "
                                 "World, from Spalding et al. 2007 and 2012, via UNEP-WCMC."},
    "coral-reefs": {"licence": _UNEP_NC, "raw_download": "blocked", "tiles": "capped", "derived": "allowed_nc",
                    "commercial": "no",
                    "attribution": "UNEP-WCMC, WorldFish Centre, WRI, TNC (2021) Global distribution of warm-water "
                                   "coral reefs v4.1. doi:10.34892/t2wk-5t34."},
    "wgi": {"licence": "CC BY 4.0", "raw_download": "allowed", "tiles": "n/a", "derived": "allowed",
            "commercial": "yes",
            "attribution": "Kaufmann, D. & Kraay, A. (2026) Worldwide Governance Indicators, 2026 update. "
                           "World Bank, www.govindicators.org."},
    "iuu-index": {"licence": "Public information service, 'as is', citation required", "raw_download": "blocked",
                  "tiles": "n/a", "derived": "allowed", "commercial": "unknown",
                  "attribution": "Kellen, V., Macfadyen, G. and Hosch, G. 2023. The IUU Fishing Risk Index: 2025 "
                                 "Update. Poseidon Aquatic Resource Management Limited and the Global Initiative "
                                 "Against Transnational Organized Crime (www.iuufishingindex.net)."},
    "dark-sar": {"licence": "CC BY 4.0 (Zenodo), upstream GFW SAR CC BY-NC 4.0: treated as non-commercial",
                 "raw_download": "blocked", "tiles": "n/a", "derived": "allowed_nc", "commercial": "no",
                 "attribution": "ul Abidin, R.Z. et al. (2026) AIS-unmatched fishing exposure across national "
                                "EEZs (2017-2025). Zenodo, doi:10.5281/zenodo.23488899. Derived from Global "
                                "Fishing Watch Sentinel-1 SAR detections (Paolo et al. 2024)."},
    "ohi": {"licence": "CC BY 4.0", "raw_download": "allowed", "tiles": "n/a", "derived": "allowed",
            "commercial": "yes",
            "attribution": "Ocean Health Index (2025) Global assessment scores 2012-2025. NCEAS / OHI-Science."},
    "wdi": {"licence": "CC BY 4.0", "raw_download": "allowed", "tiles": "n/a", "derived": "allowed",
            "commercial": "yes", "attribution": "World Bank (2026) World Development Indicators."},
    "shipping": {"licence": "CC BY 4.0", "raw_download": "allowed", "tiles": "allowed", "derived": "allowed",
                 "commercial": "yes",
                 "attribution": "World Bank & IMF (2021) Global Shipping Traffic Density, commercial ships "
                                "(dataset 0037580), from IMF World Seaborne Trade Monitoring System AIS data."},
    "ports": {"licence": "Public domain (US Government work)", "raw_download": "allowed", "tiles": "allowed",
              "derived": "allowed", "commercial": "yes",
              "attribution": "National Geospatial-Intelligence Agency (NGA), World Port Index (Pub. 150)."},
    "species": {"licence": "CC BY-NC 4.0 (OBIS & GBIF speciesgrids; WoRMS CC BY 4.0; IUCN Red List 2023-1)",
                "raw_download": "blocked", "tiles": "n/a", "derived": "allowed_nc", "commercial": "no",
                "attribution": "OBIS & GBIF speciesgrids (20261014 snapshot); WoRMS Editorial Board (CC BY 4.0); "
                               "IUCN Red List 2023-1."},
}
LICENCE_FIELDS = ("raw_download", "tiles", "derived", "commercial", "attribution")


def licence(dataset_id: str) -> dict:
    lic = LICENCES[dataset_id]
    return {"licence": lic["licence"], "permissions": {k: lic[k] for k in LICENCE_FIELDS}}


# --------------------------------------------------------------------------------------
# Country names -> ISO3 (sources without codes: IUU index, OHI regions, vent jurisdictions)
# --------------------------------------------------------------------------------------
# Names the UN M49 table spells differently. Keys are norm_country() forms.
NAME_OVERRIDES = {
    "bahamas": "BHS", "the bahamas": "BHS", "bolivia": "BOL", "brunei": "BRN", "cape verde": "CPV",
    "congo": "COG", "republic of the congo": "COG", "congo rep": "COG", "dr congo": "COD",
    "democratic republic of the congo": "COD", "congo dem rep": "COD", "cote d ivoire": "CIV",
    "ivory coast": "CIV", "curacao": "CUW", "east timor": "TLS", "timor leste": "TLS",
    "federated states of micronesia": "FSM", "micronesia": "FSM", "micronesia fed sts": "FSM",
    "gambia": "GMB", "the gambia": "GMB", "iran": "IRN", "north korea": "PRK", "korea dpr": "PRK",
    "democratic people s republic of korea": "PRK", "south korea": "KOR", "korea": "KOR",
    "republic of korea": "KOR", "korea rep": "KOR", "laos": "LAO", "macedonia": "MKD", "moldova": "MDA",
    "palestine": "PSE", "russia": "RUS", "russian federation": "RUS", "saint kitts and nevis": "KNA",
    "st kitts and nevis": "KNA", "saint lucia": "LCA", "st lucia": "LCA",
    "saint vincent and the grenadines": "VCT", "st vincent and the grenadines": "VCT", "syria": "SYR",
    "taiwan": "TWN", "tanzania": "TZA", "turkey": "TUR", "turkiye": "TUR", "united kingdom": "GBR", "uk": "GBR",
    "united states": "USA", "usa": "USA", "united states of america": "USA", "venezuela": "VEN",
    "vietnam": "VNM", "viet nam": "VNM", "sao tome and principe": "STP", "netherlands": "NLD",
    "the netherlands": "NLD", "bosnia and herzegovina": "BIH", "falkland islands": "FLK",
    "falkland islands malvinas": "FLK", "reunion": "REU", "british virgin islands": "VGB",
    "us virgin islands": "VIR", "united states virgin islands": "VIR", "pitcairn": "PCN",
    "pitcairn islands": "PCN", "saint helena": "SHN", "st helena": "SHN",
    "saint pierre and miquelon": "SPM", "wallis and futuna": "WLF", "northern mariana islands": "MNP",
    "cocos islands": "CCK", "cocos keeling islands": "CCK",
    "christmas island": "CXR", "norfolk island": "NFK", "heard and mcdonald islands": "HMD",
    "south georgia and the south sandwich islands": "SGS", "jan mayen": "SJM", "svalbard": "SJM",
    "bouvet island": "BVT", "french guiana": "GUF", "macquarie island": "AUS", "azores": "PRT",
    "madeira": "PRT", "canary islands": "ESP", "galapagos islands": "ECU", "hawaii": "USA",
    "alaska": "USA", "puerto rico and virgin islands of the united states": "PRI",
    "sint maarten": "SXM", "saint martin": "MAF", "saint barthelemy": "BLM", "bonaire": "BES",
    "eswatini": "SWZ", "swaziland": "SWZ", "czech republic": "CZE", "hong kong": "HKG", "macao": "MAC",
    "macau": "MAC", "guinea bissau": "GNB", "trinidad and tobago": "TTO", "antigua and barbuda": "ATG",
    "united arab emirates": "ARE", "solomon islands": "SLB", "marshall islands": "MHL",
    "cook islands": "COK", "niue": "NIU", "tokelau": "TKL", "american samoa": "ASM",
    "french polynesia": "PYF", "new caledonia": "NCL", "western sahara": "ESH",
    "korea north": "PRK", "korea rep south": "KOR", "congo drc": "COD", "congo r of": "COG",
    "comoros isl": "COM", "comoro islands": "COM", "marshall isl": "MHL", "solomon isl": "SLB",
    "faeroe islands": "FRO", "faroe islands": "FRO",
}


def norm_country(s, drop_brackets: bool = False) -> str:
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ")
    if drop_brackets:
        s = re.sub(r"\(.*?\)", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


_M49: dict[str, str] | None = None


def m49_names() -> dict[str, str]:
    global _M49
    if _M49 is None:
        m = pd.read_csv(REPO_ROOT / "pipeline" / "data" / "m49.csv", keep_default_na=False)
        _M49 = {}
        for n, a in zip(m["name"], m["alpha-3"]):
            if a:  # "Bolivia (Plurinational State of)": both the full and the short form
                _M49.setdefault(norm_country(n), str(a))
                _M49.setdefault(norm_country(n, drop_brackets=True), str(a))
    return _M49


def iso3_for_name(name, extra: dict[str, str] | None = None) -> str | None:
    """ISO3 for a country or territory name, or None. `extra` overrides per source."""
    if C.is_blank(name):
        return None
    # The full name first, so "Korea (North)" is not read as "Korea".
    for n in dict.fromkeys((norm_country(name), norm_country(name, drop_brackets=True))):
        if extra and n in extra:
            return extra[n]
        if n in NAME_OVERRIDES:
            return NAME_OVERRIDES[n]
        if n in m49_names():
            return m49_names()[n]
    return None


# --------------------------------------------------------------------------------------
# Writing helpers
# --------------------------------------------------------------------------------------
def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def read_json(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def write_quality(dataset_id: str, q: C.Quality, raw_count: int, kept_count: int, quarantined: int) -> dict:
    """Quality report for a tabular (non-spatial) dataset, same shape as the v1 reports."""
    report = q.report(dataset_id, checked=raw_count)
    report.update(raw_count=int(raw_count), kept_count=int(kept_count), quarantined_count=int(quarantined),
                  quarantine_file=None)
    write_json(release_root() / "quality" / f"{dataset_id}.json", report)
    return {c: {k: report["categories"][c][k] for k in ("count", "fixed", "flagged", "quarantined")}
            for c in C.QUALITY_CATEGORIES}


def percentile_rank(values: pd.Series) -> pd.Series:
    """Share of the other non-null values that are lower (ties count half), 0..100."""
    v = values.astype("float64")
    ok = v.notna()
    out = pd.Series(np.nan, index=v.index)
    n = int(ok.sum())
    if n <= 1:
        out[ok] = 50.0 if n == 1 else np.nan
        return out
    r = v[ok].rank(method="average")
    out[ok] = (r - 1) / (n - 1) * 100
    return out
