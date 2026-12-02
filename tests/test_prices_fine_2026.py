"""Offline test for pipeline.ingest.prices_fine_2026 using fake API responses.

Run from the repo root:  python -m pytest tests/test_prices_fine_2026.py -q
"""

import json
import sys
from datetime import timedelta

import pipeline.ingest.storage as storage_mod
import pipeline.ingest.prices_fine_2026 as job
from pipeline.common.run_context import utc_now

TOKEN_A = "1" * 77   # 77-digit token ids, must survive as strings
TOKEN_B = "2" * 77


class FakeResponse:
    def __init__(self, body, status=200):
        self._body, self.status_code = body, status
        self.headers = {"x-trace-id": "test"}
        self.text = json.dumps(body)

    def json(self):
        return self._body


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def fake_events():
    now = utc_now()
    # Anchor the preseason game to the configured season cutoff, not to today.
    # A fixed offset from now (was now - 87 days) drifts past the cutoff and stops being excluded.
    min_kickoff = job.parse_utc(job.load_settings()["prices_fine_2026"]["min_kickoff_utc"])
    def event(slug, kickoff):
        return {"id": slug, "slug": slug, "markets": [
            {"id": "m-" + slug, "conditionId": "0xabc", "sportsMarketType": "moneyline",
             "gameStartTime": iso(kickoff), "acceptingOrdersTimestamp": iso(kickoff - timedelta(days=20)),
             "closedTime": iso(kickoff + timedelta(hours=4)),
             "outcomes": '["Bears", "Packers"]', "clobTokenIds": json.dumps([TOKEN_A, TOKEN_B])},
            {"id": "spread", "sportsMarketType": "spreads"}]}
    return [
        event("nfl-chi-gb-2026-09-13", now - timedelta(days=50)),
        event("nfl-dal-nyg-2026-10-25", now - timedelta(days=8)),
        event("nfl-car-ari-2026-08-07", min_kickoff - timedelta(days=25)),   # preseason: excluded by date
        event("nfl-sea-sf-2099-01-01", now + timedelta(days=3)),     # not finished: excluded
        {"id": "x", "slug": "nfl-2026-mvp", "markets": []},          # not a game: excluded
    ]


def fake_get(self, url, params=None):
    self.request_count += 1
    if url.endswith("/series"):
        return FakeResponse([{"id": "999"}])
    if url.endswith("/events/keyset"):
        if params.get("after_cursor") is None:
            return FakeResponse({"events": fake_events()[:3], "next_cursor": "c1"})
        return FakeResponse({"events": fake_events()[3:], "next_cursor": None})
    if url.endswith("/v2/prices-history"):
        # Two pages per window to exercise pagination
        if params.get("cursor") is None:
            return FakeResponse({"data": [{"timestamp": params["start"], "price": 0.6, "resolution_seconds": 300}],
                                 "pagination": {"next_cursor": "p2", "has_more": True}})
        return FakeResponse({"data": [{"timestamp": params["start"] + 300, "price": 0.61, "resolution_seconds": 300}],
                             "pagination": {"next_cursor": None, "has_more": False}})
    raise AssertionError(f"unexpected url {url}")


def test_full_run(tmp_path, monkeypatch):
    monkeypatch.setattr(storage_mod, "LOCAL_ROOT", tmp_path / "bronze")
    monkeypatch.setattr(job, "LOCAL_DIR", tmp_path / "local")
    monkeypatch.setattr(job.HttpClient, "get", fake_get)
    monkeypatch.setattr(sys, "argv", ["prices_fine_2026"])
    job.main()

    manifests = list((tmp_path / "bronze").rglob("_manifest.json"))
    assert len(manifests) == 1
    m = json.loads(manifests[0].read_text())
    assert m["summary"]["games"] == 2                      # preseason, future, non-game excluded
    assert {r["token_id"] for r in m["rows"]} == {TOKEN_A, TOKEN_B}
    assert all(r["status"] == "complete" and r["pages"] == 2 for r in m["rows"])

    # Every page is a bronze file with the envelope and the raw response
    page_files = [p for p in (tmp_path / "bronze").rglob("*_p00*.json") if "prices_history" in str(p)]
    assert len(page_files) == sum(r["pages"] for r in m["rows"])
    env = json.loads(page_files[0].read_text())
    assert {"run_id", "source", "endpoint", "params", "http_status", "extracted_at_utc", "response"} <= set(env)
    assert isinstance(env["params"]["token_id"], str) and len(env["params"]["token_id"]) == 77

    # The 5-min lookback (75 days) clips the old game's 20-day-open market; windows are at most 14 days
    for r in m["rows"]:
        span = job.parse_utc(r["window_end_utc"]) - job.parse_utc(r["window_start_utc"])
        assert span <= timedelta(days=14)


def test_bronze_is_not_overwritten(tmp_path, monkeypatch):
    monkeypatch.setattr(storage_mod, "LOCAL_ROOT", tmp_path)
    s = storage_mod.BronzeStorage("local")
    s.write_json("a/b.json", {"x": 1})
    try:
        s.write_json("a/b.json", {"x": 2})
        assert False, "expected FileExistsError"
    except FileExistsError:
        pass


def test_parse_utc_formats():
    assert job.parse_utc("2026-09-10 00:20:00+00").isoformat() == "2026-09-10T00:20:00+00:00"
    assert job.parse_utc("2026-09-10T00:20:00Z").isoformat() == "2026-09-10T00:20:00+00:00"
    assert job.parse_utc("2026-09-10T00:20:00.123Z").minute == 20
    assert job.parse_utc(None) is None
