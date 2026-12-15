"""Shared shape of the v2 country/EEZ context tables.

Every tabular adapter writes release/v2/tables/context_<dataset_id>.parquet in long form:

  dataset_id  str
  metric_id   str     "<dataset prefix>.<name>", defined in the adapter's METRICS
  scope       str     "country" (key = ISO3) | "eez" (key = Marine Regions EEZ MRGID)
  key         str
  name        str     the source's own name for the country/EEZ (traceability)
  year        Int64   null for multi-year summaries (see period)
  period      str     "2025", or "2017-2025" for a summary over years
  value       float64 the source's native value (no rescaling, no composite)
  se          float64 standard error if the source gives one (WGI), else null
  lower       float64 lower bound of the source's confidence interval, else null
  upper       float64
  note        str     e.g. the SAR coverage regime; null otherwise

and one entry per metric in release/v2/metrics.json (written by pipeline.v2 adapters).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from pipeline.v2 import common as V

VALUE_COLUMNS = ["dataset_id", "metric_id", "scope", "key", "name", "year", "period", "value", "se", "lower",
                 "upper", "note"]
METRIC_FIELDS = ("metric_id", "dataset_id", "card", "label", "unit", "direction", "scope", "description")
DIRECTIONS = ("higher_is_better", "higher_is_worse", "neutral")


def values_frame(df: pd.DataFrame, dataset_id: str) -> pd.DataFrame:
    df = df.copy()
    df["dataset_id"] = dataset_id
    for c in VALUE_COLUMNS:
        if c not in df.columns:
            df[c] = None
    out = df[VALUE_COLUMNS]
    out = out.astype({"dataset_id": "string", "metric_id": "string", "scope": "string", "key": "string",
                      "name": "string", "period": "string", "note": "string"})
    out["year"] = pd.array(out["year"], dtype="Int64")
    for c in ("value", "se", "lower", "upper"):
        out[c] = pd.to_numeric(out[c], errors="coerce").astype("float64")
    out = out[np.isfinite(out["value"].to_numpy(dtype="float64", na_value=np.nan))]
    return out.sort_values(["metric_id", "scope", "key", "year"], na_position="last").reset_index(drop=True)


def write_values(dataset_id: str, df: pd.DataFrame) -> str:
    out = values_frame(df, dataset_id)
    path = V.tables_dir() / f"context_{dataset_id}.parquet"
    out.to_parquet(path, index=False, compression="zstd")
    return f"tables/context_{dataset_id}.parquet"


def metric(metric_id: str, dataset_id: str, card: str, label: str, unit: str, direction: str, scope: str,
           description: str) -> dict:
    assert card in V.CARDS and direction in DIRECTIONS and scope in ("country", "eez"), metric_id
    return dict(zip(METRIC_FIELDS, (metric_id, dataset_id, card, label, unit, direction, scope, description)))
