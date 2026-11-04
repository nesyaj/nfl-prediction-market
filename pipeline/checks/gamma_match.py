"""Match Gamma game events to NFLverse games for a season. Also serves as the 2024 matching review.

Reads local bronze only (no API calls):
  - the latest NFLverse games.csv
  - the latest gamma_events run for the season (its _manifest.json and event pages)

Match rule (same as EDA 02): same home team, same away team, kickoff within 48 hours.

Report rows (data/local/reports/gamma_match_<season>_<timestamp>.csv):
  side=nflverse, one per NFLverse game:   matched | no_gamma_event
  side=gamma, one per unmatched Gamma game: preseason | unknown_team_code | no_nflverse_game | ambiguous | duplicate

Run from the repo root:
  python -m pipeline.checks.gamma_match --season 2025
"""

import argparse
import csv
import json
from collections import Counter
from datetime import datetime, timedelta, timezone

from pipeline.checks.coverage_2026 import latest, nflverse_kickoff_utc
from pipeline.common.gamma import moneyline_games
from pipeline.common.run_context import get_logger, new_run_id, utc_now
from pipeline.common.settings import REPO_ROOT
from pipeline.common.storage import LOCAL_ROOT as BRONZE_ROOT

LOCAL_DIR = REPO_ROOT / "data" / "local"
MATCH_WINDOW = timedelta(hours=48)
NO_KICKOFF_WINDOW = timedelta(hours=72)  # when Gamma has no kickoff, compare against the slug date


def load_nflverse_season(path, season):
    with open(path, newline="", encoding="utf-8") as f:
        return [{**r, "kickoff_utc": nflverse_kickoff_utc(r)} for r in csv.DictReader(f) if r["season"] == str(season)]


def load_latest_gamma_run(bronze_root, season):
    manifests = sorted(bronze_root.glob(
        f"Bronze/polymarket_gamma/events_keyset/season={season}/dt=*/run_id=gamma_events_*/_manifest.json"))
    if not manifests:
        raise FileNotFoundError(f"No gamma_events run for {season}. "
                                f"Run python -m pipeline.ingest.gamma_events --season {season} first.")
    path = manifests[-1]
    events = []
    for p in sorted(path.parent.glob("events_p*.json")):
        events.extend((json.loads(p.read_text()).get("response") or {}).get("events") or [])
    return json.loads(path.read_text()), events


def gamma_time(g):
    """(time to compare, window). Falls back to the slug date at noon UTC."""
    if g["kickoff_utc"]:
        return g["kickoff_utc"], MATCH_WINDOW
    d = datetime.strptime(g["slug_date"], "%Y-%m-%d").replace(hour=12, tzinfo=timezone.utc)
    return d, NO_KICKOFF_WINDOW


def match_season(nfl, gamma):
    """Return report rows. Pure function so it is easy to test."""
    nfl_codes = {r["home_team"] for r in nfl} | {r["away_team"] for r in nfl}
    first_kickoff = min((r["kickoff_utc"] for r in nfl if r["kickoff_utc"]), default=None)

    # Each Gamma game -> candidate NFLverse games
    cands = {}
    for g in gamma:
        t, window = gamma_time(g)
        # Unordered team pair: early 2024 Gamma events list home and away reversed
        # (in both teams[].ordering and the slug). NFLverse decides home/away (D-004).
        pair = {g["home"], g["away"]}
        cands[g["slug"]] = [r for r in nfl if {r["home_team"], r["away_team"]} == pair
                            and r["kickoff_utc"] and abs(r["kickoff_utc"] - t) <= window]

    # NFLverse game -> Gamma games that uniquely matched it
    by_game = {}
    for g in gamma:
        if len(cands[g["slug"]]) == 1:
            by_game.setdefault(cands[g["slug"]][0]["game_id"], []).append(g)

    rows = []
    for r in sorted(nfl, key=lambda x: (x["kickoff_utc"] is None, x["kickoff_utc"] or datetime.min.replace(tzinfo=timezone.utc))):
        hits = by_game.get(r["game_id"], [])
        g = hits[0] if hits else None
        rows.append({
            "side": "nflverse", "status": "matched" if g else "no_gamma_event",
            "game_id": r["game_id"], "game_type": r["game_type"], "week": r["week"],
            "away": r["away_team"], "home": r["home_team"],
            "nfl_kickoff_utc": r["kickoff_utc"].isoformat() if r["kickoff_utc"] else "",
            "slug": g["slug"] if g else "", "gamma_kickoff_utc": g["kickoff_utc"].isoformat() if g and g["kickoff_utc"] else "",
            "kickoff_diff_minutes": round((g["kickoff_utc"] - r["kickoff_utc"]).total_seconds() / 60, 1)
            if g and g["kickoff_utc"] and r["kickoff_utc"] else "",
            "played": bool(r.get("home_score")),
            "home_away_flipped": (g["home"] != r["home_team"]) if g else "",
            "reason": "",
        })

    for g in gamma:
        c = cands[g["slug"]]
        if len(c) == 1 and by_game[c[0]["game_id"]][0]["slug"] == g["slug"]:
            continue  # matched, already reported on the NFLverse side
        t, _ = gamma_time(g)
        if len(c) == 1:
            status, reason = "duplicate", f"second Gamma event for {c[0]['game_id']}"
        elif len(c) > 1:
            status, reason = "ambiguous", f"{len(c)} NFLverse candidates"
        elif first_kickoff and t < first_kickoff - timedelta(days=1):
            status, reason = "preseason", "before the first NFLverse game of the season"
        elif g["home"] not in nfl_codes or g["away"] not in nfl_codes:
            bad = sorted({g["home"], g["away"]} - nfl_codes)
            status, reason = "unknown_team_code", f"code(s) {bad} not used by NFLverse ({g['team_source']})"
        else:
            status, reason = "no_nflverse_game", "no NFLverse game with these teams within the window"
        rows.append({
            "side": "gamma", "status": status, "game_id": "", "game_type": "", "week": "",
            "away": g["away"], "home": g["home"], "nfl_kickoff_utc": "",
            "slug": g["slug"], "gamma_kickoff_utc": g["kickoff_utc"].isoformat() if g["kickoff_utc"] else "",
            "kickoff_diff_minutes": "", "played": "", "home_away_flipped": "", "reason": reason,
        })
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--season", type=int, nargs="+", required=True)
    args = parser.parse_args()

    run_id = new_run_id("gamma_match")
    log = get_logger(run_id, LOCAL_DIR / "logs")
    nfl_path = latest(BRONZE_ROOT.glob("Bronze/nflverse/schedules/season=all/dt=*/run_id=*/games.csv"))
    if nfl_path is None:
        raise FileNotFoundError("No NFLverse games.csv in data/bronze. Run python -m pipeline.ingest.nflverse first.")

    for season in args.season:
        manifest, events = load_latest_gamma_run(BRONZE_ROOT, season)
        nfl = load_nflverse_season(nfl_path, season)
        gamma = moneyline_games(events)
        rows = match_season(nfl, gamma)
        if not rows:
            log.warning(f"Season {season}: nothing to compare (no NFLverse games and no Gamma games)")
            continue

        out = LOCAL_DIR / "reports" / f"gamma_match_{season}_{utc_now():%Y%m%dT%H%M%SZ}.csv"
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)

        nfl_side = Counter(r["status"] for r in rows if r["side"] == "nflverse")
        played_missing = sum(1 for r in rows if r["side"] == "nflverse" and r["status"] == "no_gamma_event" and r["played"])
        gamma_side = Counter(r["status"] for r in rows if r["side"] == "gamma")
        big_diff = [r for r in rows if r["kickoff_diff_minutes"] != "" and abs(r["kickoff_diff_minutes"]) > 15]
        log.info(f"Season {season} (Gamma run {manifest['run_id']}, method {manifest['method']}): "
                 f"{len(nfl)} NFLverse games, {len(gamma)} Gamma games")
        log.info(f"  NFLverse side: {json.dumps(dict(nfl_side))} (played games with no Gamma event: {played_missing})")
        log.info(f"  Gamma side, unmatched: {json.dumps(dict(gamma_side)) if gamma_side else 'none'}")
        log.info(f"  Matched games with kickoff difference over 15 minutes: {len(big_diff)}")
        flipped = sum(1 for r in rows if r["home_away_flipped"] is True)
        log.info(f"  Matched games where Gamma has home/away reversed: {flipped}")
        for r in rows:
            if r["side"] == "gamma" and r["status"] != "preseason":
                log.info(f"    {r['status']}: {r['slug']} | {r['reason']}")
            elif r["side"] == "nflverse" and r["status"] == "no_gamma_event" and r["played"]:
                log.info(f"    no_gamma_event: {r['game_id']} {r['nfl_kickoff_utc'][:16]}")
        log.info(f"  Report: {out}")


if __name__ == "__main__":
    main()
