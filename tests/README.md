# Tests

Run from the repository root:

```bash
python -m pip install -r requirements.txt
python -m pytest
```

For the complete research test environment, install `requirements-analysis.txt`.
Tests cover ingest, Silver and Gold, graph extraction/loading/repeatability,
features, similarity, and notebook contracts. Some data-dependent tests skip
when local Bronze or validated extracts are absent; a passing offline suite does
not verify live RDS, Neo4j, or ECS access. CI installs `requirements.txt` and runs
pytest before building the dashboard image.

Module-specific test commands and live validation procedures are in the
corresponding pipeline READMEs. Notebooks must be committed without outputs.

Logging regression checks: `python -m pytest tests/test_quality_logging.py`.
These verify Silver rejection records (nulls, duplicates, and ranges), shared
run IDs and log locations, and preservation of Gold's text PASS/FAIL logging.
