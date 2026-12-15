# ISRA (Important Shark and Ray Areas), release 2026-12-05.1

**[Ours]** 2026-12-05. Source: `isra_all.zip` (challenge SharePoint), adapter
`pipeline/adapters/isra.py`. Numbers from `release/tables/sites.parquet` and `faces.parquet`.

## What we did with the data

| Item | Count |
|---|---|
| ISRAs in `isra_all.csv` | 989 |
| Polygons in `isra_all.shp` | 1,978 (992 named as ISRA, 986 "recommended buffer") |
| Recommended buffers | left out: they are not ISRAs |
| Kept (marine part, >= 0.01 km² and >= 5% at sea) | 968 |
| Out of scope (rivers and lakes, Region 13) | 21 |
| Vertices after 0.0001° (~11 m) simplification | 10.6 M -> 2.3 M |

Fixed defects (quality report `release/quality/isra.json`):

- 3 buffers carry the ISRA name instead of "recommended buffer" (the outer ring is the buffer).
- ISRA7OMN0415 holds two ISRA/buffer pairs, both named "Muscat ISRA"; ISRA7OMN0423 (Muscat in
  the CSV) has no polygon. By the CSV summaries the pair north of 22° N is Muscat (0423).
- 2 shapefile names differ from the CSV; the CSV name is used.
- 12 region labels have no "Region NN" prefix; mapped to the numbered label.
- Z coordinates dropped (989), 25 invalid rings repaired, 5 float-noise coordinates clamped.

The KBA rule (>= 1 km² at sea) would drop about 80 real marine ISRAs (small reef channels,
cleaning stations), so ISRA uses 0.01 km².

## Patterns

| Group | ISRAs | Gaps (< 0.1% protected) | Median protected share |
|---|---|---|---|
| All | 968 | 32% | 22% |
| Shallow (max depth <= 200 m) | 702 | 30% | 32% |
| Deep (max depth > 200 m) | 266 | 40% | 7% |
| Australian & SE Indian Ocean | 155 | 17% | 86% |
| European Atlantic | 124 | 16% | 42% |
| Central & South American Pacific | 68 | 12% | 15% |
| Asia | 123 | 42% | 7% |
| Western Indian Ocean | 125 | 40% | 7% |
| New Zealand & Pacific Islands | 180 | 46% | 10% |
| Polar Waters | 35 | 46% | 2% |
| High seas (ABNJ) | 27 | 33% | – |

- 41% of the ISRA sea area lies in no EBSA, IMMA or KBA: ISRA adds new important area.
  It shares 36% with EBSAs, 31% with IMMAs and 5% with KBAs.
- 20% of the ISRA sea area lies in an MPA or OECM.
- ISRAs are small: median 181 km² (EBSA 12,367, IMMA 17,527); 237 are under 10 km².
- Largest gaps: East Africa Coastal Current (787,000 km²), Costa Rica Thermal Dome (345,000),
  Chatham Rise (195,000), Plata Canyon System (107,000), North Brazil Shelf (103,000).
- Criteria: A (vulnerability) 846, C (life history, e.g. C1 reproductive areas) 912,
  B (range restricted) 182, D 64. Criterion D sites are gaps less often (19%).
- Most named species: scalloped hammerhead *Sphyrna lewini* (119 ISRAs), reef manta
  *Mobula alfredi* (109), grey reef shark *Carcharhinus amblyrhynchos* (101), whale shark
  *Rhincodon typus* (73), bull shark *Carcharhinus leucas* (73).

## Licence

The ISRA Data User Agreement (February 2026, in the zip) allows non-commercial research,
education and conservation use, and forbids showing ISRA spatial data, original or modified,
on any external website, web map, dashboard or API, even view-only. The challenge asks for ISRA
as a map layer. **[Official]** 2026-12-06 the organizers told us to add ISRA, so the
ISRA layer and tiles are published with the release. The `isra_no_public_map` caveat points
users to the official e-atlas. See [office-hours-check.md](office-hours-check.md) (2026-12-05).

**[Ours]** 2026-12-12: keep ISRA as a map layer for now; if the tool is
ever published outside the GDSC, ISRA comes off the map. `/data` shows its "On the map" answer as
"For this challenge only *" (`permissions.tiles = "gdsc_only"`, set by `ocean_core/v2.py`
`_v1_permissions` when the licence says the data may not be shown on external maps), with a
plain explanation (tooltip and the row's Details, since 2026-12-13), instead of a plain "Allowed" next to a licence that says otherwise.
