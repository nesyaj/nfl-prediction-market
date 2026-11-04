"""Offline test for pipeline.ingest.prices_history (fake API pages, fake bronze inputs).

Run from the repo root:  python -m pytest tests -q
"""

import json
import sys

import pipeline.common.storage as storage_mod
import pipeline.ingest.prices_history as job
from tests.test_trades import FakeResponse, setup_bronze


def fake_get(self, url, params=None):
    self.request_count += 1
    assert params["interval"] == "max" and params["bucket_seconds"] in (43200, 10800)
    assert isinstance(params["token_id"], str) and len(params["token_id"]) == 77
    if params["bucket_seconds"] == 10800:          # 3-hour grain not kept for this season
        return FakeResponse({"data": [], "pagination": {"next_cursor": None}})
    if params.get("cursor") is None:
        return FakeResponse({"data": [{"timestamp": 0, "price": 0.5, "resolution_seconds": 43200},
                                      {"timestamp": 43200, "price": 0.52, "resolution_seconds": 43200}],
                             "pagination": {"next_cursor": "c2"}})
    return FakeResponse({"data": [{"timestamp": 86400, "price": 1, "resolution_seconds": 0}],
                         "pagination": {"next_cursor": None}})


def run(tmp_path, monkeypatch):
    monkeypatch.setattr(storage_mod, "LOCAL_ROOT", tmp_path)
    monkeypatch.setattr(job, "LOCAL_DIR", tmp_path / "local")
    monkeypatch.setattr(job.HttpClient, "get", fake_get)
    monkeypatch.setenv("BRONZE_STORAGE", "local")
    monkeypatch.setattr(sys, "argv", ["prices_history", "--season", "2025"])
    job.main()
    return [json.loads(p.read_text())["summary"] for p in sorted(tmp_path.rglob("prices_history_long/**/_manifest.json"))]


def test_pull_and_resume(tmp_path, monkeypatch):
    setup_bronze(tmp_path)
    [s] = run(tmp_path, monkeypatch)
    assert s["markets"] == 2 and s["complete"] == 2                  # preseason market excluded
    g12, g3 = s["by_grain"]["43200"], s["by_grain"]["10800"]   # JSON keys are strings
    assert g12["series"] == 4 and g12["points"] == 12 and g12["median_spacing_hours"] == 12.0
    assert g3["empty_series"] == 4
    # 2 markets x 2 tokens x (2 pages at 12h + 1 page at 3h)
    assert len(list(tmp_path.rglob("prices_history_long/**/*_p*.json"))) == 12

    # Second run skips both completed markets
    summaries = run(tmp_path, monkeypatch)
    assert sorted(x["markets"] for x in summaries) == [0, 2]
