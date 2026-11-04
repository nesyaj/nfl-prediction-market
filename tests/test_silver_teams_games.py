"""Offline tests for pipeline.silver.teams_games (no database).

Run from the repo root:  python -m pytest tests -q
"""

from collections import Counter
from datetime import datetime

import pipeline.silver.teams_games as tg

SEED = tg.read_csv(tg.SEED_DIR / "teams.csv")
EXTRA = tg.read_csv(tg.SEED_DIR / "team_aliases_extra.csv")
CODES = {r["team_code"] for r in SEED}


def nfl_row(**overrides):
    row = {"game_id": "2025_01_DAL_PHI", "season": "2025", "game_type": "REG", "week": "1",
           "gameday": "2025-09-04", "gametime": "20:20", "away_team": "DAL", "home_team": "PHI",
           "away_score": "20", "home_score": "24", "overtime": "0",
           "away_moneyline": "290", "home_moneyline": "-148"}
    row.update(overrides)
    return row


def test_seed_has_32_teams_in_8_divisions():
    teams = tg.build_teams(SEED)
    assert len(teams) == 32
    assert set(Counter(t["division"] for t in teams).values()) == {4}


def test_kickoff_converts_eastern_to_utc_across_daylight_saving():
    assert tg.kickoff_utc("2025-09-04", "20:20") == datetime(2025, 9, 5, 0, 20)   # EDT, UTC-4
    assert tg.kickoff_utc("2025-12-07", "13:00") == datetime(2025, 12, 7, 18, 0)  # EST, UTC-5
    assert tg.kickoff_utc("2025-09-04", "") is None


def test_aliases_cover_messy_gamma_labels():
    aliases, rejections = tg.build_aliases(SEED, EXTRA)
    lookup = {a["alias_normalized"]: a["team_code"] for a in aliases}
    assert rejections == []
    for label, code in [("Bears ", "CHI"), ("Sehawks", "SEA"), ("Bucs", "TB"), ("LAR", "LA"),
                        ("Rams", "LA"), ("San Francisco 49ers", "SF"), ("wsh", "WAS")]:
        assert lookup[tg.normalize_alias(label)] == code
    assert len(lookup) == len(aliases)  # UNIQUE(source, alias_normalized) holds


def test_alias_conflict_is_rejected():
    _, rejections = tg.build_aliases(SEED, EXTRA + [{"alias_raw": "Bears", "team_code": "GB", "note": ""}])
    assert [r["rule_code"] for r in rejections] == ["alias_conflict"]


def test_played_and_unplayed_games_load():
    games, rejections = tg.build_games(
        [nfl_row(), nfl_row(game_id="2026_12_KC_LV", season="2026", home_team="LV", away_team="KC",
                            home_score="", away_score="", overtime="", home_moneyline="", away_moneyline="")],
        [2025, 2026], CODES)
    assert rejections == []
    played, future = games
    assert (played["home_score"], played["away_score"], played["overtime"], played["home_moneyline"]) == (24, 20, False, -148)
    assert (future["home_score"], future["overtime"], future["home_moneyline"]) == (None, None, None)


def test_rules_send_bad_rows_to_rejections():
    rows = [
        nfl_row(),
        nfl_row(),                                                   # duplicate
        nfl_row(game_id="g_oak", home_team="OAK"),                   # team_unknown
        nfl_row(game_id="g_same", away_team="PHI"),                  # same_team
        nfl_row(game_id="g_score", away_score=""),                   # score_partial
        nfl_row(game_id="g_time", gametime=""),                      # kickoff_missing
        nfl_row(game_id="g_type", game_type="PRE"),                  # bad_value
        nfl_row(game_id="g_week", week="one"),                       # bad_value
        nfl_row(game_id="old", season="2019"),                       # out of scope: skipped, not rejected
    ]
    games, rejections = tg.build_games(rows, [2025], CODES)
    assert [g["game_id"] for g in games] == ["2025_01_DAL_PHI"]
    assert [r["rule_code"] for r in rejections] == [
        "duplicate", "team_unknown", "same_team", "score_partial", "kickoff_missing", "bad_value", "bad_value"]


def test_upsert_sql_updates_everything_but_the_key():
    sql = tg.upsert_sql("team", ["team_code", "team_name"], ["team_code"])
    assert sql.startswith("INSERT INTO team (team_code, team_name, run_id, loaded_at_utc) VALUES (%s, %s, %s, %s)")
    assert "team_name = new.team_name" in sql and "team_code = new.team_code" not in sql


class FakeCursor:
    def __init__(self, calls):
        self.calls = calls

    def executemany(self, sql, rows):
        self.calls.append((sql.split()[2], len(rows)))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeConn:
    def __init__(self):
        self.calls, self.committed = [], False

    def cursor(self):
        return FakeCursor(self.calls)

    def commit(self):
        self.committed = True


def test_load_writes_tables_in_fk_order_in_one_commit():
    teams = tg.build_teams(SEED)
    aliases, _ = tg.build_aliases(SEED, EXTRA)
    games, _ = tg.build_games([nfl_row()], [2025], CODES)
    rej = [tg.reject("game", "x", "same_team", "", {})]
    conn = FakeConn()
    tg.load(conn, "run_1", teams, aliases, games, rej)
    assert conn.calls == [("team", 32), ("team_alias", len(aliases)), ("game", 1), ("rejection_log", 1)]
    assert conn.committed
