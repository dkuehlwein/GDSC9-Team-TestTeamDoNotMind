"""Protection over the years (pipeline/v2/build/progress.py, partner theme PT-2). Run from solution/:

    uv run --project pipeline pytest tests/pipeline/test_v2_progress.py -q

Two overlapping parks of different years inside a few 0.1 degree cells: the overlap counts once,
in the older park's year; a park with no year counts last; a cell's split follows its units.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from shapely.geometry import box

from pipeline.v2.build import progress as PR


def test_year_of():
    assert PR.year_of("1973") == 1973 and PR.year_of("2008-12") == 2008
    assert PR.year_of(None) == PR.NO_YEAR and PR.year_of("") == PR.NO_YEAR and PR.year_of("0") == PR.NO_YEAR
    assert PR.year_of(float("nan")) == PR.NO_YEAR


def _key(ix, iy):
    return iy * PR.NX + ix


def test_overlap_counts_once_in_the_older_year():
    # cell ix=1800 (lon 0..0.1), iy=900 (lat 0..0.1): park A (2010) covers the west half,
    # park B (2020) covers the middle half, so 1/4 of the cell is new in 2020.
    a = box(0.0, 0.0, 0.05, 0.1)
    b = box(0.025, 0.0, 0.075, 0.1)
    fr = PR.cell_year_fractions(np.array([a, b], dtype=object), np.array([2010, 2020], dtype="int32"), workers=1)
    cell = fr[fr.key == _key(1800, 900)].set_index("year").frac
    assert cell[2010] == pytest.approx(2 / 3, rel=1e-6)  # union area 0.075: 0.05 from 2010, 0.025 from 2020
    assert cell[2020] == pytest.approx(1 / 3, rel=1e-6)
    assert cell.sum() == pytest.approx(1.0)


def test_no_year_counts_last_and_single_year_cells_take_it_all():
    a = box(0.0, 0.0, 0.1, 0.1)          # whole cell, 2005
    c = box(0.0, 0.0, 0.1, 0.1)          # same cell, no year: adds nothing new
    d = box(0.2, 0.0, 0.3, 0.1)          # another cell, no year only
    fr = PR.cell_year_fractions(np.array([a, c, d], dtype=object),
                                np.array([2005, PR.NO_YEAR, PR.NO_YEAR], dtype="int32"), workers=1)
    one = fr[fr.key == _key(1800, 900)]
    assert list(one.year) == [2005] and one.frac.iloc[0] == pytest.approx(1.0)
    other = fr[fr.key == _key(1802, 900)]
    assert list(other.year) == [PR.NO_YEAR]


def test_allocate_splits_each_unit_by_the_cell_and_unmatched_area_has_no_year():
    fr = pd.DataFrame({"key": [_key(1800, 900)] * 2, "year": [2010, 2020], "frac": [0.75, 0.25]})
    gc = pd.DataFrame({"ix": [1800, 1800, 1800, 1801], "iy": [900, 900, 900, 900], "combo_id": [1, 1, 2, 1],
                       "unit_id": [7, 8, 7, 7], "area_km2": [80.0, 20.0, 50.0, 10.0]})
    out = PR.allocate(gc, {1}, fr).set_index(["unit_id", "year"]).area_km2
    assert out[(7, 2010)] == pytest.approx(60.0) and out[(7, 2020)] == pytest.approx(20.0)
    assert out[(8, 2010)] == pytest.approx(15.0) and out[(8, 2020)] == pytest.approx(5.0)
    assert out[(7, PR.NO_YEAR)] == pytest.approx(10.0)  # cell 1801 has protected area but no polygon
    assert out.sum() == pytest.approx(110.0)  # combo 2 (not protected) is left out
