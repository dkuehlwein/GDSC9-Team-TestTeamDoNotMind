# Tiles (PMTiles v3)

Builds `release/tiles/{land,eez,units,wdpa-mpa,wdpa-oecm,mpatlas,ebsa,imma,kba,isra,overlap,gfw}.pmtiles`
(12 layers) as specified
in [contracts.md](../../docs/wiki/contracts.md#tiles): one file per layer, `source-layer` =
file name, zoom 0-10, EPSG:3857 MVT, gzip tiles. This page covers the tile builder itself; the
whole build, publish and deploy sequence is in
[release-runbook.md](../../docs/wiki/release-runbook.md).

## 1. Tools (once per machine, no Homebrew, no sudo)

tippecanoe 2.79.0 from source and go-pmtiles 1.31.2 (darwin arm64 release binary), both into
`solution/.build-cache/tools/bin` (gitignored, kept between sessions; `build_tiles.sh` looks there first):

```sh
T=$(git rev-parse --show-toplevel)/.build-cache/tools; mkdir -p $T/src $T/bin
git clone --depth 1 --branch 2.79.0 https://github.com/felt/tippecanoe.git $T/src/tippecanoe-2.79.0
make -C $T/src/tippecanoe-2.79.0 -j8
make -C $T/src/tippecanoe-2.79.0 install PREFIX=$T
curl -sL -o $T/pm.zip https://github.com/protomaps/go-pmtiles/releases/download/v1.31.2/go-pmtiles-1.31.2_Darwin_arm64.zip
unzip -o $T/pm.zip -d $T/pmtiles-1.31.2 && cp $T/pmtiles-1.31.2/pmtiles $T/bin/ && rm $T/pm.zip
$T/bin/tippecanoe --version   # tippecanoe v2.79.0
$T/bin/pmtiles version        # pmtiles 1.31.2
```

Needs only Xcode command line tools (clang, make) and libz/libsqlite3 from macOS. Python deps
are pinned in `requirements.txt` and run through uv (Python 3.12), separate from
`pipeline/pyproject.toml`.

## 2. Build

```sh
cd pipeline/tiles
./build_tiles.sh                                  # all 12 layers (9.3 min on M-series, 2026-12-12)
./build_tiles.sh --layers land,eez,units          # basemap only
./build_tiles.sh --layers wdpa-mpa,ebsa --strict  # fail instead of skipping missing inputs
./build_tiles.sh --input-dir $TMPDIR/gdsc-build/sample-curated   # test inputs
./build_tiles.sh --help
```

Inputs (defaults):

| Layer | Source |
|---|---|
| `land` | Natural Earth 1:10m admin-0 countries, downloaded to `$GDSC_BUILD_DIR/raw/` (default `.build-cache/gdsc-build/raw/`) if missing. `iso3` = `ADM0_A3`. |
| `eez` | `../resources/Datasets/EEZ/Intersect_EEZ_IHO_v5_20241010.shp`, 546 non-high-seas pieces dissolved per `EEZ_MRGID` into 282 features. |
| `units` | Same shapefile, 572 pieces. `unit_id` joined from `release/tables/units.parquet` on (eez_mrgid, iho_mrgid); fallback is the piece `MRGID` (identical today). |
| `wdpa-mpa`, `wdpa-oecm`, `mpatlas`, `ebsa`, `imma`, `kba`, `isra` | `solution/.build-cache/gdsc-build/curated/<dataset_id>.parquet` (curated contract; `kba` is already clipped to the sea). `ebsa`, `imma` and `kba` join `protected_share` / `is_gap` from `release/tables/sites.parquet` when it exists, else omits them. |
| `overlap` | `$GDSC_BUILD_DIR/faces-work/faces_geom.parquet` (rebuild after every faces change, ADR 0004). |
| `gfw` | `$GDSC_BUILD_DIR/gfw/pressure_cells.parquet` (`pipeline.build.pressure`). |

The script tolerates missing `layer_id` (derived from status / protection level), missing
`feature_id` (synthesised, with a warning), `iso3` as list or `;`-separated string (written
as a comma string), GeoParquet without geo metadata, non-4326 CRS and invalid polygons.
A missing curated file skips that layer unless `--strict`. Output is written to
`$GDSC_BUILD_DIR/tiles-work/` first and moved into `release/tiles/` when done.
A summary goes to `tiles-work/report.json`.

`make_sample_curated.py` writes a throwaway curated sample from the raw WDPA / MPAtlas / EBSA
files for testing before the real adapters run.

## v2 tiles

`./build_tiles.sh --v2` runs `build_tiles_v2.py` (reuses this builder's helpers; v1 outputs are
untouched) and writes `release/v2/tiles/{seamounts,vents,isa,isa-apei,meow-ppow,coral-reefs,ports,shipping}.pmtiles`
(gitignored) from `$GDSC_BUILD_DIR/v2/curated/<dataset_id>.parquet`; `isa` holds nodules, sulfides
and crusts (`layer_id`). `shipping` is 0.1° squares from `v2/grid/shipping_cells.parquet`
(`pipeline.v2.build.grid`, needs `SHIPPING=1`), class `lv` 0-4 = quintiles of AIS positions per sea
km² per year, merged and coarser at z0-2 like `gfw`; it skips itself when the cells are missing.
Max zoom follows `permissions.tiles` in `pipeline/v2/common.py` `LICENCES` (strictest dataset of a
tileset): `allowed` = z10 (shipping z7), anything else = z6 with polygons generalised to half a
z6 pixel, `n/a` = no tiles. Built names go to `release/v2/manifest.json` (`tiles`, `tiles_meta`),
which `/api/tiles.json` adds to the layer list. `--prepare-only` writes the GeoJSONL inputs without
tippecanoe (works on Windows); `--layers ports,vents` builds a subset. Measured 2026-12-11 (prep only,
Windows): 2.9 min, most of it generalising meow-ppow and coral-reefs.

### v2 tiles on a fresh machine

Download the raw data, curate and build as in
[release-runbook.md](../../docs/wiki/release-runbook.md) (`pipeline/download_v2_data.sh tiles`,
then `python -m pipeline.v2 adapters isa seamounts vents meow coral ports`, optionally `shipping`
+ `pipeline.v2.build.grid`, then `./build_tiles.sh --v2`).

## 3. Check

```sh
P=$(git rev-parse --show-toplevel)/.build-cache/tools/bin/pmtiles
$P show ../../release/tiles/eez.pmtiles                 # header, zooms, tile counts
$P show ../../release/tiles/eez.pmtiles --metadata      # fields, tilestats, strategies
python3 check_tiles.py ../../release/tiles/wdpa-mpa.pmtiles --max-zoom 5   # feature_ids per zoom
```

The build warns if tippecanoe reports any `dropped_*` strategy on an area layer.

## How small areas stay visible (frontend note)

Polygons smaller than a tile unit vanish at low zoom (6k of 17.7k WDPA sites at z0 without
this). Tippecanoe's `--coalesce-smallest-as-needed` only acts on oversize tiles, so the build
adds, for each small polygon, a **Point marker** (point on surface, same properties) in the
same source-layer, with a per-feature maxzoom ending where the polygon itself is at least
3 px wide. Draw `["==", ["geometry-type"], "Point"]` as circles and polygons as fills. WDPA
point-only sites are Points at every zoom. Point thinning is off (`--drop-rate=1`).

## Size tuning

Size is driven by the number of distinct coastline tiles at z9-z10, not by vertices.
Boundary layers use 1024-unit tiles (2 units per pixel on a 512 px tile). eez/units also use
`--simplification=10` below z10 and 4 at z10, with `--detect-shared-borders` so neighbouring
EEZs and units never gap. Measured on eez: default 75 MB, low detail 38 MB, final 34.7 MB.
