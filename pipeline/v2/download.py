"""Download the 12 raw v2 datasets into $GDSC_V2_RAW_DIR (default: ../resources/).

Usage:
  uv run --project pipeline python -m pipeline.v2 download tiles           # 7 spatial datasets for v2 tiles (~1.0 GiB)
  uv run --project pipeline python -m pipeline.v2 download tiles --no-shipping  # 6 datasets without the 480 MB shipping zip
  uv run --project pipeline python -m pipeline.v2 download all             # all 12 v2 datasets (~1.04 GiB)
  uv run --project pipeline python -m pipeline.v2 download isa seamounts   # specific datasets
  uv run --project pipeline python -m pipeline.v2 download --verify        # check existing files without downloading
  uv run --project pipeline python -m pipeline.v2 download --list          # show dataset status and sizes

Every dataset matches the exact folder, filename, and GPKG layer expected by
pipeline/v2/adapters/*.py. Downloads are atomic (.part -> rename) and idempotent:
existing valid files are skipped unless --force is passed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from pipeline.v2 import common as V

USER_AGENT = "gdsc2026-ocean-pipeline/2.0 (+https://github.com/dkuehlwein/GDSC9-Team-TestTeamDoNotMind)"
CHUNK_BYTES = 1 << 20  # 1 MiB
DEFAULT_TIMEOUT = 120
MAX_RETRIES = 4


@dataclass(frozen=True)
class HttpFile:
    """Direct HTTP(S) download into <dest>/<folder>/<filename>."""
    filename: str
    url: str
    sha256: str | None = None
    live: bool = False  # True when upstream regenerates the file (e.g. WDI bulk API)
    fallback_urls: tuple[str, ...] = ()


@dataclass(frozen=True)
class ArcGisLayer:
    """ArcGIS REST FeatureServer layer exported as EPSG:4326 GeoJSON or GeoPackage."""
    filename: str
    service_url: str  # .../FeatureServer/<layer_id>
    expected_features: int | None = None
    gpkg_layer: str | None = None  # None -> write RFC 7946 GeoJSON; str -> write GPKG layer
    batch_size: int = 200


@dataclass(frozen=True)
class ZenodoDeposit:
    """Zenodo record where files may be top-level or inside a ZIP archive."""
    record_id: str
    # local_filename -> (archive_suffix_or_name, sha256)
    files: dict[str, tuple[str, str | None]]


@dataclass(frozen=True)
class DatasetSpec:
    name: str
    folder: str
    title: str
    approx_mb: float
    for_tiles: bool
    http_files: tuple[HttpFile, ...] = ()
    arcgis_layers: tuple[ArcGisLayer, ...] = ()
    zenodo: ZenodoDeposit | None = None

    def expected_filenames(self) -> list[str]:
        names = [f.filename for f in self.http_files]
        names.extend(layer.filename for layer in self.arcgis_layers)
        if self.zenodo is not None:
            names.extend(self.zenodo.files.keys())
        return names


def _ohi_urls(rel_path: str) -> tuple[str, tuple[str, ...]]:
    base = "https://raw.githubusercontent.com/OHI-Science/ohi-global"
    return (f"{base}/draft/{rel_path}", (f"{base}/main/{rel_path}", f"{base}/master/{rel_path}"))


_OHI_SCORES_URL, _OHI_SCORES_FB = _ohi_urls("yearly_results/global2025/OHI_final_formatted_scores_2025-12-03.csv")
_OHI_LABELS_URL, _OHI_LABELS_FB = _ohi_urls("eez/layers/rgn_labels.csv")
_OHI_GLOBAL_URL, _OHI_GLOBAL_FB = _ohi_urls("eez/layers/rgn_global.csv")

DATASETS: dict[str, DatasetSpec] = {
    "isa": DatasetSpec(
        name="isa",
        folder="isa-deep-sea-mining",
        title="ISA Exploration Contracts & CCZ APEIs (GEOMAR)",
        approx_mb=5.6,
        for_tiles=True,
        arcgis_layers=(
            ArcGisLayer(
                "isa_polymetallic_nodules.geojson",
                "https://services3.arcgis.com/2LJ6Q6yCIIUOP8qx/arcgis/rest/services/PN_AllExplorationAreas_Feb22/FeatureServer/0",
                expected_features=72,
                batch_size=100,
            ),
            ArcGisLayer(
                "isa_polymetallic_sulfides_2024.geojson",
                "https://services3.arcgis.com/2LJ6Q6yCIIUOP8qx/arcgis/rest/services/PS_All_Licenses2024_2/FeatureServer/1",
                expected_features=7723,
                batch_size=500,
            ),
            ArcGisLayer(
                "isa_cobalt_crusts_2024.geojson",
                "https://services3.arcgis.com/2LJ6Q6yCIIUOP8qx/arcgis/rest/services/PC_AllLicenses2024/FeatureServer/1",
                expected_features=501,
                batch_size=250,
            ),
            ArcGisLayer(
                "isa_ccz_apei_2022.geojson",
                "https://services3.arcgis.com/2LJ6Q6yCIIUOP8qx/arcgis/rest/services/APEI_2022_Web/FeatureServer/5",
                expected_features=13,
                batch_size=50,
            ),
        ),
    ),
    "seamounts": DatasetSpec(
        name="seamounts",
        folder="seamounts-gsfm",
        title="Global Seafloor Geomorphic Features: Seamounts (Harris et al. 2014)",
        approx_mb=5.9,
        for_tiles=True,
        http_files=(
            HttpFile(
                "Seamounts.zip",
                "https://geo.abds.is/geonetwork/srv/api/records/5afb33aa-2b81-4260-adab-c53ebbc77211/attachments/Seamounts.zip",
                sha256="93ad749d52c64b7e941dc16b7cf34cb3b587e19c9e7cf339bc7699563f61abf3",
            ),
        ),
    ),
    "vents": DatasetSpec(
        name="vents",
        folder="hydrothermal-vents",
        title="InterRidge Hydrothermal Vent Fields v3.4 (PANGAEA)",
        approx_mb=0.9,
        for_tiles=True,
        http_files=(
            HttpFile(
                "vent_fields_all_20200325cleansorted.csv",
                "https://hs.pangaea.de/Maps/Vents/InterRidge_Beaulieu_2020/vent_fields_all_20200325cleansorted.csv",
                sha256="b175c92262b06986811eaab16aba4d66ef7b6cff98395db90235ac3b471531fa",
            ),
            HttpFile(
                "vent_fields_all_20200325cleansorted_column_header_definitions.csv",
                "https://hs.pangaea.de/Maps/Vents/InterRidge_Beaulieu_2020/vent_fields_all_20200325cleansorted_column_header_definitions.csv",
                sha256="4ad794a41d584f89a8e479d8b6dc9e3c865e12e4d464f7aadc930f7a8ec69d68",
            ),
        ),
    ),
    "meow": DatasetSpec(
        name="meow",
        folder="meow-ppow",
        title="Marine Ecoregions & Pelagic Provinces (MEOW+PPOW, UNEP-WCMC)",
        approx_mb=222.8,
        for_tiles=True,
        arcgis_layers=(
            ArcGisLayer(
                "WCMC036_MEOW_PPOW_2007_2012.gpkg",
                "https://data-gis.unep-wcmc.org/server/rest/services/Bio-geographicalRegions/WCMC036_MEOW_PPOW_2007_2012/FeatureServer/0",
                expected_features=269,
                gpkg_layer="meow_ppow",
                batch_size=5,
            ),
        ),
    ),
    "coral": DatasetSpec(
        name="coral",
        folder="coral-reefs",
        title="Warm-Water Coral Reefs v4.1 (UNEP-WCMC)",
        approx_mb=331.4,
        for_tiles=True,
        arcgis_layers=(
            ArcGisLayer(
                "WCMC008_CoralReef2021_Pt_v4_1.geojson",
                "https://data-gis.unep-wcmc.org/server/rest/services/HabitatsAndBiotopes/Global_Distribution_of_Coral_Reefs/FeatureServer/0",
                expected_features=925,
                batch_size=500,
            ),
            ArcGisLayer(
                "WCMC008_CoralReef2021_Py_v4_1.gpkg",
                "https://data-gis.unep-wcmc.org/server/rest/services/HabitatsAndBiotopes/Global_Distribution_of_Coral_Reefs/FeatureServer/1",
                expected_features=17504,
                gpkg_layer="coral_reefs_py",
                batch_size=200,
            ),
        ),
    ),
    "ports": DatasetSpec(
        name="ports",
        folder="world-port-index",
        title="NGA World Port Index Pub 150 (via HDX)",
        approx_mb=0.6,
        for_tiles=True,
        http_files=(
            HttpFile(
                "world_port_index.zip",
                "https://data.humdata.org/dataset/3f976f27-2566-4ea7-b29e-7fc6ebc90aab/resource/060abaf3-8c9f-4df4-b7e3-5335a15c6247/download/world_port_index.zip",
                sha256="45f677189f4cfaa0b1b1f219b9ff4c5d73ac0c66524f18acf78cd4756019b487",
            ),
        ),
    ),
    "shipping": DatasetSpec(
        name="shipping",
        folder="shipping-density",
        title="World Bank / IMF Commercial Shipping Traffic Density",
        approx_mb=480.4,
        for_tiles=True,
        http_files=(
            HttpFile(
                "shipdensity_commercial.zip",
                "https://datacatalogfiles.worldbank.org/ddh-published/0037580/5/DR0045405/shipdensity_commercial_.zip",
                sha256="0cfdce41d9934982bbc8f16bd92ce7545cc088839327cbaa9b0ed1469dda31e8",
            ),
        ),
    ),
    "wgi": DatasetSpec(
        name="wgi",
        folder="world-bank-wgi",
        title="World Bank Worldwide Governance Indicators (2026 release)",
        approx_mb=11.0,
        for_tiles=False,
        http_files=(
            HttpFile(
                "wgidataset_with_sourcedata-2026.xlsx",
                "https://www.worldbank.org/content/dam/sites/govindicators/doc/wgidataset_with_sourcedata-2026.xlsx",
                sha256="67c38d2e9253fb1a72ee302c3b7c47b2ba7b177a04673163796ca1666f506ecb",
            ),
        ),
    ),
    "iuu": DatasetSpec(
        name="iuu",
        folder="iuu-fishing-index",
        title="IUU Fishing Risk Index (2025 edition)",
        approx_mb=7.2,
        for_tiles=False,
        http_files=(
            HttpFile(
                "iuu_fishing_index_2025-data_and_disclaimer.zip",
                "https://www.iuufishingindex.net/downloads/iuu_fishing_index_2025-data_and_disclaimer.zip",
                sha256="fb12cc1933e531c73ff27ff6c47d2c218dee26ea4f67ed5c730e130ef7a33b7e",
            ),
            HttpFile(
                "methodology-2025.pdf",
                "https://www.iuufishingindex.net/downloads/methodology-2025.pdf",
                sha256="0ff150d46ef63300726c212e0d7a048545bb6f4d4ea007edd81a35d0d0f9fa3f",
            ),
        ),
    ),
    "darksar": DatasetSpec(
        name="darksar",
        folder="dark-fishing-sar-eez",
        title="AIS-Unmatched ('Dark') Fishing per EEZ (Zenodo 23488899)",
        approx_mb=1.4,
        for_tiles=False,
        zenodo=ZenodoDeposit(
            record_id="23488899",
            files={
                "eez_year_panel_2017_2025.csv": (
                    "eez_year_panel_2017_2025.csv",
                    "7840642685bacc0fea87dcb20b7e2569be190b58768477319249ad00f99c7a12",
                ),
                "country_longrun_analysis_dataset.csv": (
                    "country_longrun_analysis_dataset.csv",
                    "8011eb30672615fcc849d20c2fb77dc04f521b11ddb1e96f8c57498616c79bad",
                ),
                "DATA_DICTIONARY.csv": (
                    "DATA_DICTIONARY.csv",
                    "7dad8e83ed16baaa08df6fe942eb8fc5b2a353c2fc6db1bff8bdd778444d73a0",
                ),
                "UPSTREAM_README.md": (
                    "README.md",
                    "d691e610f57aca24ec95f2ba921f0480e99562df1f49be137fcd82912240f8fe",
                ),
            },
        ),
    ),
    "ohi": DatasetSpec(
        name="ohi",
        folder="ocean-health-index",
        title="Ocean Health Index Global 2025 Scores (OHI-Science)",
        approx_mb=18.9,
        for_tiles=False,
        http_files=(
            HttpFile(
                "OHI_final_formatted_scores_2025-12-03.csv",
                _OHI_SCORES_URL,
                sha256="88ab3a1ba190bf32ce1ac926c2e2b2639bc5212174d9f43387f35365d3cfdc8b",
                fallback_urls=_OHI_SCORES_FB,
            ),
            HttpFile(
                "rgn_labels.csv",
                _OHI_LABELS_URL,
                sha256="2c98fe6e999504d275a97ea7dede3051089bb5c7f09c783945b6a1b19fbdf053",
                fallback_urls=_OHI_LABELS_FB,
            ),
            HttpFile(
                "rgn_global.csv",
                _OHI_GLOBAL_URL,
                sha256="39a725a4aa9933fac8f0988ba07d2da2bcb5455ae8b16592cc3e555c7e320b00",
                fallback_urls=_OHI_GLOBAL_FB,
            ),
        ),
    ),
    "wdi": DatasetSpec(
        name="wdi",
        folder="world-bank-wdi-marine",
        title="World Bank WDI Maritime Economy (5 indicators)",
        approx_mb=0.4,
        for_tiles=False,
        http_files=(
            HttpFile(
                "wb_wdi_gdp_per_capita_usd_NY.GDP.PCAP.CD.zip",
                "https://api.worldbank.org/v2/en/indicator/NY.GDP.PCAP.CD?downloadformat=csv",
                live=True,
            ),
            HttpFile(
                "wb_wdi_capture_fisheries_mt_ER.FSH.CAPT.MT.zip",
                "https://api.worldbank.org/v2/en/indicator/ER.FSH.CAPT.MT?downloadformat=csv",
                live=True,
            ),
            HttpFile(
                "wb_wdi_aquaculture_production_mt_ER.FSH.AQUA.MT.zip",
                "https://api.worldbank.org/v2/en/indicator/ER.FSH.AQUA.MT?downloadformat=csv",
                live=True,
            ),
            HttpFile(
                "wb_wdi_marine_protected_areas_pct_ER.MRN.PTMR.ZS.zip",
                "https://api.worldbank.org/v2/en/indicator/ER.MRN.PTMR.ZS?downloadformat=csv",
                live=True,
            ),
            HttpFile(
                "wb_wdi_population_total_SP.POP.TOTL.zip",
                "https://api.worldbank.org/v2/en/indicator/SP.POP.TOTL?downloadformat=csv",
                live=True,
            ),
        ),
    ),
    "species": DatasetSpec(
        name="species",
        folder="obis-speciesgrids",
        title="OBIS + GBIF Gridded Marine Species (20261014 H3 res-7 snapshot)",
        approx_mb=1454.0,
        for_tiles=False,
        http_files=(
            HttpFile(
                "h3_7_20261014.parquet",
                "https://obis-products.s3.amazonaws.com/speciesgrids/20261014/h3_7/data.parquet",
            ),
        ),
    ),
}

TILE_DATASETS = [name for name, spec in DATASETS.items() if spec.for_tiles]
ALL_DATASETS = list(DATASETS)


def log(msg: str) -> None:
    print(f"[v2-dl {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(CHUNK_BYTES), b""):
            h.update(chunk)
    return h.hexdigest()


def check_zip(path: Path) -> bool:
    try:
        with zipfile.ZipFile(path) as z:
            return z.testzip() is None
    except zipfile.BadZipFile:
        return False


def _http_open(url: str, data: bytes | None = None, timeout: int = DEFAULT_TIMEOUT):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT})
    return urllib.request.urlopen(req, timeout=timeout)


def _with_retries(fn, label: str, retries: int = MAX_RETRIES):
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            return fn()
        except (urllib.error.URLError, TimeoutError, OSError) as err:
            last_err = err
            if isinstance(err, urllib.error.HTTPError) and err.code in (400, 401, 403, 404):
                raise
            wait = min(30, 2 ** attempt)
            log(f"  {label}: attempt {attempt}/{retries} failed ({err}); retrying in {wait}s")
            time.sleep(wait)
    assert last_err is not None
    raise last_err


def download_http_file(spec: HttpFile, dest: Path, force: bool = False) -> str:
    if dest.exists() and not force:
        if dest.suffix.lower() == ".zip" and not check_zip(dest):
            log(f"  {dest.name}: corrupt zip, re-downloading")
        elif spec.sha256 and not spec.live:
            got = sha256_file(dest)
            if got == spec.sha256:
                return "skipped"
            log(f"  {dest.name}: checksum mismatch (got {got[:12]}..., want {spec.sha256[:12]}...), re-downloading")
        elif dest.stat().st_size > 0:
            return "skipped"

    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    urls = (spec.url, *spec.fallback_urls)
    last_err: Exception | None = None
    for url in urls:
        try:
            def _fetch() -> int:
                total = 0
                with _http_open(url) as resp, part.open("wb") as out:
                    cl = resp.headers.get("Content-Length")
                    expected = int(cl) if cl and cl.isdigit() else None
                    t_last = time.time()
                    while True:
                        buf = resp.read(CHUNK_BYTES)
                        if not buf:
                            break
                        out.write(buf)
                        total += len(buf)
                        if expected and expected > 20 * CHUNK_BYTES and time.time() - t_last >= 5:
                            log(f"  {dest.name}: {total / 1e6:.1f} / {expected / 1e6:.1f} MB")
                            t_last = time.time()
                return total

            nbytes = _with_retries(_fetch, dest.name)
            if dest.suffix.lower() == ".zip" and not check_zip(part):
                part.unlink(missing_ok=True)
                raise ValueError(f"{dest.name}: downloaded ZIP failed integrity check")
            if spec.sha256 and not spec.live:
                got = sha256_file(part)
                if got != spec.sha256:
                    log(f"  {dest.name}: WARNING sha256 changed upstream (got {got[:16]}..., pinned {spec.sha256[:16]}...)")
            os.replace(part, dest)
            log(f"  {dest.name}: downloaded {nbytes / 1e6:.2f} MB")
            return "downloaded"
        except Exception as err:
            part.unlink(missing_ok=True)
            last_err = err
            if url != urls[-1]:
                log(f"  {dest.name}: {url} failed ({err}), trying fallback")
    assert last_err is not None
    raise last_err


def _arcgis_json(url: str, params: dict[str, str], use_post: bool = False) -> dict:
    qs = urllib.parse.urlencode(params)
    if use_post:
        full_url, body = url, qs.encode("utf-8")
    else:
        full_url, body = f"{url}?{qs}", None

    def _call() -> dict:
        with _http_open(full_url, data=body, timeout=180) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        if isinstance(payload, dict) and "error" in payload:
            raise OSError(f"ArcGIS error: {payload['error']}")
        return payload

    return _with_retries(_call, Path(url).name)


def download_arcgis_layer(layer: ArcGisLayer, dest: Path, force: bool = False) -> str:
    if dest.exists() and not force and dest.stat().st_size > 0:
        return "skipped"

    dest.parent.mkdir(parents=True, exist_ok=True)
    query_url = layer.service_url.rstrip("/") + "/query"
    id_info = _arcgis_json(query_url, {"where": "1=1", "returnIdsOnly": "true", "f": "json"})
    oids = sorted(id_info.get("objectIds") or [])
    if not oids:
        raise RuntimeError(f"{layer.filename}: server returned 0 objectIds from {layer.service_url}")
    log(f"  {layer.filename}: {len(oids)} features on server (batch {layer.batch_size})")

    all_features: list[dict] = []
    idx = 0
    batch = layer.batch_size
    while idx < len(oids):
        chunk = oids[idx : idx + batch]
        params = {
            "objectIds": ",".join(str(x) for x in chunk),
            "outFields": "*",
            "outSR": "4326",
            "f": "geojson",
        }
        try:
            fc = _arcgis_json(query_url, params, use_post=len(chunk) > 80)
        except Exception as err:
            if batch > 1:
                batch = max(1, batch // 2)
                log(f"  {layer.filename}: chunk failed ({err}), shrinking batch size to {batch}")
                continue
            raise
        feats = fc.get("features") or []
        all_features.extend(feats)
        idx += len(chunk)
        if len(oids) > batch and (idx % max(batch * 5, 500) < batch or idx == len(oids)):
            log(f"  {layer.filename}: {len(all_features)} / {len(oids)} features")

    if layer.expected_features is not None and len(all_features) != layer.expected_features:
        log(f"  {layer.filename}: WARNING got {len(all_features)} features (expected {layer.expected_features})")

    part = dest.with_name(dest.name + ".part")
    try:
        if layer.gpkg_layer is None:
            with part.open("w", encoding="utf-8") as f:
                json.dump({"type": "FeatureCollection", "features": all_features}, f)
            os.replace(part, dest)
        else:
            import pyogrio

            with tempfile.TemporaryDirectory() as td:
                tmp_json = Path(td) / "features.geojson"
                with tmp_json.open("w", encoding="utf-8") as f:
                    json.dump({"type": "FeatureCollection", "features": all_features}, f)
                gdf = pyogrio.read_dataframe(tmp_json)
                if gdf.crs is None:
                    gdf = gdf.set_crs("EPSG:4326")
                tmp_gpkg = Path(td) / dest.name
                pyogrio.write_dataframe(gdf, tmp_gpkg, layer=layer.gpkg_layer, driver="GPKG")
                shutil.move(str(tmp_gpkg), str(dest))
    finally:
        part.unlink(missing_ok=True)

    log(f"  {dest.name}: wrote {len(all_features)} features ({dest.stat().st_size / 1e6:.2f} MB)")
    return "downloaded"


def download_zenodo(deposit: ZenodoDeposit, folder: Path, force: bool = False) -> list[str]:
    needed = {}
    statuses: list[str] = []
    for local_name, (upstream_name, expected_sha) in deposit.files.items():
        p = folder / local_name
        if p.exists() and not force:
            if expected_sha is None or sha256_file(p) == expected_sha:
                statuses.append("skipped")
                continue
        needed[local_name] = (upstream_name, expected_sha)
    if not needed:
        return statuses

    folder.mkdir(parents=True, exist_ok=True)
    api_url = f"https://zenodo.org/api/records/{deposit.record_id}"

    def _get_meta() -> dict:
        with _http_open(api_url) as resp:
            return json.loads(resp.read().decode("utf-8"))

    meta = _with_retries(_get_meta, f"zenodo:{deposit.record_id}")
    zfiles = {f["key"]: f["links"]["self"] for f in meta.get("files", [])}

    # Try direct top-level files first; fall back to extracting from any .zip in the deposit.
    remaining: dict[str, tuple[str, str | None]] = {}
    for local_name, (upstream_name, expected_sha) in needed.items():
        if upstream_name in zfiles:
            statuses.append(download_http_file(HttpFile(local_name, zfiles[upstream_name], expected_sha),
                                               folder / local_name, force=True))
        else:
            remaining[local_name] = (upstream_name, expected_sha)

    if remaining:
        zip_keys = [k for k in zfiles if k.lower().endswith(".zip")]
        if not zip_keys:
            raise RuntimeError(f"Zenodo {deposit.record_id}: could not find {list(remaining)} in {list(zfiles)}")
        with tempfile.TemporaryDirectory() as td:
            zpath = Path(td) / zip_keys[0]
            download_http_file(HttpFile(zip_keys[0], zfiles[zip_keys[0]]), zpath, force=True)
            with zipfile.ZipFile(zpath) as zf:
                members = zf.namelist()
                for local_name, (upstream_name, expected_sha) in remaining.items():
                    matches = [m for m in members if Path(m).name == upstream_name and not m.endswith("/")]
                    if not matches:
                        raise RuntimeError(f"Zenodo {deposit.record_id} zip missing {upstream_name}")
                    dest = folder / local_name
                    part = dest.with_name(dest.name + ".part")
                    with zf.open(matches[0]) as src, part.open("wb") as out:
                        shutil.copyfileobj(src, out)
                    if expected_sha:
                        got = sha256_file(part)
                        if got != expected_sha:
                            log(f"  {local_name}: WARNING sha256 mismatch (got {got[:16]}..., pinned {expected_sha[:16]}...)")
                    os.replace(part, dest)
                    log(f"  {local_name}: extracted from {zip_keys[0]} ({dest.stat().st_size / 1e6:.2f} MB)")
                    statuses.append("downloaded")
    return statuses


def verify_dataset(spec: DatasetSpec, raw_root: Path) -> list[tuple[str, bool, str]]:
    """Return list of (relative_path, ok, detail) for every expected file in spec."""
    folder = raw_root / spec.folder
    out: list[tuple[str, bool, str]] = []

    for hf in spec.http_files:
        p = folder / hf.filename
        rel = f"{spec.folder}/{hf.filename}"
        if not p.exists():
            out.append((rel, False, "missing"))
        elif p.suffix.lower() == ".zip" and not check_zip(p):
            out.append((rel, False, "corrupt zip"))
        elif hf.sha256 and not hf.live:
            got = sha256_file(p)
            if got == hf.sha256:
                out.append((rel, True, f"ok ({p.stat().st_size / 1e6:.2f} MB, sha256 match)"))
            else:
                out.append((rel, True, f"ok ({p.stat().st_size / 1e6:.2f} MB, sha256 differs: {got[:12]}...)"))
        else:
            out.append((rel, p.stat().st_size > 0, f"ok ({p.stat().st_size / 1e6:.2f} MB)"))

    for layer in spec.arcgis_layers:
        p = folder / layer.filename
        rel = f"{spec.folder}/{layer.filename}"
        if not p.exists():
            out.append((rel, False, "missing"))
        elif p.stat().st_size == 0:
            out.append((rel, False, "empty"))
        else:
            detail = f"ok ({p.stat().st_size / 1e6:.2f} MB)"
            try:
                import pyogrio
                info = pyogrio.read_info(p, layer=layer.gpkg_layer)
                n = info.get("features")
                detail = f"ok ({p.stat().st_size / 1e6:.2f} MB, {n} features)"
                if layer.expected_features is not None and n != layer.expected_features:
                    detail += f" [expected {layer.expected_features}]"
            except Exception as err:
                out.append((rel, False, f"unreadable ({err})"))
                continue
            out.append((rel, True, detail))

    if spec.zenodo is not None:
        for local_name, (_, expected_sha) in spec.zenodo.files.items():
            p = folder / local_name
            rel = f"{spec.folder}/{local_name}"
            if not p.exists():
                out.append((rel, False, "missing"))
            elif expected_sha:
                got = sha256_file(p)
                if got == expected_sha:
                    out.append((rel, True, f"ok ({p.stat().st_size / 1e6:.2f} MB, sha256 match)"))
                else:
                    out.append((rel, True, f"ok ({p.stat().st_size / 1e6:.2f} MB, sha256 differs: {got[:12]}...)"))
            else:
                out.append((rel, p.stat().st_size > 0, f"ok ({p.stat().st_size / 1e6:.2f} MB)"))

    return out


def resolve_targets(targets: list[str], no_shipping: bool = False) -> list[str]:
    selected: list[str] = []
    for t in targets:
        if t == "all":
            selected.extend(ALL_DATASETS)
        elif t == "tiles":
            selected.extend(TILE_DATASETS)
        elif t in DATASETS:
            selected.append(t)
        else:
            raise ValueError(f"Unknown dataset target: {t}")
    ordered = list(dict.fromkeys(selected))
    if no_shipping:
        ordered = [n for n in ordered if n != "shipping"]
    return ordered


def download_dataset(spec: DatasetSpec, raw_root: Path, force: bool = False) -> dict[str, int]:
    folder = raw_root / spec.folder
    counts = {"downloaded": 0, "skipped": 0}
    log(f"[{spec.name}] {spec.title} (~{spec.approx_mb:.1f} MB) -> {folder}")
    for hf in spec.http_files:
        st = download_http_file(hf, folder / hf.filename, force=force)
        counts[st] += 1
    for layer in spec.arcgis_layers:
        st = download_arcgis_layer(layer, folder / layer.filename, force=force)
        counts[st] += 1
    if spec.zenodo is not None:
        for st in download_zenodo(spec.zenodo, folder, force=force):
            counts[st] += 1
    return counts


def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        prog="python -m pipeline.v2.download",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument(
        "targets",
        nargs="*",
        default=None,
        choices=["all", "tiles", *ALL_DATASETS],
        help="datasets to download: 'all' (default), 'tiles' (7 spatial datasets for map tiles), or dataset names",
    )
    ap.add_argument("--dest", type=Path, default=None, help="destination root (default: $GDSC_V2_RAW_DIR or ../resources)")
    ap.add_argument("--no-shipping", action="store_true", help="skip the 480 MB shipping-density ZIP")
    ap.add_argument("--force", action="store_true", help="re-download files even if they already exist")
    ap.add_argument("--verify", action="store_true", help="verify existing files without downloading")
    ap.add_argument("--list", action="store_true", help="list datasets, sizes, and local presence")
    return ap.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    raw_root = args.dest or V.raw_dir()
    targets = resolve_targets(args.targets or ["all"], no_shipping=args.no_shipping)

    if args.list:
        print(f"Destination: {raw_root}\n")
        print(f"{'Dataset':<12} {'Tiles':<6} {'~MB':>7}  {'Status':<10} Title")
        print("-" * 82)
        for name in targets:
            spec = DATASETS[name]
            folder = raw_root / spec.folder
            present = sum((folder / fn).exists() for fn in spec.expected_filenames())
            total = len(spec.expected_filenames())
            status = "present" if present == total else f"{present}/{total}"
            print(f"{name:<12} {'yes' if spec.for_tiles else 'no':<6} {spec.approx_mb:>7.1f}  {status:<10} {spec.title}")
        return 0

    if args.verify:
        print(f"Verifying v2 datasets in {raw_root}")
        all_ok = True
        for name in targets:
            for rel, ok, detail in verify_dataset(DATASETS[name], raw_root):
                mark = "OK  " if ok else "FAIL"
                print(f"  [{mark}] {rel}: {detail}")
                if not ok:
                    all_ok = False
        return 0 if all_ok else 1

    t0 = time.time()
    print(f"Downloading {len(targets)} v2 dataset(s) into {raw_root}")
    total_dl = total_skip = 0
    for name in targets:
        c = download_dataset(DATASETS[name], raw_root, force=args.force)
        total_dl += c["downloaded"]
        total_skip += c["skipped"]
    log(f"done in {time.time() - t0:.1f}s ({total_dl} downloaded, {total_skip} skipped)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
