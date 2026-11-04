"""Load silver team, team_alias, and game.

Sources:
  team, team_alias  config/seeds/teams.csv and config/seeds/team_aliases_extra.csv
  game              latest NFLverse games.csv in local bronze (D-004, D-014, D-023)

The transform is plain Python and needs no database (use --dry-run). The load upserts
into MySQL, so rerunning after a new NFLverse pull updates scores for newly played games.

Rows that break a rule go to rejection_log instead of the table:
  team_unknown     home or away code is not in the team seed
  same_team        home and away are the same team
  score_partial    one score present without the other
  kickoff_missing  gameday or gametime blank or unparseable
  bad_value        season, week, game_type, score, or moneyline not valid
  duplicate        game_id seen twice in the file
  alias_conflict   one normalized alias points to two teams

Run from the repo root:
  python -m pipeline.silver.teams_games --dry-run
  python -m pipeline.silver.teams_games
"""

import argparse
import csv
from collections import Counter
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from pipeline.common.run_context import get_logger, new_run_id
from pipeline.common.settings import REPO_ROOT, load_settings
from pipeline.common.storage import LOCAL_ROOT

SEED_DIR = REPO_ROOT / "config" / "seeds"
LOG_DIR = REPO_ROOT / "data" / "local" / "logs"
NFLVERSE_GLOB = "Bronze/nflverse/schedules/season=all/dt=*/run_id=*/games.csv"
ALIAS_SOURCE = "polymarket_gamma"
GAME_TYPES = {"REG", "WC", "DIV", "CON", "SB"}
EASTERN = ZoneInfo("America/New_York")


# ---------- helpers ----------

def normalize_alias(text):
    """Lowercase, trim, single spaces. Gamma labels can have trailing spaces ("Bears ")."""
    return " ".join(str(text).split()).lower()


def kickoff_utc(gameday, gametime):
    """NFLverse gameday + gametime are US Eastern (D-014). Returns a naive UTC datetime, or None."""
    try:
        local = datetime.strptime(f"{gameday} {gametime}", "%Y-%m-%d %H:%M").replace(tzinfo=EASTERN)
    except (TypeError, ValueError):
        return None
    return local.astimezone(timezone.utc).replace(tzinfo=None)


def to_int(value):
    """'' -> None. '-148' or '-148.0' -> -148. Raises ValueError on anything else."""
    if value is None or str(value).strip() == "":
        return None
    return int(float(value))


def reject(target, key, rule, detail, raw):
    return {"target_table": target, "source_key": key, "rule_code": rule, "detail": detail, "raw_record": raw}


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def latest_nflverse_file():
    paths = sorted(LOCAL_ROOT.glob(NFLVERSE_GLOB))  # dt= then run_id= (timestamped), so last is newest
    if not paths:
        raise FileNotFoundError(f"No NFLverse file under {LOCAL_ROOT}. Run python -m pipeline.ingest.nflverse")
    return paths[-1]


# ---------- transforms (no database) ----------

def build_teams(seed_rows):
    return [{k: r[k].strip() for k in ("team_code", "team_name", "nickname", "conference", "division")}
            for r in seed_rows]


def build_aliases(seed_rows, extra_rows):
    """Every label Gamma may use for a team: code, Polymarket abbreviation, full name, nickname, extras."""
    candidates = []
    for r in seed_rows:
        for raw in (r["team_code"], r["pm_abbreviation"], r["team_name"], r["nickname"]):
            candidates.append((raw.strip(), r["team_code"].strip()))
    for r in extra_rows:
        candidates.append((r["alias_raw"].strip(), r["team_code"].strip()))

    aliases, rejections, seen = [], [], {}
    for raw, code in candidates:
        norm = normalize_alias(raw)
        if norm in seen:
            if seen[norm] != code:
                rejections.append(reject("team_alias", norm, "alias_conflict",
                                         f"'{raw}' maps to {seen[norm]} and {code}", {"alias_raw": raw, "team_code": code}))
            continue  # same alias for the same team (e.g. KC and kc): keep the first
        seen[norm] = code
        aliases.append({"source": ALIAS_SOURCE, "alias_raw": raw, "alias_normalized": norm, "team_code": code})
    return aliases, rejections


def build_games(nfl_rows, seasons, team_codes):
    """NFLverse rows for the given seasons -> (games, rejections). Unplayed games load with NULL scores."""
    games, rejections, seen = [], [], set()
    for r in nfl_rows:
        if str(r.get("season")) not in {str(s) for s in seasons}:
            continue
        gid = r.get("game_id")
        home, away = r.get("home_team"), r.get("away_team")

        if gid in seen:
            rejections.append(reject("game", gid, "duplicate", "game_id appears more than once", r))
            continue
        seen.add(gid)
        if home not in team_codes or away not in team_codes:
            rejections.append(reject("game", gid, "team_unknown", f"home={home} away={away}", r))
            continue
        if home == away:
            rejections.append(reject("game", gid, "same_team", f"home and away are both {home}", r))
            continue
        kick = kickoff_utc(r.get("gameday"), r.get("gametime"))
        if kick is None:
            rejections.append(reject("game", gid, "kickoff_missing",
                                     f"gameday={r.get('gameday')!r} gametime={r.get('gametime')!r}", r))
            continue
        try:
            home_score, away_score = to_int(r.get("home_score")), to_int(r.get("away_score"))
            overtime = to_int(r.get("overtime"))
            game = {
                "game_id": gid,
                "season": int(r["season"]),
                "game_type": r["game_type"],
                "week": int(r["week"]),
                "game_date_local": r["gameday"],
                "kickoff_utc": kick,
                "home_team_code": home,
                "away_team_code": away,
                "home_score": home_score,
                "away_score": away_score,
                "overtime": None if overtime is None else bool(overtime),
                "home_moneyline": to_int(r.get("home_moneyline")),
                "away_moneyline": to_int(r.get("away_moneyline")),
            }
        except (KeyError, ValueError) as e:
            rejections.append(reject("game", gid, "bad_value", str(e), r))
            continue
        if game["game_type"] not in GAME_TYPES:
            rejections.append(reject("game", gid, "bad_value", f"game_type={game['game_type']}", r))
            continue
        if (home_score is None) != (away_score is None):
            rejections.append(reject("game", gid, "score_partial",
                                     f"home_score={home_score} away_score={away_score}", r))
            continue
        games.append(game)
    return games, rejections


# ---------- load (MySQL) ----------

TEAM_COLS = ["team_code", "team_name", "nickname", "conference", "division"]
ALIAS_COLS = ["source", "alias_raw", "alias_normalized", "team_code"]
GAME_COLS = ["game_id", "season", "game_type", "week", "game_date_local", "kickoff_utc", "home_team_code",
             "away_team_code", "home_score", "away_score", "overtime", "home_moneyline", "away_moneyline"]


def upsert_sql(table, cols, key_cols):
    """INSERT ... ON DUPLICATE KEY UPDATE every non-key column (MySQL 8.0.19+ row alias syntax)."""
    all_cols = cols + ["run_id", "loaded_at_utc"]
    updates = ", ".join(f"{c} = new.{c}" for c in all_cols if c not in key_cols)
    return (f"INSERT INTO {table} ({', '.join(all_cols)}) VALUES ({', '.join(['%s'] * len(all_cols))}) "
            f"AS new ON DUPLICATE KEY UPDATE {updates}")


def load(conn, run_id, teams, aliases, games, rejections):
    from pipeline.common.db import insert_rejections, utc_naive

    now = utc_naive()
    with conn.cursor() as cur:
        for table, cols, keys, rows in [
            ("team", TEAM_COLS, ["team_code"], teams),
            ("team_alias", ALIAS_COLS, ["source", "alias_normalized"], aliases),
            ("game", GAME_COLS, ["game_id"], games),
        ]:
            cur.executemany(upsert_sql(table, cols, keys), [[row[c] for c in cols] + [run_id, now] for row in rows])
        insert_rejections(cur, run_id, rejections)
    conn.commit()  # one transaction: all three tables load, or none do


# ---------- main ----------

def main():
    parser = argparse.ArgumentParser(description="Load silver team, team_alias, and game")
    parser.add_argument("--dry-run", action="store_true", help="transform and report only; no database")
    args = parser.parse_args()

    settings = load_settings()
    run_id = new_run_id("silver_teams_games")
    log = get_logger(run_id, LOG_DIR)

    seed_rows = read_csv(SEED_DIR / "teams.csv")
    extra_rows = read_csv(SEED_DIR / "team_aliases_extra.csv")
    nfl_path = latest_nflverse_file()
    nfl_rows = read_csv(nfl_path)
    log.info(f"NFLverse file: {nfl_path.relative_to(LOCAL_ROOT)} ({len(nfl_rows)} rows, all seasons)")

    teams = build_teams(seed_rows)
    aliases, alias_rej = build_aliases(seed_rows, extra_rows)
    games, game_rej = build_games(nfl_rows, settings["seasons"], {t["team_code"] for t in teams})
    rejections = alias_rej + game_rej

    rows_read = len(teams) + len(aliases) + len(alias_rej) + len(games) + len(game_rej)
    rows_loaded = len(teams) + len(aliases) + len(games)
    log.info(f"team {len(teams)} | team_alias {len(aliases)} | game {len(games)} "
             f"({sum(g['home_score'] is not None for g in games)} played) | rejected {len(rejections)}")
    log.info(f"Games by season: {dict(sorted(Counter(g['season'] for g in games).items()))}")
    if rejections:
        log.warning(f"Rejections by rule: {dict(Counter(r['rule_code'] for r in rejections))}")

    if args.dry_run:
        log.info("Dry run: nothing written to the database.")
        return

    from pipeline.common.db import connect, finish_run, start_run

    conn = connect()
    params = {"source_file": str(nfl_path.relative_to(LOCAL_ROOT)), "seasons": settings["seasons"]}
    start_run(conn, run_id, "silver.teams_games", params)
    try:
        load(conn, run_id, teams, aliases, games, rejections)
    except Exception:
        conn.rollback()
        finish_run(conn, run_id, "failed", rows_read, 0, len(rejections))
        log.exception("Load failed and was rolled back.")
        raise
    finish_run(conn, run_id, "success", rows_read, rows_loaded, len(rejections))
    log.info("Load complete.")
    conn.close()


if __name__ == "__main__":
    main()
