"""Offline tests for pipeline.ingest.nflverse and pipeline.checks.coverage_2026.

Run from the repo root:  python -m pytest tests -q
"""

import csv
import io
import json
import sys

import pipeline.checks.coverage_2026 as cov
import pipeline.common.storage as storage_mod
import pipeline.ingest.nflverse as nfl

HEADER = ["game_id", "season", "game_type", "week", "gameday", "gametime",
          "away_team", "home_team", "away_score", "home_score"]
ROWS = [
    ["2025_01_DAL_PHI", "2025", "REG", "1", "2025-09-04", "20:20", "DAL", "PHI", "20", "24"],
    ["2026_01_CHI_GB", "2026", "REG", "1", "2026-09-13", "13:00", "CHI", "GB", "17", "21"],   # captured
    ["2026_06_SEA_DEN", "2026", "REG", "6", "2026-10-15", "20:15", "SEA", "DEN", "24", "20"], # recaptured later
    ["2026_07_NYJ_BUF", "2026", "REG", "7", "2026-10-25", "13:00", "NYJ", "BUF", "", ""],     # skipped by filters
    ["2026_08_MIA_NE", "2026", "REG", "8", "2026-11-01", "13:00", "MIA", "NE", "", ""],       # not in Gamma
    ["2026_12_KC_LV", "2026", "REG", "12", "2026-11-29", "16:25", "KC", "LV", "", ""],        # future: ignored
]


def csv_bytes(rows=ROWS):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(HEADER)
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


class FakeDownload:
    status_code = 200
    url = "https://release-assets.example/games.csv"
    headers = {}

    def __init__(self, content):
        self.content = content


def test_nflverse_saves_exact_bytes(tmp_path, monkeypatch):
    data = csv_bytes()
    monkeypatch.setattr(storage_mod, "LOCAL_ROOT", tmp_path)
    monkeypatch.setattr(nfl, "LOCAL_DIR", tmp_path / "local")
    monkeypatch.setattr(nfl.HttpClient, "get", lambda self, url, params=None: FakeDownload(data))
    monkeypatch.setenv("BRONZE_STORAGE", "local")
    nfl.main()

    [saved] = tmp_path.rglob("games.csv")
    assert saved.read_bytes() == data                               # bronze is unchanged
    meta = json.loads((saved.parent / "_metadata.json").read_text())
    assert meta["rows"] == 6 and meta["rows_by_season"] == {"2025": 1, "2026": 5}
    assert meta["missing_required_columns"] == [] and meta["duplicate_game_ids"] == 0
    assert "season=all" in str(saved)


def gamma_event(slug, home, away, kickoff):
    return {"slug": slug, "teams": [{"abbreviation": away.lower(), "ordering": "away"},
                                     {"abbreviation": home.lower(), "ordering": "home"}],
            "markets": [{"sportsMarketType": "moneyline", "gameStartTime": kickoff}]}


def test_coverage_statuses(tmp_path, monkeypatch):
    run = "run_id=prices_fine_2026_20261104T002813Z_abc123"
    base = tmp_path / "Bronze"
    nfl_dir = base / "nflverse/schedules/season=all/dt=2026-11-04/run_id=x"
    nfl_dir.mkdir(parents=True)
    (nfl_dir / "games.csv").write_bytes(csv_bytes())

    prices = base / "polymarket_data/prices_history/season=2026/dt=2026-11-04" / run
    prices.mkdir(parents=True)
    (prices / "_manifest.json").write_text(json.dumps({
        "summary": {"run_id": run, "games": 2, "finished_utc": "2026-11-04T00:33:20+00:00"},
        "rows": [{"slug": "nfl-chi-gb-2026-09-13", "points": 10}, {"slug": "nfl-pit-cle-2026-08-20", "points": 5}]}))

    # A later --slugs recapture of one game; the check must combine it with the full run
    run2 = "run_id=prices_fine_2026_20261104T010000Z_def456"
    prices2 = base / "polymarket_data/prices_history/season=2026/dt=2026-11-04" / run2
    prices2.mkdir(parents=True)
    (prices2 / "_manifest.json").write_text(json.dumps({
        "summary": {"run_id": run2, "games": 1, "finished_utc": "2026-11-04T01:05:00+00:00"},
        "rows": [{"slug": "nfl-sea-den-2026-10-16", "points": 7}]}))
    gamma2 = base / "polymarket_gamma/events_keyset/season=2026/dt=2026-11-04" / run2
    gamma2.mkdir(parents=True)
    (gamma2 / "events_p000.json").write_text(json.dumps({"response": {"events": [
        gamma_event("nfl-sea-den-2026-10-16", "DEN", "SEA", "2026-10-16 00:15:00+00")]}}))

    gamma = base / "polymarket_gamma/events_keyset/season=2026/dt=2026-11-04" / run
    gamma.mkdir(parents=True)
    events = [gamma_event("nfl-chi-gb-2026-09-13", "GB", "CHI", "2026-09-13 17:00:00+00"),
              gamma_event("nfl-nyj-buf-2026-10-25-extra", "BUF", "NYJ", "2026-10-25 17:00:00+00"),
              gamma_event("nfl-pit-cle-2026-08-20", "CLE", "PIT", "2026-08-20 23:00:00+00")]
    (gamma / "events_p000.json").write_text(json.dumps({"response": {"events": events}}))

    monkeypatch.setattr(cov, "BRONZE_ROOT", tmp_path)
    monkeypatch.setattr(cov, "LOCAL_DIR", tmp_path / "local")
    monkeypatch.setattr(sys, "argv", ["coverage_2026"])
    cov.main()

    [report] = (tmp_path / "local" / "reports").glob("coverage_2026_*.csv")
    rows = {r["game_id"] or r["slug"]: r for r in csv.DictReader(open(report))}
    assert rows["2026_01_CHI_GB"]["status"] == "captured"
    assert rows["2026_06_SEA_DEN"]["status"] == "captured"     # from the second run
    assert rows["2026_08_MIA_NE"]["status"] == "not_in_gamma"
    assert rows["2026_07_NYJ_BUF"]["status"] == "in_gamma_not_captured"
    assert "slug" in rows["2026_07_NYJ_BUF"]["reason"]
    assert rows["nfl-pit-cle-2026-08-20"]["status"] == "captured_no_nflverse_match"
    assert "2026_12_KC_LV" not in rows and "2025_01_DAL_PHI" not in rows


def test_nflverse_kickoff_is_eastern():
    k = cov.nflverse_kickoff_utc({"gameday": "2026-09-10", "gametime": "20:20"})
    assert k.isoformat() == "2026-09-11T00:20:00+00:00"   # EDT is UTC-4
    k = cov.nflverse_kickoff_utc({"gameday": "2026-12-06", "gametime": "13:00"})
    assert k.hour == 18                                    # EST is UTC-5
