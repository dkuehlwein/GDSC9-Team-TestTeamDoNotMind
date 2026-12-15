"""Glossary: what each dataset and region type means, in plain language (week-4 item 1).

One source for the UI (Data tab, via GET /api/help `glossary`), REST, MCP (`get_glossary`)
and /llms.txt. Dataset terms (MPA, OECM, EBSA, ...) reuse the dataset's own `description`
from datasets.json, so a dataset is explained with the same words everywhere. Dates and the
gap threshold come from the release, so the text follows what is actually released.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from .release import GAP_MAX_SHARE, Release

# (id, term, dataset_id or None, text). Text is used as-is for concept terms; for dataset
# terms it is only the fallback when datasets.json has no description.
_TERMS: list[tuple[str, str, str | None, str]] = [
    ("eez", "EEZ (Exclusive Economic Zone)", None,
     "The sea up to 200 nautical miles (370 km) from a country's coast, where that country has rights "
     "over fishing, energy and other resources. The map shows each country's EEZ waters; a country's "
     "figures cover its EEZ, with or without its overseas territories."),
    ("iho", "IHO sea", None,
     "A named sea or ocean area as defined by the International Hydrographic Organization, for example "
     "the North Sea or the Coral Sea. You can search for one by name; its figures cover every EEZ and "
     "high-seas part inside it."),
    ("high_seas", "High seas", None,
     "Ocean beyond every country's EEZ, under no single country's jurisdiction. Search 'high seas' to "
     "see it as a whole or per ocean basin."),
    ("un_region", "UN region", None,
     "A geographic grouping of countries from the UN M49 standard, for example Oceania or Latin America "
     "and the Caribbean. A region's sea area is the EEZs of its countries."),
    ("mpa", "MPA (marine protected area)", "wdpa-mpa",
     "An area at sea that a government has designated to conserve nature."),
    ("oecm", "OECM (other effective area-based conservation measure)", "wdpa-oecm",
     "An area that is not a protected area but is managed in a way that conserves nature in the long term."),
    ("mpatlas_levels", "MPAtlas protection levels", "mpatlas",
     "How strongly an MPA zone protects nature, rated with The MPA Guide."),
    ("ebsa", "EBSA (Ecologically or Biologically Significant Marine Area)", "ebsa",
     "An area that expert workshops of the Convention on Biological Diversity described as especially "
     "important for ocean life."),
    ("imma", "IMMA (Important Marine Mammal Area)", "imma",
     "A habitat that matters for whales, dolphins, seals or other marine mammals."),
    ("kba", "KBA (Key Biodiversity Area), marine part", "kba",
     "A site that contributes significantly to the global persistence of biodiversity. Only the part at sea is used."),
    ("isra", "ISRA (Important Shark and Ray Area)", "isra",
     "A habitat that matters for sharks, rays or chimaeras."),
    ("important_area", "Important area", None, ""),  # text built from the release (below)
    ("should_be_protected", "Should be protected", None,
     "The map's category for important areas (EBSA, IMMA, KBA, ...): areas that matter most for ocean "
     "life. It says why an area matters, not whether it is already protected; 'Already protected' is the "
     "category for MPAs and OECMs, and a gap is an important area that is not yet protected."),
    ("gap", "Gap", None, ""),
    ("pressure", "Pressure", "gfw", ""),
]


def _dataset(rel: Release, ds: str | None) -> dict:
    return (rel.datasets_by_id.get(ds) or {}) if ds else {}


def upcoming_date(iso, today: date | None = None) -> str | None:
    """'2026-12-05' while that date is still ahead; None once it has passed or is unknown, so no
    text ever promises a date in the past (the dataset arrives with the next release)."""
    if not iso:
        return None
    day = str(iso)[:10]
    today = today or datetime.now(timezone.utc).date()
    return day if day >= today.isoformat() else None


def _named(d: dict) -> str:
    """'ISRA (2026-12-05)', or just 'ISRA' when no date is ahead."""
    when = upcoming_date(d.get("release_date"))
    return d["dataset_id"].upper() + (f" ({when})" if when else "")


def _coming(d: dict) -> str:
    """' Coming 2026-12-05.' for an unreleased dataset with a date ahead, '' otherwise."""
    if d and d.get("status") != "available":
        when = upcoming_date(d.get("release_date"))
        return f" Coming {when}." if when else ""
    return ""


def glossary(rel: Release) -> list[dict]:
    """[{id, term, text, dataset_id?, status?}] in display order."""
    from .catalog import important_dataset_ids
    imp = important_dataset_ids(rel)
    imp_names = [i.upper() for i in imp] or ["none yet"]
    upcoming_imp = [d for d in rel.datasets if d.get("category") == "important" and d.get("status") != "available"]
    pct = f"{GAP_MAX_SHARE * 100:g}%"
    out = []
    for tid, term, ds, text in _TERMS:
        d = _dataset(rel, ds)
        if tid == "important_area":
            text = ("An area flagged as ecologically important by a scientific dataset: "
                    + ", ".join(imp_names)
                    + (" (KBAs: marine part only)" if "kba" in imp else "")
                    + (", and later " + ", ".join(_named(x) for x in upcoming_imp) if upcoming_imp else "")
                    + ". A missing protection status does not mean an area is not important.")
        elif tid == "gap":
            text = (f"An important area that is under {pct} protected: less than {pct} of its area lies inside an "
                    "MPA or OECM (Tutorial 3's 'no overlap' rule; ignoring slivers along the edges is our tolerance, not an official rule). "
                    "A gap is an indicative finding "
                    "about overlap, not a recommendation to protect the area.")
        elif tid == "pressure":
            text = ("Human pressure on the ocean, starting with fishing effort from Global Fishing Watch "
                    "(vessel tracking)." + _coming(d)
                    + (" Until then the pressure level is 'not available yet', never 0."
                       if d.get("status") != "available" else ""))
        elif ds:
            text = (d.get("description") or text) + _coming(d)
        row = {"id": tid, "term": term, "text": text}
        if ds:
            row["dataset_id"] = ds
            if d.get("status"):
                row["status"] = d["status"]
        out.append(row)
    return out
