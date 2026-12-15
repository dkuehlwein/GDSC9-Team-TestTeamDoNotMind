# 0014: One 0.1° sea grid for shipping density and distance to port

- Status: Accepted (merged to `main` 2026-12-12; built with `SHIPPING=1` in release 2026-12-13.1).
- Date: 2026-12-11
- Source: [Ours], from our review of the v2 dataset plan, agreed with 2026-12-11.

## Context

- The World Bank / IMF shipping density raster is ~0.005° (9.8 GB GeoTIFF per vessel type).
  We use the commercial-ships layer only, not "all vessels", so fishing vessels already in
  GFW (ADR 0006) are not counted twice.
- "Distance to the nearest port" needs a sea-only distance, not a straight line over land.
- GFW fishing effort already uses a 0.1° grid (lower-left corner, `ix = floor((lon+180)/0.1)`).
  The v1 plan mentioned H3; nothing is built on H3 yet.

## Decision

1. **0.1° grid, GFW convention**, not H3, for every gridded v2 value. Cells are keyed
   `(ix, iy)`; the sea share of a cell comes from the v1 units.
2. **Shipping** (`pipeline/v2/adapters/shipping.py`, only with `SHIPPING=1`): each raster
   pixel goes to the cell that holds its centre (longitudes wrap at ±180), summed and divided
   by the record length (6 years 2 months) to give AIS positions per year. Output per cell,
   then per face (`shipping_faces.parquet`) by the cell's sea-area spread, like ADR 0006.
3. **Distance to port** (`pipeline/v2/build/grid.py`): multi-source Dijkstra (scipy) over
   sea cells, 8 neighbours, geodesic edge lengths, wraps across the antimeridian; a diagonal
   step needs one sea side so paths don't cut across land corners. Ports (World Port Index)
   snap to the nearest sea cell within 3 cells; ports farther inland are counted in the
   quality report. Output `port_distance_faces.parquet` and `grid_meta.json`.

## Consequences

- Shipping, fishing and port distance line up cell for cell.
- 0.1° (about 11 km) is coarse for narrow straits; distances there are approximate.
- The shipping step needs the 9.8 GB raster on the laptop and runs only on request.

## How we check it still holds

- `tests/pipeline/test_v2.py`: pixel centres land in the right cell (incl. the wrap),
  the sea graph links across the antimeridian, port distance on the synthetic world.
