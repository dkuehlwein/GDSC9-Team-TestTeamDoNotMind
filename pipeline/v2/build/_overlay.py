"""Overlay helpers for the v2 build steps: area of a geometry inside a set of polygons."""
from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
import shapely

from pipeline.build.faces import _polys, geodesic_km2


class Cover:
    """Union-on-demand of many polygons with an STRtree: km2 of a geometry inside them."""

    def __init__(self, geoms):
        self.geoms = np.asarray([g for g in geoms if g is not None and not g.is_empty], dtype=object)
        self.tree = shapely.STRtree(self.geoms) if len(self.geoms) else None

    @classmethod
    def from_files(cls, paths: list[Path]) -> "Cover":
        parts = [gpd.read_parquet(p).geometry.values for p in paths if Path(p).exists()]
        return cls(np.concatenate(parts) if parts else [])

    def inside(self, g):
        """The part of g inside the cover (polygonal) or None."""
        if self.tree is None or g is None or g.is_empty:
            return None
        idx = self.tree.query(g, predicate="intersects")
        if len(idx) == 0:
            return None
        return _polys(shapely.intersection(shapely.union_all(self.geoms[idx]), g))

    def km2(self, g) -> float:
        p = self.inside(g)
        return geodesic_km2(p) if p is not None else 0.0

    def contains_points(self, pts) -> np.ndarray:
        """For each point: inside (or on the edge of) any polygon of the cover."""
        out = np.zeros(len(pts), dtype=bool)
        if self.tree is None or len(pts) == 0:
            return out
        pi, _ = self.tree.query(np.asarray(pts, dtype=object), predicate="intersects")
        out[np.unique(pi)] = True
        return out


def units_index(curated_v1: Path):
    """(unit_id array, geometries, is_high_seas, STRtree) of the v1 atomic units."""
    u = gpd.read_parquet(curated_v1 / "eez.parquet", columns=["unit_id", "is_high_seas", "geometry"])
    g = u.geometry.values
    return u.unit_id.to_numpy("int64"), g, u.is_high_seas.to_numpy(bool), shapely.STRtree(g)
