"""Reports requirement (11-14): export key insights for a region or a set of regions.

GET /api/report?place_id=country:FRA&place_id=country:ESP&format=csv|json
One row per place plus a combined row (overlaps counted once) when several are picked.
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse, Response

from ocean_core import get_release
from ocean_core.gaps import get_gaps
from ocean_core.indicators import INDICATORS, compute_indicators
from ocean_core.overlap import compute_overlap
from ocean_core.places import place_detail, split_ids

router = APIRouter(prefix="/api", tags=["api"])

DISCLAIMER = ("Indicative only, not a recommendation to protect an area. A missing protection "
              "status does not mean an area is not important.")
MAX_PLACES = 25

# PT-6.3 (2026-12-14): the classic page in French downloads its report with ?lang=fr, so the
# notes a person reads (disclaimer, rules, cite-as, the comment lines) come in French. Column
# names, JSON keys, ids, statuses and numbers never change with the language, so a script reads
# every file the same way. MCP has no lang: agents translate the JSON themselves.
LANGS = ("en", "fr")
_FR = {
    DISCLAIMER: ("Indicatif seulement, pas une recommandation de protéger une zone. Un statut de protection "
                 "manquant ne signifie pas qu’une zone est sans importance."),
    "well protected = MPAtlas fully/highly protected >= 30% of the whole site; "
    "not_assessed = protected parts with no known MPAtlas level (not 'not well protected')":
        ("bien protégé = MPAtlas en protection intégrale/forte >= 30 % du site entier ; "
         "not_assessed = parties protégées sans niveau MPAtlas connu (pas « mal protégé »)"),
    "important_overlap = area in 2+ important-area types; share of the important area in scope":
        ("important_overlap = surface dans au moins 2 types de zones importantes ; part de la zone "
         "importante du périmètre"),
    "pressure_level = AIS fishing hours per km2 per year (Global Fishing Watch); pressure_class "
    "low..very_high; fishing_share_in_* = share of the scope's fishing hours inside those areas":
        ("pressure_level = heures de pêche AIS par km2 et par an (Global Fishing Watch) ; pressure_class "
         "low..very_high ; fishing_share_in_* = part des heures de pêche du périmètre dans ces zones"),
    "important sites with no protection (protected_share under the gap rule)":
        "sites importants sans protection (protected_share sous la règle des lacunes)",
    "every important site with its MPAtlas level, best protected first":
        "chaque site important avec son niveau MPAtlas, le mieux protégé d’abord",
    "every important site in scope; the summary has the overlap area":
        "chaque site important du périmètre ; la synthèse donne la surface de chevauchement",
    "every important site in scope": "chaque site important du périmètre",
}


LANG_HELP = ("Language of the notes a person reads (disclaimer, rules, cite_as, CSV comment lines): en "
             "(default) or fr. Column names, JSON keys, ids and numbers do not change.")


def _l(text: str, lang: str) -> str:
    """A note in the report's language (unknown text stays English)."""
    return _FR.get(text, text) if lang == "fr" else text


def cite_as(release_id: str, generated_at: str | None = None, lang: str = "en") -> str:
    """Partner theme PT-4.2 (2026-12-14): a plain "Cite as" line for every export, so a figure
    can be defended in a report. Same wording as citeAs() in frontend/src/cite.ts. The base URL
    is PUBLIC_BASE_URL (set in the image); without it the links stay relative."""
    from backend.api.routes.api import public_base
    base = public_base(None)
    day = (generated_at or datetime.now(timezone.utc).isoformat())[:10]
    if lang == "fr":
        return (f"Ocean Protection Gaps, version des données {release_id}, {base}/methods (consulté le {day}). "
                f"Jeux de données d’origine et licences : {base}/data.")
    return (f"Ocean Protection Gaps, data release {release_id}, {base}/methods (accessed {day}). "
            f"Original datasets and licences: {base}/data.")
# Week-4 items 5-6: important sites per MPAtlas level (well protected = MPAtlas fully/highly
# protected >= 30% of the site; not assessed is never "not well protected") and the area where
# 2+ important-area types overlap. Empty cells mean null (no site / nothing to overlap), not 0.
SITE_COLUMNS = ["important_sites", "well_protected_sites", "not_well_protected_sites", "partly_assessed_sites",
                "not_assessed_sites"]
OVERLAP_COLUMNS = ["important_overlap_km2", "important_overlap_share", "important_overlap_status"]
# Fishing pressure (ADR 0006): pressure_level is the value (AIS fishing hours/km2/year); these
# columns carry its level and where the fishing happens. Empty (null) when not computed, never 0.
PRESSURE_COLUMNS = {"pressure_class": "level", "fishing_hours_per_year": "fishing_hours_per_year",
                    "fishing_share_in_protected": "share_in_protected",
                    "fishing_share_in_highly_protected": "share_in_highly_protected"}


def _name(rel, pid: str) -> str:
    try:
        return place_detail(rel, pid).get("name") or pid
    except Exception:  # noqa: BLE001 - unknown ids are reported by compute_indicators
        return pid


def _row(rel, label: str, ids: list[str], layers) -> dict:
    res = compute_indicators(rel, ids, layers)
    row: dict = {"place": label, "place_ids": " + ".join(ids), "area_km2": res["scope"]["area_km2"]}
    datasets: set[str] = set()
    for r in res["indicators"]:
        row[r["indicator"]] = r["value"]
        row[f"{r['indicator']}_status"] = r["status"]
        datasets.update(r.get("datasets") or [])
        if r["indicator"] == "pressure_level":
            row.update({col: r.get(key) for col, key in PRESSURE_COLUMNS.items()})
    g = get_gaps(rel, ids, limit=1)
    row["important_sites"] = g["total"]
    for lv, n in g["level_counts"].items():
        row[f"{lv}_sites"] = n
    o = compute_overlap(rel, ids)
    row["important_overlap_km2"] = o["overlap_km2"]
    row["important_overlap_share"] = o["share_of_union"]  # of the important area in scope
    row["important_overlap_status"] = o["status"]
    row["datasets"] = ", ".join(sorted(datasets))
    return row


def build_report(place_ids: list[str], layers=None, lang: str = "en") -> dict:
    rel = get_release()
    ids = split_ids(place_ids)[:MAX_PLACES]
    rows = [_row(rel, _name(rel, pid), [pid], layers) for pid in ids]
    if len(ids) > 1:
        label = f"Combinés ({len(ids)} lieux)" if lang == "fr" else f"Combined ({len(ids)} places)"
        rows.append(_row(rel, label, ids, layers))
    generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return {
        "release": rel.release_id,
        "generated_at": generated_at,
        "disclaimer": _l(DISCLAIMER, lang),
        "cite_as": cite_as(rel.release_id, generated_at, lang),
        "indicators": list(INDICATORS),
        "site_rule": _l("well protected = MPAtlas fully/highly protected >= 30% of the whole site; "
                        "not_assessed = protected parts with no known MPAtlas level (not 'not well protected')", lang),
        "overlap_rule": _l("important_overlap = area in 2+ important-area types; share of the important area in scope",
                           lang),
        "pressure_rule": _l("pressure_level = AIS fishing hours per km2 per year (Global Fishing Watch); pressure_class "
                            "low..very_high; fishing_share_in_* = share of the scope's fishing hours inside those areas",
                            lang),
        "rows": rows,
    }


def _release_line(rep: dict, lang: str) -> str:
    """The second comment line: release, time and cite-as (line count and header row stay put)."""
    if lang == "fr":
        return f"# version {rep['release']}, générée le {rep['generated_at']} ; citer comme : {rep['cite_as']}\n"
    return f"# release {rep['release']}, generated {rep['generated_at']}; cite as: {rep['cite_as']}\n"


def report_csv(rep: dict, lang: str = "en") -> str:
    cols = (["place", "place_ids", "area_km2"] + [c for i in INDICATORS for c in (i, f"{i}_status")]
            + list(PRESSURE_COLUMNS) + SITE_COLUMNS + OVERLAP_COLUMNS + ["datasets"])
    buf = io.StringIO()
    buf.write(f"# {rep['disclaimer']}\n" + _release_line(rep, lang))
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    w.writerows(rep["rows"])
    return buf.getvalue()


# -- analysis export (2026-12-07): the current analysis view, for the selection or the world ----------

ANALYSIS_VIEWS = ("gaps", "well-protected", "overlap", "off")
SITE_EXPORT_COLUMNS = ["name", "dataset", "site_id", "area_km2", "protected_share", "is_gap", "mpatlas_level",
                       "highly_protected_share", "mpatlas_coverage", "fishing_intensity", "iso3"]
VIEW_SITES = {
    "gaps": "important sites with no protection (protected_share under the gap rule)",
    "well-protected": "every important site with its MPAtlas level, best protected first",
    "overlap": "every important site in scope; the summary has the overlap area",
    "off": "every important site in scope",
}


def _site_row(s: dict) -> dict:
    row = {k: s.get(k) for k in SITE_EXPORT_COLUMNS if k in s}
    row.update({"dataset": s.get("dataset_id"), "site_id": s.get("feature_id"),
                "iso3": " ".join(s.get("iso3") or [])})
    return row


def build_analysis(place_ids: list[str] | None = None, view: str = "gaps",
                   dataset: str | None = None, layers=None, lang: str = "en") -> dict:
    """The analysis view as a table: summary rows (as GET /api/report) and every site the view
    lists, all pages. No place means the world. dataset = the important-area types counted.
    The retired view gaps-share (2026-12-11) is read as gaps, so old calls still work."""
    from backend.api.routes.api import RETIRED_VIEWS
    from ocean_core.errors import InvalidParameter
    from ocean_core.release import MPATLAS_LEVELS
    view = RETIRED_VIEWS.get(view, view)
    if view not in ANALYSIS_VIEWS:
        raise InvalidParameter(f"Unknown view '{view}'", hint=f"Use one of: {', '.join(ANALYSIS_VIEWS)}.",
                               code="unknown_view")
    rel = get_release()
    ids = split_ids(place_ids or ["world"])[:MAX_PLACES] or ["world"]
    summary = build_report(ids, layers, lang)
    sites: list[dict] = []
    res = get_gaps(rel, ids, dataset, only_gaps=view == "gaps", limit=1,
                   level=",".join(MPATLAS_LEVELS) if view == "well-protected" else None, _rows=sites)
    return {
        "release": rel.release_id, "generated_at": summary["generated_at"], "disclaimer": summary["disclaimer"],
        "cite_as": summary["cite_as"], "view": view, "scope": {"place_ids": ids, "names": [r["place"] for r in summary["rows"]]},
        "dataset": res["dataset"], "gap_rule": res["gap_rule"], "well_protected_rule": res["well_protected_rule"],
        "sites_rule": _l(VIEW_SITES[view], lang), "site_count": len(sites), "gap_count": res["gap_count"],
        "level_counts": res["level_counts"],
        "summary": summary["rows"], "sites": [_site_row(s) for s in sites],
    }


def analysis_csv(rep: dict, lang: str = "en") -> str:
    """Two tables in one file: the summary, a blank line, then the sites."""
    cols = (["place", "place_ids", "area_km2"] + [c for i in INDICATORS for c in (i, f"{i}_status")]
            + list(PRESSURE_COLUMNS) + SITE_COLUMNS + OVERLAP_COLUMNS + ["datasets"])
    buf = io.StringIO()
    view_line = (f"# vue {rep['view']} ; {rep['gap_rule']} ; sites : {rep['sites_rule']}\n" if lang == "fr"
                 else f"# view {rep['view']}; {rep['gap_rule']}; sites: {rep['sites_rule']}\n")
    buf.write(f"# {rep['disclaimer']}\n" + _release_line(rep, lang) + view_line)
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    w.writerows(rep["summary"])
    buf.write("\n")
    w = csv.DictWriter(buf, fieldnames=SITE_EXPORT_COLUMNS, extrasaction="ignore")
    w.writeheader()
    w.writerows(rep["sites"])
    return buf.getvalue()


@router.get("/analysis-export")
def api_analysis_export(place_id: list[str] | None = Query(None, description="Places; default the world. Up to 25"),
                        view: str = Query("gaps", description="gaps, well-protected, overlap or off"),
                        gap_share: float | None = Query(None, include_in_schema=False),  # retired view, ignored
                        dataset: str | None = Query(None, description="Important-area types counted, comma-separated (default all)"),
                        layers: list[str] | None = Query(None),
                        format: str = Query("csv", pattern="^(csv|json)$"),
                        lang: str = Query("en", pattern="^(en|fr)$", description=LANG_HELP)):
    rep = build_analysis(place_id, view, dataset, layers, lang)
    if format == "json":
        return JSONResponse(rep)
    return Response(analysis_csv(rep, lang), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="ocean-analysis-{rep["release"]}.csv"'})


@router.get("/report")
def api_report(place_id: list[str] = Query(..., description="Repeat or comma-separate, up to 25"),
               layers: list[str] | None = Query(None), format: str = Query("csv", pattern="^(csv|json)$"),
               lang: str = Query("en", pattern="^(en|fr)$", description=LANG_HELP)):
    rep = build_report(place_id, layers, lang)
    if format == "json":
        return JSONResponse(rep)
    return Response(report_csv(rep, lang), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="ocean-protection-report-{rep["release"]}.csv"'})
