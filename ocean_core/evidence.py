"""Deterministic number checks for the shared evidence record (docs/wiki/evidence-record.md).

An agent states figures ("France's waters are 28.5% designated") as structured claims. We
recompute each one from the loaded release with the same functions the API uses and say
whether the stated number matches. No model, no network, no tolerance knob an agent can
turn up: a figure matches when it equals our value at the precision the agent wrote it.

Figure kinds:
- `indicator`: a v1 indicator (`ocean_core.indicators.INDICATORS`) for one place, e.g.
  `{"kind": "indicator", "place_id": "country:FRA", "indicator": "pct_protected",
    "value": 28.5, "unit": "percent", "include_territories": false}`.
  `field` picks another number of the result: `value` (default) or, for `pressure_level`,
  `fishing_hours_per_year`, `share_in_protected`, `share_in_highly_protected`.
- `metric`: a v2 place-context metric (`GET /api/v2/context`), e.g.
  `{"kind": "metric", "place_id": "eez:8325", "metric_id": "wgi.rl", "value": -0.12}`.

Units: `fraction` (default, as the API returns shares) or `percent` (value / 100).
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

from .errors import OceanError
from .indicators import INDICATORS, compute_indicators
from .release import Release

FIGURE_KINDS = ("indicator", "metric")
UNITS = ("fraction", "percent")
INDICATOR_FIELDS = {"value", "fishing_hours_per_year", "share_in_protected", "share_in_highly_protected"}
MAX_FIGURES = 8
MAX_DECIMALS = 8

# Per-figure outcome.
MATCH, MISMATCH, NOT_CHECKABLE, INVALID = "match", "mismatch", "not_checkable", "invalid"
# Overall outcome.
PASSED, PARTIAL, FAILED, NO_FIGURES = "passed", "partial", "failed", "no_figures"


def _decimals(raw) -> tuple[float, int]:
    """(value, digits after the decimal point as written). Strings keep trailing zeros: "28.50" -> 2."""
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        raise ValueError("value must be a number")
    try:
        d = Decimal(str(raw).strip())
    except InvalidOperation:
        raise ValueError(f"value {raw!r} is not a number")
    if not d.is_finite():
        raise ValueError("value must be finite")
    exp = d.as_tuple().exponent
    places = max(0, -exp) if isinstance(exp, int) else 0
    return float(d), min(places, MAX_DECIMALS)


def _matches(claimed: float, places: int, actual: float, scale: float) -> tuple[bool, float]:
    """Does `actual` (in the API's unit) round to `claimed` (in the agent's unit, `scale` x API)?"""
    shown = actual * scale
    tol = 0.5 * 10 ** (-places)
    return abs(shown - claimed) <= tol + 1e-9 * max(1.0, abs(shown)), shown


def _metric_value(place_id: str, metric_id: str, include_territories: bool, rel: Release | None, v2):
    from .v2 import place_context
    ctx = place_context(place_id, include_territories, rel=rel, v2=v2)
    for card in ctx["cards"].values():
        for m in card["metrics"]:
            if m["metric_id"] == metric_id:
                return m, ctx
    return None, ctx


def check_figure(fig: dict, rel: Release, v2=None) -> dict:
    """Check one figure. Never raises for bad input: returns status `invalid` with a message."""
    out = {"figure": fig, "status": INVALID, "actual": None, "actual_status": None, "message": ""}
    if not isinstance(fig, dict):
        out["message"] = "a figure must be an object"
        return out
    kind = fig.get("kind")
    place_id = fig.get("place_id")
    unit = fig.get("unit") or "fraction"
    incl = fig.get("include_territories", True)
    if kind not in FIGURE_KINDS:
        out["message"] = f"'kind' must be one of {', '.join(FIGURE_KINDS)}"
        return out
    if not isinstance(place_id, str) or not place_id.strip():
        out["message"] = "'place_id' is required (find ids with GET /api/places?q=...)"
        return out
    if unit not in UNITS:
        out["message"] = f"'unit' must be one of {', '.join(UNITS)}"
        return out
    if not isinstance(incl, bool):
        out["message"] = "'include_territories' must be true or false"
        return out
    try:
        claimed, places = _decimals(fig.get("value"))
    except ValueError as e:
        out["message"] = str(e)
        return out
    scale = 100.0 if unit == "percent" else 1.0

    try:
        if kind == "indicator":
            name, field = fig.get("indicator"), fig.get("field") or "value"
            if name not in INDICATORS:
                out["message"] = f"'indicator' must be one of {', '.join(INDICATORS)}"
                return out
            if field not in INDICATOR_FIELDS or (field != "value" and name != "pressure_level"):
                out["message"] = "'field' must be 'value' (or a pressure_level field: fishing_hours_per_year, " \
                                 "share_in_protected, share_in_highly_protected)"
                return out
            res = compute_indicators(rel, [place_id.strip()], include_territories=incl, indicators=[name])
            ind = res["indicators"][0]
            actual, actual_status = ind.get(field), ind.get("status")
            out["source"] = {"api": f"GET /api/indicators?place_id={place_id.strip()}&indicators={name}"
                                    f"&include_territories={str(incl).lower()}",
                             "release": res["release"]}
        else:
            metric_id = fig.get("metric_id")
            if not isinstance(metric_id, str) or not metric_id:
                out["message"] = "'metric_id' is required (see GET /api/v2/metrics)"
                return out
            m, ctx = _metric_value(place_id.strip(), metric_id, incl, rel, v2)
            if m is None:
                out["message"] = f"place {place_id} has no metric '{metric_id}' (see GET /api/v2/metrics)"
                return out
            actual, actual_status = m.get("value"), m.get("status")
            out["source"] = {"api": f"GET /api/v2/context?place_id={place_id.strip()}"
                                    f"&include_territories={str(incl).lower()}",
                             "release": ctx.get("release"), "v2_release": ctx.get("v2_release")}
    except OceanError as e:
        out["message"] = e.message + (f" {e.hint}" if e.hint else "")
        return out

    out["actual_status"] = actual_status
    if actual is None or not isinstance(actual, (int, float)):
        out["status"] = NOT_CHECKABLE
        out["message"] = f"our data has no value here (status: {actual_status}), so the figure cannot be checked"
        return out
    ok, shown = _matches(claimed, places, float(actual), scale)
    out["actual"] = round(shown, max(places + 2, 4))
    out["status"] = MATCH if ok else MISMATCH
    out["message"] = (f"matches our value {shown:.{max(places + 2, 2)}f} {unit} at {places} decimal place(s)" if ok
                      else f"our value is {shown:.{max(places + 2, 2)}f} {unit}; you wrote {fig.get('value')}")
    return out


def check_figures(figures, rel: Release, v2=None) -> dict:
    """Check every figure. Overall status: passed (all match), partial (the rest match but some
    cannot be checked), failed (any mismatch or invalid), no_figures."""
    if figures is None:
        figures = []
    if not isinstance(figures, list):
        raise OceanError("'figures' must be a list", code="invalid_parameter")
    if len(figures) > MAX_FIGURES:
        raise OceanError(f"at most {MAX_FIGURES} figures per finding", code="invalid_parameter",
                         hint="Split the evidence into several findings.")
    results = [check_figure(f, rel, v2) for f in figures]
    statuses = {r["status"] for r in results}
    if not results:
        overall = NO_FIGURES
    elif statuses & {MISMATCH, INVALID}:
        overall = FAILED
    elif NOT_CHECKABLE in statuses:
        overall = PARTIAL
    else:
        overall = PASSED
    v2_release = None
    try:
        from .v2 import get_v2
        v2_release = (v2 or get_v2()).release_id
    except Exception:  # noqa: BLE001 - no v2 release: v1 checks still stand
        pass
    return {"status": overall, "release": rel.release_id, "v2_release": v2_release,
            "method": "recomputed with ocean_core; a figure matches when our value rounds to it at the "
                      "precision written",
            "figures": results}
