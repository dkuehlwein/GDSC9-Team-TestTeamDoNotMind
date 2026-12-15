"""Tests for the v2 raw dataset downloader (pipeline.v2.download)."""
from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path

import pyogrio
import pytest

from pipeline.v2 import __main__ as v2_cli
from pipeline.v2 import download as D


def test_every_v2_adapter_has_a_download_spec():
    assert set(D.DATASETS) == set(v2_cli.ADAPTERS)
    assert set(D.TILE_DATASETS) == {"isa", "seamounts", "vents", "meow", "coral", "ports", "shipping"}


def test_resolve_targets():
    assert D.resolve_targets(["all"]) == D.ALL_DATASETS
    assert D.resolve_targets(["tiles"]) == D.TILE_DATASETS
    assert "shipping" not in D.resolve_targets(["tiles"], no_shipping=True)
    assert D.resolve_targets(["isa", "seamounts", "isa"]) == ["isa", "seamounts"]


def test_download_http_file_skips_matching_sha_and_redownloads_corrupt(tmp_path: Path, monkeypatch):
    payload = b"hello v2 dataset"
    digest = hashlib.sha256(payload).hexdigest()
    calls = []

    class FakeResp(io.BytesIO):
        headers = {"Content-Length": str(len(payload))}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_open(url, data=None, timeout=120):
        calls.append(url)
        return FakeResp(payload)

    monkeypatch.setattr(D, "_http_open", fake_open)
    spec = D.HttpFile("sample.csv", "https://example.test/sample.csv", sha256=digest)
    dest = tmp_path / "sample.csv"

    assert D.download_http_file(spec, dest) == "downloaded"
    assert dest.read_bytes() == payload
    assert len(calls) == 1

    # Second run skips because SHA-256 matches
    assert D.download_http_file(spec, dest) == "skipped"
    assert len(calls) == 1

    # Corrupt file triggers re-download
    dest.write_bytes(b"corrupted")
    assert D.download_http_file(spec, dest) == "downloaded"
    assert dest.read_bytes() == payload
    assert len(calls) == 2


def test_download_arcgis_layer_geojson_and_gpkg(tmp_path: Path, monkeypatch):
    features = [
        {"type": "Feature", "properties": {"objectid": i, "name": f"Poly {i}"},
         "geometry": {"type": "Polygon", "coordinates": [[[i, 0], [i + 0.5, 0], [i + 0.5, 0.5], [i, 0.5], [i, 0]]]}}
        for i in (1, 2, 3)
    ]

    def fake_arcgis_json(url, params, use_post=False):
        if params.get("returnIdsOnly") == "true":
            return {"objectIdFieldName": "objectid", "objectIds": [1, 2, 3]}
        wanted = {int(x) for x in params["objectIds"].split(",")}
        return {"type": "FeatureCollection", "features": [f for f in features if f["properties"]["objectid"] in wanted]}

    monkeypatch.setattr(D, "_arcgis_json", fake_arcgis_json)

    # GeoJSON output
    gj_layer = D.ArcGisLayer("out.geojson", "https://example.test/FeatureServer/0", expected_features=3, batch_size=2)
    gj_dest = tmp_path / "out.geojson"
    assert D.download_arcgis_layer(gj_layer, gj_dest) == "downloaded"
    data = json.loads(gj_dest.read_text(encoding="utf-8"))
    assert len(data["features"]) == 3

    # GeoPackage output with named layer
    gpkg_layer = D.ArcGisLayer("out.gpkg", "https://example.test/FeatureServer/1",
                               expected_features=3, gpkg_layer="test_layer", batch_size=2)
    gpkg_dest = tmp_path / "out.gpkg"
    assert D.download_arcgis_layer(gpkg_layer, gpkg_dest) == "downloaded"
    info = pyogrio.read_info(gpkg_dest, layer="test_layer")
    assert info["features"] == 3


def test_download_zenodo_extracts_from_zip(tmp_path: Path, monkeypatch):
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr("pkg/data/panel.csv", "a,b\n1,2\n")
        zf.writestr("pkg/README.md", "# Readme\n")
    zip_bytes = zbuf.getvalue()

    class FakeResp(io.BytesIO):
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_open(url, data=None, timeout=120):
        if url.endswith("/api/records/999"):
            meta = {"files": [{"key": "deposit.zip", "links": {"self": "https://zenodo.org/files/deposit.zip"}}]}
            return FakeResp(json.dumps(meta).encode("utf-8"))
        return FakeResp(zip_bytes)

    monkeypatch.setattr(D, "_http_open", fake_open)
    dep = D.ZenodoDeposit(
        record_id="999",
        files={
            "panel.csv": ("panel.csv", hashlib.sha256(b"a,b\n1,2\n").hexdigest()),
            "UPSTREAM_README.md": ("README.md", hashlib.sha256(b"# Readme\n").hexdigest()),
        },
    )
    statuses = D.download_zenodo(dep, tmp_path)
    assert statuses == ["downloaded", "downloaded"]
    assert (tmp_path / "panel.csv").read_text(encoding="utf-8") == "a,b\n1,2\n"
    assert (tmp_path / "UPSTREAM_README.md").read_text(encoding="utf-8") == "# Readme\n"


def test_cli_list_and_verify_missing(tmp_path: Path, capsys):
    rc = v2_cli.main(["download", "tiles", "--dest", str(tmp_path), "--list"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "seamounts" in out and "0/1" in out

    rc_v = v2_cli.main(["download", "seamounts", "--dest", str(tmp_path), "--verify"])
    assert rc_v == 1
    assert "[FAIL] seamounts-gsfm/Seamounts.zip: missing" in capsys.readouterr().out
