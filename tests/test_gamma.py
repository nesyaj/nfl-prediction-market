"""Offline tests for pipeline.common.gamma, pipeline.ingest.gamma_events, and pipeline.checks.gamma_match.

Run from the repo root:  python -m pytest tests -q
"""

import json
import sys
from datetime import datetime, timezone

import pipeline.common.storage as storage_mod
import pipeline.ingest.gamma_events as job
from pipeline.checks.gamma_match import match_season
from pipeline.common.gamma import moneyline_games

TOKENS = json.dumps(["1" * 77, "2" * 77])


class FakeResponse:
    def __init__(self, body, status=200):
        self._body, self.status_code = body, status
        self.headers = {}
        self.text = json.dumps(body)

    def json(self):
        return self._body


def game_event(slug, home, away, kickoff, with_type=True, with_teams=True):
    market = {"id": "m-" + slug, "slug": slug, "conditionId": "0x" + slug, "gameStartTime": kickoff,
              "outcomes": json.dumps([away, home]), "clobTokenIds": TOKENS, "closed": True, "volumeNum": 1000}
    if with_type:
        market["sportsMarketType"] = "moneyline"
    e = {"id": slug, "slug": slug, "markets": [market, {"id": "x", "slug": slug + "-spread",
                                                         "sportsMarketType": "spreads", "outcomes": "[]"}]}
    if with_teams:
        e["teams"] = [{"abbreviation": away.lower(), "ordering": "away"},
                      {"abbreviation": home.lower(), "ordering": "home"}]
    return e


def test_moneyline_games_fallbacks():
    events = [
        game_event("nfl-dal-phi-2025-09-04", "PHI", "DAL", "2025-09-05 00:20:00+00"),
        game_event("nfl-kc-bal-2024-09-05", "BAL", "KC", None, with_type=False, with_teams=False),  # 2024 style
        {"id": "p", "slug": "nfl-dal-phi-2025-09-04-player-props", "markets": []},
    ]
    games = moneyline_games(events)
    assert [g["slug"] for g in games] == ["nfl-dal-phi-2025-09-04", "nfl-kc-bal-2024-09-05"]
    old = games[1]
    assert (old["away"], old["home"], old["team_source"]) == ("KC", "BAL", "slug")  # slug is away-home
    assert old["kickoff_utc"] is None and old["token_ids"][0] == "1" * 77


def run_job(tmp_path, monkeypatch, fake_get, argv):
    monkeypatch.setattr(storage_mod, "LOCAL_ROOT", tmp_path)
    monkeypatch.setattr(job, "LOCAL_DIR", tmp_path / "local")
    monkeypatch.setattr(job.HttpClient, "get", fake_get)
    monkeypatch.setenv("BRONZE_STORAGE", "local")
    monkeypatch.setattr(sys, "argv", argv)
    job.main()
    return [json.loads(p.read_text()) for p in sorted(tmp_path.rglob("events_keyset/**/_manifest.json"))]


def test_series_path(tmp_path, monkeypatch):
    seen = []

    def fake_get(self, url, params=None):
        seen.append((url, dict(params or {})))
        if url.endswith("/series"):
            return FakeResponse([{"id": 10187}])
        if params.get("after_cursor") is None:
            return FakeResponse({"events": [game_event("nfl-dal-phi-2025-09-04", "PHI", "DAL", "2025-09-05 00:20:00+00")],
                                 "next_cursor": "c1"})
        return FakeResponse({"events": [game_event("nfl-kc-lac-2025-09-05", "LAC", "KC", "2025-09-06 00:00:00+00")],
                             "next_cursor": None})

    [m] = run_job(tmp_path, monkeypatch, fake_get, ["gamma_events", "--season", "2025"])
    assert m["method"] == "series" and m["series_id"] == "10187"
    assert m["pages"] == 2 and m["game_events_with_moneyline"] == 2 and m["token_pairs_ok"] == 2
    event_calls = [p for u, p in seen if u.endswith("/events/keyset")]
    assert all(p["series_id"] == "10187" and p["closed"] == "any" for p in event_calls)
    assert len(list(tmp_path.rglob("season=2025/**/events_p*.json"))) == 2


def test_tag_fallback_when_no_series(tmp_path, monkeypatch):
    seen = []

    def fake_get(self, url, params=None):
        seen.append((url, dict(params or {})))
        if url.endswith("/series"):
            return FakeResponse([])
        return FakeResponse({"events": [game_event("nfl-kc-bal-2024-09-05", "BAL", "KC", None, False, False)],
                             "next_cursor": None})

    [m] = run_job(tmp_path, monkeypatch, fake_get, ["gamma_events", "--season", "2024"])
    assert m["method"] == "tag" and m["teams_from_slug"] == 1 and m["missing_kickoff"] == 1
    [(_, p)] = [x for x in seen if x[0].endswith("/events/keyset")]
    assert p["tag_slug"] == "nfl" and p["start_date_min"].startswith("2024-08-01")


def nfl_row(game_id, home, away, kickoff, score="21"):
    return {"game_id": game_id, "game_type": "REG", "week": "1", "home_team": home, "away_team": away,
            "home_score": score, "kickoff_utc": datetime.fromisoformat(kickoff).replace(tzinfo=timezone.utc)}


def test_match_statuses():
    nfl = [nfl_row("2024_01_BAL_KC", "KC", "BAL", "2024-09-06T00:20:00"),
           nfl_row("2024_01_GB_PHI", "PHI", "GB", "2024-09-07T00:15:00"),
           nfl_row("2024_01_NYJ_SF", "SF", "NYJ", "2024-09-10T00:15:00", score="")]   # no Gamma event, unplayed
    gamma = moneyline_games([
        game_event("nfl-bal-kc-2024-09-05", "KC", "BAL", "2024-09-06 00:20:00+00"),        # matched
        game_event("nfl-bal-kc-2024-09-05b", "KC", "BAL", "2024-09-06 00:20:00+00"),       # not a game slug: ignored
        game_event("nfl-phi-gb-2024-09-06", "PHI", "GB", None, with_teams=False),           # reversed, slug date only
        game_event("nfl-car-ari-2024-08-10", "ARI", "CAR", "2024-08-10 23:00:00+00"),      # preseason
        game_event("nfl-xxx-dal-2024-09-08", "DAL", "XXX", "2024-09-08 17:00:00+00"),      # unknown code
    ])
    rows = match_season(nfl, gamma)
    status = {(r["side"], r["game_id"] or r["slug"]): r["status"] for r in rows}
    assert status[("nflverse", "2024_01_BAL_KC")] == "matched"
    assert status[("nflverse", "2024_01_GB_PHI")] == "matched"
    assert status[("nflverse", "2024_01_NYJ_SF")] == "no_gamma_event"
    assert status[("gamma", "nfl-car-ari-2024-08-10")] == "preseason"
    assert status[("gamma", "nfl-xxx-dal-2024-09-08")] == "unknown_team_code"
    flipped = {r["game_id"]: r["home_away_flipped"] for r in rows if r["side"] == "nflverse"}
    assert flipped["2024_01_GB_PHI"] is True and flipped["2024_01_BAL_KC"] is False


def test_team_code_aliases():
    [g] = moneyline_games([game_event("nfl-wsh-lar-2024-10-06", "LAR", "WSH", None, with_teams=False)])
    assert (g["away"], g["home"]) == ("WAS", "LA")
