# 0016: Disputed waters are left out of country figures by default

- Status: Accepted (2026-12-12)
- Date: 2026-12-12
- Source: [Official] WWF office hours 2026-11-12 17:00 ("exclude disputed areas from country
  statistics until there is a clear convention", [recap](../sources/office-hours-2026.md));
  gap 1 of [office-hours-check.md](../office-hours-check.md). [Ours] for the rule below.

## Context

- Marine Regions marks 45 EEZ x IHO pieces "Overlapping claim ..." (about 4.27 M km²). Each
  lists every claimant as a sovereign, so each counted fully for every claimant.
- Measured on release 2026-12-08.1: Argentina showed 47.8% protected, 10.2% without the
  UK-administered South Georgia and Falklands claims (the South Georgia MPA was credited to
  Argentina). Marshall Islands 17.1% vs 0.3% (US-held Wake Island). Madagascar 4.0% vs 1.4%,
  USA 26.3% vs 23.9%, Japan 12.3% vs 13.2%. World and regional figures count each piece once
  and do not change.
- The whole EEZ of Taiwan, Ukraine (Crimea) and Western Sahara is made of claim pieces.
- Joint regimes (agreed shared management, e.g. Torres Strait) are not disputes.

## Decision

1. A piece is disputed when its EEZ name starts with "Overlapping claim" (`ocean_core.places.is_disputed`).
2. Country and territory places leave disputed pieces out by default (`place_units`), in every
   API, MCP tool, the chat and both UIs. `include_disputed=true` (REST, MCP `get_indicators`,
   `compare_places`, `get_gaps`, `get_overlap`; v1 URL `disp=1`, "Include disputed waters"
   switch) counts them for every claimant.
3. If every piece of a place is disputed, the place keeps them (never an empty country) with the
   caveat `disputed_only_waters`.
4. Results name what was left out: `scope.disputed_excluded` and the caveat `disputed_excluded`;
   included ones: `disputed_included`. `joint_zones_included` now means joint regimes only.
5. Seas, regions, the high seas, the world and a single EEZ piece are not filtered: selecting
   the claim piece itself still gives its figures.

## Consequences

- Country numbers change for about 20 countries; the /play case *The park far away* now says
  the Marshall Islands have 0.3% protected (was 17.1%, all of it Wake Island).
- v1 shows one more switch, only for a country with disputed waters.

## Check

`tests/backend/test_disputed.py` (rule, all-disputed fallback, Argentina on the committed
release, API parameter), `tests/frontend/office-hours-2026-12-12.spec.ts` (switch and URL).
