"""Offline tests for pipeline.ingest.trades using fake bronze inputs and fake API pages.

Run from the repo root:  python -m pytest tests -q
"""

import csv
import io
import json
import sys

import pipeline.common.storage as storage_mod
import pipeline.ingest.trades as job

TOKENS = json.dumps(["1" * 77, "2" * 77])


class FakeResponse:
    def __init__(self, body, status=200):
        self._body, self.status_code = body, status
        self.headers = {}
        self.text = json.dumps(body)

    def json(self):
        return self._body


def event(slug, home, away, kickoff, volume):
    return {"id": slug, "slug": slug, "teams": [{"abbreviation": away.lower(), "ordering": "away"},
                                                {"abbreviation": home.lower(), "ordering": "home"}],
            "markets": [{"id": "m-" + slug, "slug": slug, "conditionId": "0x" + slug, "sportsMarketType": "moneyline",
                         "gameStartTime": kickoff, "outcomes": json.dumps([away, home]), "clobTokenIds": TOKENS,
                         "closed": True, "volumeNum": volume}]}


def setup_bronze(root):
    nfl = root / "Bronze/nflverse/schedules/season=all/dt=2026-11-04/run_id=n1"
    nfl.mkdir(parents=True)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["game_id", "season", "game_type", "week", "gameday", "gametime", "away_team", "home_team",
                "away_score", "home_score"])
    w.writerow(["2025_01_DAL_PHI", "2025", "REG", "1", "2025-09-04", "20:20", "DAL", "PHI", "20", "24"])
    w.writerow(["2025_01_KC_LAC", "2025", "REG", "1", "2025-09-05", "20:00", "KC", "LAC", "21", "27"])
    (nfl / "games.csv").write_text(buf.getvalue())

    g = root / "Bronze/polymarket_gamma/events_keyset/season=2025/dt=2026-11-04/run_id=gamma_events_x"
    g.mkdir(parents=True)
    events = [event("nfl-dal-phi-2025-09-04", "PHI", "DAL", "2025-09-05 00:20:00+00", 300),
              event("nfl-kc-lac-2025-09-05", "LAC", "KC", "2025-09-06 00:00:00+00", 100),
              event("nfl-car-ari-2025-08-09", "ARI", "CAR", "2025-08-09 23:00:00+00", 50)]   # preseason: skipped
    (g / "events_p000.json").write_text(json.dumps({"response": {"events": events}}))
    (g / "_manifest.json").write_text(json.dumps({"run_id": "gamma_events_x", "method": "series"}))


def trade(i, size, wallet="0xw1"):
    return {"transaction_hash": f"0xtx{i}", "token_id": "1" * 77, "proxy_wallet": wallet, "side": "BUY",
            "size": size, "price": 0.55, "timestamp": 1757030000 + i}


def make_fake_get(fail_slug=None):
    def fake_get(self, url, params=None):
        self.request_count += 1
        cond = params["condition"]
        assert params["taker_only"] == "true" and params["limit"] == 1000
        if fail_slug and fail_slug in cond:
            return FakeResponse({"error": "busy"}, status=503)
        if params.get("cursor") is None:     # page 1: 2 trades of 100 shares
            return FakeResponse({"data": [trade(1, 100), trade(2, 100, "0xw2")],
                                 "pagination": {"next_cursor": "c2", "has_more": True}})
        return FakeResponse({"data": [trade(3, 100)], "pagination": {"next_cursor": None, "has_more": False}})
    return fake_get


def run(tmp_path, monkeypatch, argv, fake_get):
    monkeypatch.setattr(storage_mod, "LOCAL_ROOT", tmp_path)
    monkeypatch.setattr(job, "LOCAL_DIR", tmp_path / "local")
    monkeypatch.setattr(job.HttpClient, "get", fake_get)
    monkeypatch.setenv("BRONZE_STORAGE", "local")
    monkeypatch.setattr(sys, "argv", ["trades", *argv])
    job.main()
    return [json.loads(p.read_text()) for p in sorted(tmp_path.rglob("trades/**/_manifest.json"))]


def test_pull_completeness_and_resume(tmp_path, monkeypatch):
    setup_bronze(tmp_path)

    # Run 1: the KC-LAC market fails, DAL-PHI completes
    [m1] = run(tmp_path, monkeypatch, ["--season", "2025"], make_fake_get(fail_slug="kc-lac"))
    s = m1["summary"]
    assert s["markets"] == 2 and s["complete"] == 1 and s["not_complete"] == ["nfl-kc-lac-2025-09-05"]
    dal = next(r for r in m1["markets"] if r["slug"] == "nfl-dal-phi-2025-09-04")
    assert dal["trades"] == 3 and dal["pages"] == 2 and dal["distinct_wallets"] == 2
    assert dal["shares_to_gamma_ratio"] == 1.0 and dal["composite_key_duplicates"] == 0

    # Run 2: same command; only the unfinished market is pulled
    manifests = run(tmp_path, monkeypatch, ["--season", "2025"], make_fake_get())
    m2 = next(m for m in manifests if m["summary"]["run_id"] != s["run_id"])
    assert [r["slug"] for r in m2["markets"]] == ["nfl-kc-lac-2025-09-05"]
    kc = m2["markets"][0]
    assert kc["status"] == "complete" and kc["shares_to_gamma_ratio"] == 3.0   # flagged: 300 shares vs Gamma 100
    assert m2["summary"]["markets_off_gamma_volume_by_more_than_1pct"] == ["nfl-kc-lac-2025-09-05"]

    # Raw pages are saved with the envelope; token ids stay strings
    page = json.loads(next(tmp_path.rglob("nfl-dal-phi-2025-09-04/p0000.json")).read_text())
    assert page["endpoint"] == "/v2/trades" and page["response"]["data"][0]["token_id"] == "1" * 77


def test_dry_run_pulls_nothing(tmp_path, monkeypatch):
    setup_bronze(tmp_path)

    def no_calls(self, url, params=None):
        raise AssertionError("dry run must not call the API")

    assert run(tmp_path, monkeypatch, ["--season", "2025", "--dry-run"], no_calls) == []
