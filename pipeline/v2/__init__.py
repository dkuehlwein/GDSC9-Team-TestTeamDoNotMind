"""v2 data ("Decode the Deep" context): our team's additional datasets.

Kept apart from the official v1 datasets on purpose (resources/V2_ADDITIONAL_DATASETS.md):

- adapters write to $GDSC_BUILD_DIR/v2/{curated,quarantine}, never to curated/, so the
  v1 faces/sites/pressure steps cannot pick them up;
- release outputs go to release/v2/ (datasets.json, caveats.json, metrics.json,
  quality/, tables/), so every v1 release file stays byte-identical;
- no composite score: every metric is its own column with its year, unit and source.

Run: `uv run --project pipeline python -m pipeline.v2 --help` (see pipeline/v2/__main__.py).
"""
