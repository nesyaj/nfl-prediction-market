"""Check the 2026 fine-price capture against the NFLverse schedule.

Reads local bronze only (no API calls):
  - the latest NFLverse games.csv (from pipeline.ingest.nflverse)
  - every prices_fine_2026 manifest (full runs and --slugs recaptures, combined),
    and the Gamma event pages saved by those runs

For every finished 2026 NFLverse game, reports one status:
  captured                  in Gamma and in the price capture
  in_gamma_not_captured     the capture run saw a Gamma event, but its filters skipped it (reason given)
  not_in_gamma              no Gamma event matched in that run's event list. Runs before 2026-11-04
                            listed closed events only, so a finished game Gamma had not closed is here
Also lists captured events that matched no NFLverse game.

Run from the repo root:
  python -m pipeline.checks.coverage_2026
Report: data/local/reports/coverage_2026_<timestamp>.csv
"""

import csv
import json
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from pipeline.common.run_context import get_logger, new_run_id, utc_now
from pipeline.common.settings import REPO_ROOT, load_settings
from pipeline.common.storage import LOCAL_ROOT as BRONZE_ROOT
from pipeline.ingest.prices_fine_2026 import GAME_SLUG, parse_utc

LOCAL_DIR = REPO_ROOT / "data" / "local"
EASTERN = ZoneInfo("America/New_York")
MATCH_WINDOW = timedelta(hours=48)  # EDA found Gamma kickoffs up to 5 hours off


def latest(paths):
    """Bronze paths sort by dt= then run_id= (which starts with a timestamp), so the last one is newest."""
    paths = sorted(paths)
    return paths[-1] if paths else None


def nflverse_kickoff_utc(row):
    """NFLverse gameday and gametime are US Eastern."""
    if not row.get("gameday"):
        return None
    local = datetime.strptime(f"{row['gameday']} {row.get('gametime') or '13:00'}", "%Y-%m-%d %H:%M")
    return local.replace(tzinfo=EASTERN).astimezone(ZoneInfo("UTC"))


def load_nflverse_2026(path):
    games = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["season"] == "2026":
                games.append({**r, "kickoff_utc": nflverse_kickoff_utc(r)})
    return games


def load_all_captures(bronze_root):
    """Combine every prices_fine_2026 run (full runs plus --slugs recaptures).

    Returns (run_ids, captured_slugs, latest_finished_utc, gamma_events).
    A slug counts as captured if any run got price points for it.
    Gamma events are deduplicated by slug, keeping the newest run's copy.
    """
    manifests = sorted(bronze_root.glob(
        "Bronze/polymarket_data/prices_history/season=2026/dt=*/run_id=*/_manifest.json"))
    if not manifests:
        raise FileNotFoundError("No prices_fine_2026 manifest in data/bronze. Run the capture first.")
    run_ids, captured, finished, events_by_slug = [], set(), [], {}
    for path in manifests:
        manifest = json.loads(path.read_text())
        run_ids.append(manifest["summary"]["run_id"])
        finished.append(parse_utc(manifest["summary"]["finished_utc"]))
        captured |= {r["slug"] for r in manifest["rows"] if r.get("points")}
        run_folder, dt_folder = path.parent.name, path.parent.parent.name
        for p in sorted(bronze_root.glob(
                f"Bronze/polymarket_gamma/events_keyset/season=2026/{dt_folder}/{run_folder}/events_p*.json")):
            for e in (json.loads(p.read_text()).get("response") or {}).get("events") or []:
                events_by_slug[e.get("slug", "")] = e
    return run_ids, captured, max(finished), list(events_by_slug.values())


def gamma_games(events):
    """One row per event that has a moneyline market, with home/away codes and kickoff."""
    rows = []
    for e in events:
        teams = e.get("teams") or []
        home = next((t.get("abbreviation", "").upper() for t in teams if t.get("ordering") == "home"), None)
        away = next((t.get("abbreviation", "").upper() for t in teams if t.get("ordering") == "away"), None)
        for m in e.get("markets") or []:
            if m.get("sportsMarketType") == "moneyline":
                rows.append({"slug": e.get("slug", ""), "home": home, "away": away,
                             "kickoff_utc": parse_utc(m.get("gameStartTime"))})
                break
    return rows


def skip_reason(g, cfg, now):
    """Why the capture's filters would have skipped this Gamma event."""
    if not GAME_SLUG.match(g["slug"]):
        return "slug does not match the game pattern"
    if g["kickoff_utc"] is None:
        return "no gameStartTime"
    if g["kickoff_utc"] < parse_utc(cfg["min_kickoff_utc"]):
        return "kickoff before min_kickoff_utc"
    if g["kickoff_utc"] > now - timedelta(hours=cfg["finished_after_hours"]):
        return "not finished at capture time"
    return "unknown (check manifest)"


def main():
    settings = load_settings()
    cfg = settings["prices_fine_2026"]
    run_id = new_run_id("coverage_2026")
    log = get_logger(run_id, LOCAL_DIR / "logs")

    nfl_path = latest(BRONZE_ROOT.glob("Bronze/nflverse/schedules/season=all/dt=*/run_id=*/games.csv"))
    if nfl_path is None:
        raise FileNotFoundError("No NFLverse games.csv in data/bronze. Run python -m pipeline.ingest.nflverse first.")
    run_ids, captured_slugs, capture_time, events = load_all_captures(BRONZE_ROOT)
    log.info(f"NFLverse file: {nfl_path}")
    log.info(f"Capture runs combined: {len(run_ids)} ({len(captured_slugs)} games with data, "
             f"{len(events)} distinct Gamma events)")

    # Finished games as of the latest capture, regular season onward (same rules as the capture)
    finished_by = capture_time - timedelta(hours=cfg["finished_after_hours"])
    min_kickoff = parse_utc(cfg["min_kickoff_utc"])
    nfl = [g for g in load_nflverse_2026(nfl_path)
           if g["kickoff_utc"] and min_kickoff <= g["kickoff_utc"] <= finished_by]
    gamma = gamma_games(events)

    report, matched_slugs = [], set()
    for g in sorted(nfl, key=lambda x: x["kickoff_utc"]):
        cands = [x for x in gamma if x["home"] == g["home_team"] and x["away"] == g["away_team"]
                 and x["kickoff_utc"] and abs(x["kickoff_utc"] - g["kickoff_utc"]) <= MATCH_WINDOW]
        hit = next((c for c in cands if c["slug"] in captured_slugs), cands[0] if cands else None)
        if hit is None:
            status, slug, reason = "not_in_gamma", None, "no Gamma event with these teams within 48h"
        elif hit["slug"] in captured_slugs:
            status, slug, reason = "captured", hit["slug"], ""
        else:
            status, slug, reason = "in_gamma_not_captured", hit["slug"], skip_reason(hit, cfg, capture_time)
        if slug:
            matched_slugs.add(slug)
        report.append({"game_id": g["game_id"], "week": g["week"], "game_type": g["game_type"],
                       "away_team": g["away_team"], "home_team": g["home_team"],
                       "kickoff_utc": g["kickoff_utc"].isoformat(), "status": status,
                       "slug": slug or "", "reason": reason})

    extra = sorted(captured_slugs - matched_slugs)
    for slug in extra:
        report.append({"game_id": "", "week": "", "game_type": "", "away_team": "", "home_team": "",
                       "kickoff_utc": "", "status": "captured_no_nflverse_match", "slug": slug,
                       "reason": "captured event matched no finished NFLverse game"})

    out = LOCAL_DIR / "reports" / f"coverage_2026_{utc_now():%Y%m%dT%H%M%SZ}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(report[0].keys()) if report else ["status"])
        writer.writeheader()
        writer.writerows(report)

    counts = {}
    for r in report:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    log.info(f"Finished NFLverse 2026 games (as of capture): {len(nfl)}")
    log.info(f"Status counts: {json.dumps(counts)}")
    for r in report:
        if r["status"] != "captured":
            log.info(f"  {r['status']}: week {r['week']} {r['away_team']} at {r['home_team']} "
                     f"{r['kickoff_utc'][:16]} {r['slug']} | {r['reason']}")
    log.info(f"Report: {out}")


if __name__ == "__main__":
    main()
