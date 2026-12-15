"""v2 source adapters. One module per source folder in resources/ (see each SOURCE.md).

Spatial adapters return the same dict as the v1 adapters ({"results", "source_counts",
"datasets", "meta"}) and write through pipeline.adapters.common.write_dataset into the v2
folders. Tabular adapters (country context) return {"tables", "source_counts", "datasets",
"meta", "quality"} and write release/v2/tables/<dataset_id>_*.parquet themselves.
"""
