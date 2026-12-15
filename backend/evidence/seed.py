"""Idempotent seeding of the 4 Research Briefs' key findings into /evidence on startup."""
from __future__ import annotations

import json
import re

from .store import JSON_COLS, Store

_PLACE_FALLBACKS = {
    "iho:north-sea": "North Sea",
    "country:SYC": "Seychelles",
    "highseas:north-atlantic-ocean": "High seas of the North Atlantic Ocean",
    "eez:21798": "Joint regime area (Australia / Papua New Guinea)",
    "highseas:north-pacific-ocean": "High Seas of the North Pacific Ocean",
    "eez:8325": "Fijian Exclusive Economic Zone",
    "country:GBR": "United Kingdom",
    "country:FRA": "France",
    "country:BRA": "Brazil",
    "iho:southern-ocean": "Southern Ocean",
    "country:AUS": "Australia",
}

_TOPIC_BY_FINDING = {
    ("dogger-bank", "uk-ban"): "enforcement",
    ("dogger-bank", "uk-north-sea-byelaw"): "management_plan",
    ("dogger-bank", "eu-2030"): "governance",
    ("seychelles", "debt-swap"): "finance",
    ("seychelles", "blue-bond"): "finance",
    ("seychelles", "zones"): "management_plan",
    ("sargasso-sea", "bbnj-in-force"): "legal",
    ("sargasso-sea", "bbnj-mpas"): "governance",
    ("sargasso-sea", "hamilton"): "governance",
    ("sargasso-sea", "high-seas"): "ecology",
    ("torres-strait", "treaty"): "legal",
    ("torres-strait", "joint-fisheries"): "fishing",
    ("torres-strait", "dugong-turtle"): "community",
}


def _format_num(n: dict) -> str:
    val = n.get("value")
    unit = n.get("unit", "")
    if val is None:
        return "not assessed"
    if unit == "share":
        pct = float(val) * 100.0
        return "<0.1%" if 0 < pct < 0.1 else f"{pct:.1f}%"
    if unit == "km2":
        return f"{float(val):,.0f} km²"
    if unit == "hours_per_year":
        return f"{float(val):,.0f} hours/yr"
    return str(val)


def _expand_text(text: str, numbers: list[dict]) -> str:
    by_id = {n["id"]: _format_num(n) for n in numbers}
    return re.sub(r"\{num:([a-z0-9_]+)\}", lambda m: by_id.get(m.group(1), m.group(0)), text)


def _title_from_text(text: str, fallback: str) -> str:
    first = text.split(". ")[0].strip().rstrip(".")
    if len(first) <= 120:
        return first
    return first[:117].rstrip() + "…"


def _place_name(place_id: str) -> str:
    try:
        from ocean_core import get_release
        p = get_release().places.get(place_id)
        if p:
            return p.name
    except Exception:  # noqa: BLE001
        pass
    return _PLACE_FALLBACKS.get(place_id, place_id)


def _indicator_figures(brief: dict, place_id: str) -> tuple[list[dict], dict]:
    """Extract verified get_indicators pct_protected figures for this brief's place_id when available."""
    figs: list[dict] = []
    for n in brief.get("numbers") or []:
        if n.get("tool") == "get_indicators" and n.get("args", {}).get("place_ids") == [place_id]:
            path = n.get("path", "")
            if path == "indicators[indicator=pct_protected].value" and isinstance(n.get("value"), (int, float)):
                figs.append({
                    "kind": "indicator",
                    "place_id": place_id,
                    "indicator": "pct_protected",
                    "value": round(float(n["value"]) * 100.0, 2),
                    "unit": "percent",
                })
                break
    if not figs:
        return [], {"status": "no_figures", "release": brief.get("checked_release"), "figures": []}
    try:
        from ocean_core import get_release
        from ocean_core.evidence import check_figures
        rel = get_release()
        if rel.release_id == brief.get("checked_release"):
            chk = check_figures(figs, rel)
            if chk.get("status") in ("passed", "partial"):
                return figs, chk
    except Exception:  # noqa: BLE001
        pass
    return [], {"status": "no_figures", "release": brief.get("checked_release"), "figures": []}


def seed_from_briefs(store: Store) -> int:
    """Insert key findings from ocean_core/research_briefs/*.json idempotently (INSERT OR IGNORE).

    Safe to call on every startup: deterministic IDs ensure findings are never duplicated,
    existing reviews are preserved, and any soft-deleted seeded item stays deleted.
    """
    from ocean_core.briefs import _load_all

    briefs = _load_all()
    inserted = 0
    for bid, b in briefs.items():
        place_ids = b.get("place", {}).get("place_ids") or []
        if not place_ids:
            continue
        place_id = place_ids[0]
        place_name = _place_name(place_id)
        src_map = {s["id"]: s for s in (b.get("sources") or [])}
        figs, num_chk = _indicator_figures(b, place_id)
        ts = f"{b.get('researched_on', '2026-12-12')}T12:00:00.000000Z"

        for idx, f in enumerate(b.get("findings") or []):
            fid = f"f_seed_{bid}_{f['id']}".replace("-", "_")
            stmt = _expand_text(f.get("text", ""), b.get("numbers") or [])
            title = _title_from_text(stmt, f.get("id", bid))
            topic = _TOPIC_BY_FINDING.get((bid, f.get("id", "")), "governance")

            sources = []
            for ev in f.get("evidence") or []:
                s = src_map.get(ev.get("source"))
                if not s:
                    continue
                sources.append({
                    "url": s["url"],
                    "title": s["title"],
                    "publisher": s.get("publisher") or "",
                    "published": s.get("date"),
                    "accessed": s.get("accessed") or b.get("researched_on", "2026-12-12"),
                    "quote": ev["quote"],
                })
            if not sources:
                continue

            use_figs = figs if idx == 0 else []
            use_chk = num_chk if idx == 0 else {"status": "no_figures", "release": b.get("checked_release"), "figures": []}

            row = {
                "id": fid,
                "author_id": "seed:research-briefs",
                "author_handle": "research-briefs",
                "author_team": "GDSC Research Briefs",
                "place_id": place_id,
                "place_name": place_name,
                "topic": topic,
                "question_id": None,
                "title": title[:160],
                "statement": f"{stmt} (From Field Brief: {b['title']})"[:2000],
                "figures": use_figs,
                "sources": sources[:4],
                "number_check": use_chk,
                "deleted": 0,
                "created_at": ts,
                "updated_at": ts,
            }
            for c in JSON_COLS:
                row[c] = json.dumps(row[c], ensure_ascii=False, separators=(",", ":"))
            if store.seed_finding(row):
                inserted += 1
    return inserted


_BRIEF_QUESTION_META: dict[tuple[str, int], tuple[str, str]] = {
    ("dogger-bank", 0): ("fishing", "Tests whether the UK June 2022 bottom-towed gear ban reduced industrial fishing in practice."),
    ("dogger-bank", 1): ("enforcement", "Separates non-binding EU 2030 targets from enforceable national gear closures across shared waters."),
    ("dogger-bank", 2): ("fishing", "Clarifies actual benthic damage risk where AIS vessel classes mix bottom and midwater trawls."),
    ("dogger-bank", 3): ("governance", "Explains why MPAtlas rates strict protection at 0% despite partial gear restrictions."),
    ("seychelles", 0): ("management_plan", "Determines whether Seychelles' 15% high-biodiversity Zone 1 is actively enforced on the water."),
    ("seychelles", 1): ("enforcement", "Checks compliance inside designated zones where AIS fishing activity still appears."),
    ("seychelles", 2): ("finance", "Tracks whether sovereign blue bond proceeds translate into on-the-water MPA capacity."),
    ("sargasso-sea", 0): ("legal", "Identifies which BBNJ Parties are moving to turn voluntary protection into a binding high-seas MPA."),
    ("sargasso-sea", 1): ("governance", "Clarifies how a BBNJ reserve coordinates with existing IMO shipping and ICCAT fisheries rules."),
    ("sargasso-sea", 2): ("ecology", "Checks non-fishing pressures (shipping, sargassum harvesting, pollution) invisible to AIS fishing data."),
    ("torres-strait", 0): ("legal", "Evaluates whether the Torres Strait Protected Zone meets CBD OECM criteria despite being absent from WDPA."),
    ("torres-strait", 1): ("governance", "Establishes legal authority and joint-consent rules for any formal MPA in the shared zone."),
    ("torres-strait", 2): ("fishing", "Brings small-boat catch data where AIS vessel tracking misses traditional and coastal fleets."),
}

_CURATED_30X30_QUESTIONS: list[dict] = [
    {
        "id": "q_seed_30x30_ccz_bbnj",
        "place_id": "highseas:north-pacific-ocean",
        "topic": "legal",
        "question": "How do ISA Clarion-Clipperton Zone no-mining buffers (APEIs) interact with proposals for binding BBNJ high-seas MPAs?",
        "why_it_matters": "High-seas mining buffers protect seabed nodules from ISA contracts, but do not automatically regulate fishing or shipping.",
    },
    {
        "id": "q_seed_30x30_fiji_plan",
        "place_id": "eez:8325",
        "topic": "management_plan",
        "question": "Which offshore areas are covered by Fiji's 30% marine protection commitment, and what legally binding management plans are in force?",
        "why_it_matters": "Distinguishes political 30×30 pledges and proposed sites from gazetted, enforceable marine reserves.",
    },
    {
        "id": "q_seed_30x30_gbr_byelaws",
        "place_id": "country:GBR",
        "topic": "enforcement",
        "question": "Beyond Dogger Bank, which UK offshore MPAs have active bottom-towed fishing gear byelaws in force today?",
        "why_it_matters": "Helps planners tell designated MPAs apart from sites with binding seafloor gear restrictions.",
    },
    {
        "id": "q_seed_30x30_fra_overseas",
        "place_id": "country:FRA",
        "topic": "governance",
        "question": "How does strict no-take marine protection differ between mainland French waters and France's overseas territories?",
        "why_it_matters": "Large overseas parks can make national 30×30 totals look high while mainland or coastal ecosystems remain lightly protected.",
    },
    {
        "id": "q_seed_30x30_bra_offshore",
        "place_id": "country:BRA",
        "topic": "enforcement",
        "question": "What enforcement and zoning rules apply inside Brazil's large offshore MPAs (São Pedro e São Paulo and Trindade e Martim Vaz), and why is strict protection rated lower on MPAtlas?",
        "why_it_matters": "Clarifies whether large multi-use oceanic APAs restrict industrial extraction or function largely as buffer zones.",
    },
    {
        "id": "q_seed_30x30_ccamlr",
        "place_id": "iho:southern-ocean",
        "topic": "legal",
        "question": "What is the current CCAMLR negotiation status of proposed Southern Ocean MPAs (East Antarctica, Weddell Sea, and Antarctic Peninsula)?",
        "why_it_matters": "Southern Ocean proposals require CCAMLR consensus and represent major unfinalized high-latitude conservation gaps.",
    },
    {
        "id": "q_seed_30x30_aus_zones",
        "place_id": "country:AUS",
        "topic": "management_plan",
        "question": "Inside Australia's marine park network, what share is managed as strict no-take National Park Zones versus multi-use zones allowing commercial fishing?",
        "why_it_matters": "Shows how zoning splits inside a large national network affect effective biodiversity protection.",
    },
]


def seed_questions(store: Store) -> int:
    """Seed open research questions from the 4 Field Briefs plus curated 30x30 gaps idempotently."""
    from ocean_core.briefs import _load_all

    briefs = _load_all()
    inserted = 0
    seq = 0
    for bid, b in briefs.items():
        place_ids = b.get("place", {}).get("place_ids") or []
        if not place_ids:
            continue
        place_id = place_ids[0]
        place_name = _place_name(place_id)
        base_date = b.get("researched_on", "2026-12-12")
        for idx, qtext in enumerate(b.get("open_questions") or []):
            seq += 1
            qid = f"q_seed_{bid}_{idx + 1}".replace("-", "_")
            topic, why = _BRIEF_QUESTION_META.get(
                (bid, idx),
                ("governance", f"Open partner question from Field Brief: {b.get('title', bid)}."),
            )
            ts = f"{base_date}T10:{seq // 60:02d}:{seq % 60:02d}.000000Z"
            row = {
                "id": qid,
                "author_id": "seed:research-desk",
                "author_handle": "research-desk",
                "author_team": "Ocean 30×30 Lab",
                "place_id": place_id,
                "place_name": place_name,
                "topic": topic,
                "question": str(qtext)[:300],
                "why_it_matters": why,
                "brief_id": bid,
                "deleted": 0,
                "created_at": ts,
                "updated_at": ts,
            }
            if store.seed_question(row):
                inserted += 1

    for idx, cq in enumerate(_CURATED_30X30_QUESTIONS):
        ts = f"2026-12-12T11:00:{idx + 1:02d}.000000Z"
        row = {
            "id": cq["id"],
            "author_id": "seed:research-desk",
            "author_handle": "research-desk",
            "author_team": "Ocean 30×30 Lab",
            "place_id": cq["place_id"],
            "place_name": _place_name(cq["place_id"]),
            "topic": cq["topic"],
            "question": cq["question"],
            "why_it_matters": cq["why_it_matters"],
            "brief_id": None,
            "deleted": 0,
            "created_at": ts,
            "updated_at": ts,
        }
        if store.seed_question(row):
            inserted += 1

    return inserted
