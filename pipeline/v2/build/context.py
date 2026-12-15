"""Context-tab values per place (v2.2): one row per (place, metric), no composite score.

Input : release/v2/tables/context_<dataset_id>.parquet + release/v2/metrics.json
        (python -m pipeline.v2 adapters wgi iuu darksar ohi wdi), release/tables/places.parquet
        and units.parquet (v1).
Output: release/v2/tables/context_places.parquet
  place_id, metric_id, dataset_id, card, status (available | not_applicable | not_assessed),
  value, year, period, se, lower, upper, note, source_key (the ISO3 or MRGID the value is for),
  inherited_from_sovereign (bool), percentile (0-100 among the source's countries/EEZs for the
  same metric, latest value each; null when not available), n_ranked.

Rules (V2_ADDITIONAL_DATASETS.md):
- Only place kinds country, territory, eez and highseas get rows; regions and seas mix
  countries, and a mix would need a composite we do not make.
- High seas: status not_applicable for every country/EEZ metric (never 0, never not_assessed).
- A territory without its own value takes its sovereign's, with inherited_from_sovereign.
- An EEZ place takes country metrics from its ISO3 (joint regimes without one: not_assessed),
  EEZ metrics (dark SAR) from its MRGID.
- The value is the latest year the source has for that country; `year` says which.
"""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

from pipeline.adapters import common as C
from pipeline.v2 import common as V

KINDS = ("country", "territory", "eez", "highseas")
OUT_COLUMNS = ["place_id", "metric_id", "dataset_id", "card", "status", "value", "year", "period", "se", "lower",
               "upper", "note", "source_key", "inherited_from_sovereign", "percentile", "n_ranked"]


def latest(values: pd.DataFrame) -> pd.DataFrame:
    """Latest row per (metric_id, scope, key): highest year, multi-year summaries last resort."""
    v = values.assign(_y=values["year"].astype("Float64").fillna(-1))
    v = v.sort_values(["metric_id", "scope", "key", "_y"]).drop_duplicates(["metric_id", "scope", "key"], keep="last")
    v = v.drop(columns="_y").reset_index(drop=True)
    # Percentile among the source's own countries/EEZs (not among our places, so territories
    # that inherit a value do not count twice).
    v["percentile"] = v.groupby(["metric_id", "scope"])["value"].transform(V.percentile_rank)
    v["n_ranked"] = v.groupby(["metric_id", "scope"])["value"].transform("count").astype("int32")
    return v


def sovereign_of(units: pd.DataFrame) -> dict[str, str]:
    """Territory ISO3 -> its (most common) sovereign ISO3, from the EEZ x IHO units."""
    votes: dict[str, Counter] = {}
    for ter, sov in zip(units["territories"], units["sovereigns"]):
        ter, sov = list(ter if ter is not None else []), list(sov if sov is not None else [])
        if len(ter) == 1 and len(sov) == 1 and ter[0] != sov[0]:
            votes.setdefault(ter[0], Counter())[sov[0]] += 1
    return {t: c.most_common(1)[0][0] for t, c in votes.items()}


def build(release: Path) -> pd.DataFrame:
    v2 = release / "v2"
    metrics = V.read_json(v2 / "metrics.json", {"metrics": []})["metrics"]
    if not metrics:
        raise SystemExit("no release/v2/metrics.json: run python -m pipeline.v2 adapters first")
    frames = [pd.read_parquet(p) for p in sorted((v2 / "tables").glob("context_*.parquet"))
              if p.stem != "context_places"]
    values = latest(pd.concat(frames, ignore_index=True))
    # A yes/no flag (e.g. small island state) has no meaningful rank.
    flags = {m["metric_id"] for m in metrics if m["unit"].startswith("1 = yes")}
    values.loc[values.metric_id.isin(flags), "percentile"] = np.nan
    lookup = {(r.metric_id, r.scope, r.key): r for r in values.itertuples(index=False)}
    places = pd.read_parquet(release / "tables" / "places.parquet")
    places = places[places.kind.isin(KINDS)]
    units = pd.read_parquet(release / "tables" / "units.parquet")
    sov = sovereign_of(units)

    rows = []
    for p in places.itertuples(index=False):
        iso3 = None if C.is_blank(p.iso3) else str(p.iso3)
        mrgid = p.place_id.split(":", 1)[1] if p.kind == "eez" else None
        for m in metrics:
            base = {"place_id": p.place_id, "metric_id": m["metric_id"], "dataset_id": m["dataset_id"],
                    "card": m["card"], "inherited_from_sovereign": False, "source_key": None}
            if p.kind == "highseas":
                rows.append({**base, "status": V.STATUS_NOT_APPLICABLE,
                             "note": "a country/EEZ value does not apply to the high seas"})
                continue
            if m["scope"] == "eez":
                if p.kind != "eez":
                    continue  # country-level dark SAR summaries are separate metrics
                r = lookup.get((m["metric_id"], "eez", mrgid))
                rows.append({**base, **_value(r)} if r is not None else {**base, "status": V.STATUS_NOT_ASSESSED})
                continue
            if iso3 is None:
                rows.append({**base, "status": V.STATUS_NOT_ASSESSED,
                             "note": "joint regime or shared area without one country"})
                continue
            r = lookup.get((m["metric_id"], "country", iso3))
            if r is not None:
                rows.append({**base, **_value(r)})
                continue
            parent = sov.get(iso3)
            r = lookup.get((m["metric_id"], "country", parent)) if parent else None
            if r is not None:
                rows.append({**base, **_value(r), "inherited_from_sovereign": True,
                             "note": f"value of the sovereign country {parent}"})
            else:
                rows.append({**base, "status": V.STATUS_NOT_ASSESSED})
    out = pd.DataFrame(rows)
    for c in OUT_COLUMNS:
        if c not in out.columns:
            out[c] = None
    out = out[OUT_COLUMNS]
    out["year"] = pd.array(out["year"], dtype="Int64")
    out["n_ranked"] = pd.array(out["n_ranked"], dtype="Int32")
    for c in ("value", "se", "lower", "upper", "percentile"):
        out[c] = pd.to_numeric(out[c], errors="coerce").astype("float64")
    out["inherited_from_sovereign"] = out["inherited_from_sovereign"].astype(bool)
    out.to_parquet(v2 / "tables" / "context_places.parquet", index=False, compression="zstd")
    st = out.status.value_counts().to_dict()
    print(f"{len(out)} place x metric rows for {out.place_id.nunique()} places, {len(metrics)} metrics: {st}; "
          f"{int(out.inherited_from_sovereign.sum())} inherited from the sovereign")
    return out


def _value(r) -> dict:
    return {"status": V.STATUS_AVAILABLE, "value": r.value, "year": r.year, "period": r.period, "se": r.se,
            "lower": r.lower, "upper": r.upper, "note": r.note, "source_key": r.key,
            "percentile": r.percentile, "n_ranked": r.n_ranked}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--release", type=Path, default=C.release_dir())
    a = ap.parse_args()
    build(a.release)


if __name__ == "__main__":
    main()
