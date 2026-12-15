"""Ocean Case Files: the /play game's cases (docs/wiki/v2-app.md "Ocean Case Files").

A case is a static JSON file in `ocean_core/play_cases/`: a real place, a question, candidate
sites, three evidence slots (one per pillar: Wildlife value, Human use, Governance), a few
scripted questions to invented characters ("pings"), and the rules for the stars. Numbers in
the texts are `{num:id}` placeholders in the research-brief format: each records the ocean_core
call that gives it, and tests re-run them against the release (`briefs.verify_numbers`), so a
case can never quote a figure the data does not give.

The browser holds no game logic: `score_case` runs the drawn area through the same
`analyze_area` as Draw area and decides the stars here. `get_case` leaves out the rules and
the expert answer; `score_case` returns the expert answer once a player has submitted.
ISRA sites never count (licence: no ISRA data in the public game).
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from .errors import InvalidParameter, NotFound
from .release import Release

CASES_DIR = Path(__file__).resolve().parent / "play_cases"
SLOTS = ("wildlife", "human", "governance")
SLOT_CARDS = {"wildlife": "ecological_value", "human": "use_pressure", "governance": "governance"}
EXCLUDED_DATASETS = {"isra"}
SHORTLIST_DATASETS = {"ebsa", "imma", "kba"}
MAX_SHORTLIST = 25
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,60}$")
_PUBLIC_KEYS = ("id", "order", "title", "teaser", "place", "minutes", "story", "goal", "steps", "slots", "pings",
                "attribution", "checked_release")


@lru_cache(maxsize=1)
def _load_all() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for p in sorted(CASES_DIR.glob("*.json")):
        c = json.loads(p.read_text(encoding="utf-8"))
        out[c["id"]] = c
    return out


def reset_cases() -> None:
    _load_all.cache_clear()


def _case(case_id: str) -> dict:
    c = _load_all().get(case_id)
    if c is None:
        raise NotFound(f"Unknown case '{case_id}'", hint="GET /api/v2/cases lists the cases", code="unknown_case")
    return c


def _numbers(c: dict) -> list[dict]:
    return [{k: n[k] for k in ("id", "label", "unit", "value")} for n in c["numbers"]]


def list_cases(current_release: str | None = None) -> dict:
    rows = [{"id": c["id"], "order": c["order"], "title": c["title"], "teaser": c["teaser"],
             "place": c["place"], "minutes": c["minutes"],
             "stale": bool(current_release) and current_release != c["checked_release"]}
            for c in sorted(_load_all().values(), key=lambda c: c["order"])]
    return {"release": current_release, "cases": rows, "total": len(rows)}


def get_case(rel: Release, case_id: str) -> dict:
    """The case as the player sees it: no rules, no expert answer. Candidates get their name,
    outline box, size and protected share from the release."""
    from .gaps import get_site
    c = _case(case_id)
    out = {k: c[k] for k in _PUBLIC_KEYS}
    out["release"] = rel.release_id
    out["stale"] = rel.release_id != c["checked_release"]
    out["numbers"] = _numbers(c)
    # What the stars are for (not how they are worked out): shown before the player submits.
    out["star_labels"] = [_STAR_LABELS[s["kind"]] if "label" not in s else s["label"] for s in star_specs(c)]
    # Slot answers are graded on the server; the player only sees each slot's question and help.
    out["slots"] = {k: {"question": s["question"], "help": s["help"], "card": SLOT_CARDS[k]}
                    for k, s in c["slots"].items()}
    cands = []
    for cand in c["candidates"]:
        sid = cand["site_id"]
        s = get_site(rel, sid.split(":", 1)[0], sid)
        cands.append({"site_id": sid, "name": s["name"], "hint": cand["hint"], "bbox": s["bbox"],
                      "area_km2": s["area_km2"], "protected_share": s["protected_share"]})
    out["candidates"] = cands
    return out


def _share(a, b) -> float | None:
    return a / b if a is not None and b else None


def score_case(case_id: str, geojson, slots: dict | None, analyze=None) -> dict:
    """Stars for a drawn park. `analyze` defaults to ocean_core.v2.analyze_area (validated, server
    release); tests may pass their own."""
    c = _case(case_id)
    rules = c["rules"]
    if analyze is None:
        from .v2 import analyze_area as analyze
    slots = slots or {}
    if not isinstance(slots, dict) or any(k not in SLOTS for k in slots):
        raise InvalidParameter("slots must be an object with the keys wildlife, human and governance",
                               hint='{"wildlife": "coral.protected_share", "human": null, "governance": null}')
    res = analyze(geojson)
    if res.get("status") != "ok":
        return {"status": res.get("status"), "case_id": case_id,
                "message": res.get("message") or "This area could not be checked. Draw your park over the sea."}

    sites = [s for s in res.get("sites") or [] if s["dataset"] not in EXCLUDED_DATASETS]
    sea = res.get("sea_km2") or 0.0
    gain = (res.get("what_if") or {}).get("gain_km2")
    new_share = _share(gain, sea)
    fish = ((res.get("indicators") or {}).get("fishing_hours_per_year") or {}).get("value")
    place_fish = next((n["value"] for n in c["numbers"] if n["id"] == rules.get("place_fishing_number")), None)
    fish_share = _share(fish, place_fish)
    ctx = res.get("context") or {}

    slot_rows, evidence_ok = [], True
    for k in SLOTS:
        spec, picked = c["slots"][k], slots.get(k)
        good = isinstance(picked, str) and picked in spec["good"]
        evidence_ok = evidence_ok and good
        slot_rows.append({"slot": k, "metric_id": picked if isinstance(picked, str) else None, "good": good,
                          "feedback": spec["good_feedback"] if good else (
                              spec["weak_feedback"] if picked else "This slot is still empty.")})

    facts = {"c": c, "rules": rules, "sites": sites, "new_share": new_share, "fish": fish,
             "fish_share": fish_share, "ctx": ctx, "sea": sea, "evidence_ok": evidence_ok}
    stars = [_STARS[s["kind"]](s, facts) for s in star_specs(c)]
    wi = res.get("what_if") or {}
    return {
        "status": "ok", "case_id": case_id, "release": res.get("release"), "approximate": True,
        "stars": stars, "star_count": sum(s["ok"] for s in stars), "solved": all(s["ok"] for s in stars),
        "slots": slot_rows,
        "area": {"sea_km2": sea, "new_share": new_share, "fishing_hours_per_year": fish,
                 "fishing_share_of_place": fish_share,
                 "seamounts": (ctx.get("seamounts") or {}).get("count"),
                 "port_distance_km": (ctx.get("port_distance_km") or {}).get("mean"),
                 "mining_claims_km2": (ctx.get("isa_claims_km2") or {}).get("value"),
                 "sites": [{"id": s["id"], "name": s["name"], "share_of_site_inside": s.get("share_of_site_inside"),
                            "is_gap": s.get("is_gap")} for s in sites[:10]],
                 "place_pct_before": wi.get("scope_pct_before"), "place_pct_after": wi.get("scope_pct_after"),
                 "place_names": wi.get("scope_names") or [], "place_label": _place_label(wi)},
        "shortlist_site_ids": [s["id"] for s in sites if s["dataset"] in SHORTLIST_DATASETS
                               and (s.get("share_of_site_inside") or 0) >= 0.5][:MAX_SHORTLIST],
        "expert": c["expert"],
        "numbers": _numbers(c),
    }


# -- stars -----------------------------------------------------------------------------------------
# Each case picks three stars from these kinds in rules.stars (default: sites, fishing_max,
# evidence, the stars of case 1). Every text is plain English for players about 10 to 14.
DEFAULT_STARS = [{"kind": "sites"}, {"kind": "fishing_max"}, {"kind": "evidence"}]


def star_specs(c: dict) -> list[dict]:
    return c["rules"].get("stars") or DEFAULT_STARS


def _star(spec: dict, sid: str, label: str, ok: bool, text: str) -> dict:
    return {"id": spec.get("id", sid), "label": spec.get("label", label), "ok": bool(ok), "text": text}


def _star_sites(spec: dict, f: dict) -> dict:
    r = f["rules"]
    covered = [s for s in f["sites"] if s["id"] in r["target_sites"]
               and (s.get("share_of_site_inside") or 0) >= r["min_share_of_site_inside"]]
    ok = len(covered) >= r["min_target_sites"] and f["new_share"] is not None and f["new_share"] >= r["min_new_share"]
    # The case's own short names read better than the official ones ("EBSA No 17: ...").
    short = {cand["site_id"]: cand["name"] for cand in f["c"]["candidates"]}
    named = [dict(s, name=short[s["id"]]) for s in covered if s["id"] in short] or covered
    if ok:
        text = f"Your park protects {_names(named)}, which had almost no protection before."
    elif covered:
        text = ("Your park covers an important wildlife area, but most of it was already protected. "
                "Look for a place with almost no protection yet.")
    else:
        text = ("Your park doesn't cover most of any candidate wildlife area with almost no protection. "
                "Try drawing around one of them.")
    return _star(spec, "place", "Protects what matters", ok, text)


def _star_fishing(spec: dict, f: dict) -> dict:
    fish, share = f["fish"], f["fish_share"]
    ok = fish is None or fish <= spec.get("max", f["rules"].get("max_fishing_hours_per_year", 0))
    part = f" (about {_pct(share)} of all tracked fishing in {f['c']['place']['name']})" if share is not None else ""
    if fish is None:
        text = "There is no tracked fishing data for this area."
    elif ok:
        text = f"Fishing boats with trackers spend about {_hours(fish)} here{part}, so few fishers lose out."
    else:
        text = (f"Fishing boats with trackers spend about {_hours(fish)} here{part}. That is a lot to close. "
                "Try a smaller park, or one away from the busiest fishing grounds.")
    return _star(spec, "fair", "Fair to fishers", ok, text)


def _star_seamounts(spec: dict, f: dict) -> dict:
    n = (f["ctx"].get("seamounts") or {}).get("count")
    need = spec["min"]
    ok = n is not None and n >= need
    if n is None:
        text = "There is no seamount data for this area yet."
    elif ok:
        text = f"Your park holds {n} seamounts (underwater mountains). Each one is home to its own deep-sea life."
    else:
        text = (f"Your park holds {n} seamount{'' if n == 1 else 's'} (underwater mountain{'' if n == 1 else 's'}). "
                f"Aim for at least {need}: look for the place on the map where they sit close together.")
    return _star(spec, "seamounts", "Protects the seamounts", ok, text)


def _star_port(spec: dict, f: dict) -> dict:
    km = (f["ctx"].get("port_distance_km") or {}).get("mean")
    ok = km is not None and km <= spec["max_km"]
    if km is None:
        text = "There is no distance-to-port data for this area."
    elif ok:
        text = (f"Your park is about {round(km):,} km from the nearest port on average, close enough for patrol "
                "boats to visit often.")
    else:
        text = (f"Your park is about {round(km):,} km from the nearest port on average. A patrol boat would need days "
                f"to get there and back, so few people could check who fishes there. Try a place within about "
                f"{spec['max_km']:,} km of a port.")
    return _star(spec, "reach", "Patrols can reach it", ok, text)


def _star_claims(spec: dict, f: dict) -> dict:
    claims = (f["ctx"].get("isa_claims_km2") or {}).get("value")
    share = _share(claims, f["sea"])
    ok = share is not None and share <= spec["max_share"]
    if share is None:
        text = "There is no mining claim data for this area yet."
    elif claims == 0:
        text = "Your park stays clear of every deep-sea mining claim, so no company already has the right to explore there."
    elif ok:
        text = (f"Only about {_pct(share)} of your park is inside a deep-sea mining claim, so the park and the miners "
                "would rarely meet.")
    else:
        text = (f"About {_pct(share)} of your park is inside deep-sea mining claims, where companies already have the "
                "right to explore. Try a place next to the claims, not on top of them.")
    return _star(spec, "claims", "Keeps clear of mining claims", ok, text)


def _star_evidence(spec: dict, f: dict) -> dict:
    ok = f["evidence_ok"]
    return _star(spec, "evidence", "Strong evidence", ok,
                 "All three clues back up your choice." if ok
                 else "Some clues don't back up your choice yet. See the notes on each slot.")


_STARS = {"sites": _star_sites, "fishing_max": _star_fishing, "seamounts_min": _star_seamounts,
          "port_max": _star_port, "claims_max": _star_claims, "evidence": _star_evidence}
_STAR_LABELS = {"sites": "Protects what matters", "fishing_max": "Fair to fishers",
                "seamounts_min": "Protects the seamounts", "port_max": "Patrols can reach it",
                "claims_max": "Keeps clear of mining claims", "evidence": "Strong evidence"}
_STAR_PARAMS = {"seamounts_min": ("min",), "port_max": ("max_km",), "claims_max": ("max_share",)}


def _place_label(wi: dict) -> str | None:
    """Plain name of what the "before and after" protection share is for."""
    ids, names = wi.get("scope_place_ids") or [], wi.get("scope_names") or []
    if not ids:
        return None
    if any(i.startswith("highseas:") for i in ids):
        return "the high seas (all the ocean beyond any country's waters)"
    return _names([{"name": n} for n in names])


def _names(sites: list[dict]) -> str:
    names: list[str] = []
    for s in sites:  # two datasets can map the same place under the same name
        if s["name"].casefold() not in {n.casefold() for n in names}:
            names.append(s["name"])
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _pct(x: float) -> str:
    if x < 0.001:
        return "less than 0.1%"
    return f"{100 * x:.1f}%" if x < 0.1 else f"{round(100 * x)}%"


def _hours(h: float) -> str:
    return f"{round(h):,} hours a year"


# -- shape checks (tests) -------------------------------------------------------------------------
def shape_errors(c: dict) -> list[str]:
    from .briefs import NUMBER_TOOLS
    errs = [f"missing {k}" for k in _PUBLIC_KEYS + ("candidates", "rules", "expert", "numbers") if k not in c]
    if errs:
        return errs
    if not _ID.match(c["id"]):
        errs.append(f"bad id {c['id']!r}")
    if set(c["slots"]) != set(SLOTS):
        errs.append(f"slots must be exactly {SLOTS}")
    for k, s in c["slots"].items():
        for f in ("question", "help", "good", "good_feedback", "weak_feedback"):
            if not s.get(f):
                errs.append(f"slot {k}: missing {f}")
    p = c["pings"]
    if not (1 <= p["budget"] < len(p["questions"])):
        errs.append("pings: budget must be at least 1 and below the number of questions")
    if len({q["id"] for q in p["questions"]}) != len(p["questions"]):
        errs.append("pings: duplicate question ids")
    for cand in c["candidates"]:
        if cand["site_id"].split(":", 1)[0] not in SHORTLIST_DATASETS:
            errs.append(f"candidate {cand['site_id']}: only EBSA, IMMA or KBA sites (no ISRA)")
    for sid in c["rules"].get("target_sites", []) + c["expert"]["site_ids"]:
        if sid.split(":", 1)[0] in EXCLUDED_DATASETS:
            errs.append(f"{sid}: ISRA sites never count in the game")
    ids = [n["id"] for n in c["numbers"]]
    if len(ids) != len(set(ids)):
        errs.append("duplicate number ids")
    for n in c["numbers"]:
        if n.get("tool") not in NUMBER_TOOLS:
            errs.append(f"number {n.get('id')}: tool must be one of {NUMBER_TOOLS}")
        for k in ("label", "args", "path", "value", "unit"):
            if k not in n:
                errs.append(f"number {n.get('id')}: missing {k}")
    specs = star_specs(c)
    if len(specs) != 3:
        errs.append("rules.stars: a case has exactly three stars")
    for st in specs:
        if st.get("kind") not in _STARS:
            errs.append(f"rules.stars: unknown kind {st.get('kind')!r}")
            continue
        for k in _STAR_PARAMS.get(st["kind"], ()):
            if k not in st:
                errs.append(f"rules.stars {st['kind']}: missing {k}")
    kinds = {st.get("kind") for st in specs}
    if "fishing_max" in kinds and c["rules"].get("place_fishing_number") not in ids:
        errs.append("rules.place_fishing_number names no number")
    if "sites" in kinds and not c["rules"].get("target_sites"):
        errs.append("rules.target_sites is empty")
    text = json.dumps([c["story"], c["goal"], c["pings"], c["expert"]["explanation"]])
    for ref in re.findall(r"\{num:([a-z0-9_]+)\}", text):
        if ref not in ids:
            errs.append(f"text cites unknown number {ref!r}")
    return errs
