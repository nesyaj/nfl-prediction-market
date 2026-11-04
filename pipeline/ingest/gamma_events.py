"""Pull every Polymarket NFL event for a season from Gamma to bronze.

Saves raw /events/keyset pages unchanged (every event, including props and futures,
with all embedded markets). Silver later keeps only game moneyline markets.

How events are found, per season:
  1. series: the Gamma series nfl-<season>, if it exists (open and closed events)
  2. tag:    fallback when there is no series: tag_slug=nfl with event start dates
             from Aug 1 of the season to Mar 1 of the next year (the EDA 02 method)

Outputs (one run, one season):
  Bronze/polymarket_gamma/series/season=<YYYY>/dt=<date>/run_id=<id>/series.json
  Bronze/polymarket_gamma/events_keyset/season=<YYYY>/dt=<date>/run_id=<id>/events_p<NNN>.json
  Bronze/polymarket_gamma/events_keyset/season=<YYYY>/dt=<date>/run_id=<id>/_manifest.json

Run from the repo root:
  python -m pipeline.ingest.gamma_events --season 2025
  python -m pipeline.ingest.gamma_events --season 2024 2025 2026
  python -m pipeline.ingest.gamma_events --season 2024 --method tag   # force the fallback
"""

import argparse
import json

from pipeline.common.gamma import find_series_id, moneyline_games, walk_events
from pipeline.common.http_client import HttpClient
from pipeline.common.run_context import get_logger, new_run_id, utc_now, utc_now_iso
from pipeline.common.settings import REPO_ROOT, load_settings
from pipeline.common.storage import BronzeStorage, bronze_key

LOCAL_DIR = REPO_ROOT / "data" / "local"


def pull_season(season, method, http, storage, gamma_url, run_id, dt, log):
    def key_prefix(endpoint):
        return ("Bronze", "polymarket_gamma", endpoint, season, dt, f"run_id={run_id}")

    series_slug = f"nfl-{season}"
    series_id = None
    if method in ("auto", "series"):
        series_id = find_series_id(http, storage, gamma_url, series_slug, key_prefix, run_id)
        if series_id is None and method == "series":
            raise RuntimeError(f"Series {series_slug} not found")

    if series_id:
        used = "series"
        filters = {"series_id": series_id, "closed": "any"}
    else:
        used = "tag"
        filters = {"tag_slug": "nfl", "start_date_min": f"{season}-08-01T00:00:00Z",
                   "start_date_max": f"{season + 1}-03-01T00:00:00Z"}
    log.info(f"Season {season}: listing events by {used} {json.dumps(filters)}")

    events, pages = walk_events(http, storage, gamma_url, filters, key_prefix, run_id)
    games = moneyline_games(events)
    summary = {
        "run_id": run_id, "season": season, "finished_utc": utc_now_iso(),
        "method": used, "series_slug": series_slug, "series_id": series_id, "filters": filters,
        "pages": pages, "events": len(events), "distinct_event_slugs": len({e.get("slug") for e in events}),
        "game_events_with_moneyline": len(games),
        "moneyline_closed": sum(g["closed"] for g in games),
        "teams_from_slug": sum(g["team_source"] == "slug" for g in games),
        "missing_kickoff": sum(g["kickoff_utc"] is None for g in games),
        "token_pairs_ok": sum(len(g["token_ids"]) == 2 for g in games),
    }
    storage.write_json(bronze_key(*key_prefix("events_keyset"), "_manifest.json"), summary)
    log.info(f"Season {season}: {summary['events']} events, {summary['game_events_with_moneyline']} games "
             f"with a moneyline market ({summary['moneyline_closed']} closed, {summary['pages']} pages)")
    if summary["token_pairs_ok"] != len(games):
        log.warning(f"Season {season}: {len(games) - summary['token_pairs_ok']} moneyline markets without 2 tokens")
    if summary["teams_from_slug"]:
        log.info(f"Season {season}: {summary['teams_from_slug']} games had no teams list; used slug codes")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--season", type=int, nargs="+", required=True)
    parser.add_argument("--method", choices=["auto", "series", "tag"], default="auto",
                        help="auto = series if it exists, else tag (default)")
    args = parser.parse_args()

    settings = load_settings()
    http_cfg = settings["http"]
    run_id = new_run_id("gamma_events")
    dt = utc_now().strftime("%Y-%m-%d")
    log = get_logger(run_id, LOCAL_DIR / "logs")
    http = HttpClient(http_cfg["max_requests_per_second"], http_cfg["timeout_seconds"], http_cfg["max_retries"], log)
    storage = BronzeStorage()
    gamma_url = settings["sources"]["polymarket_gamma"]["base_url"]
    log.info(f"Run started. Bronze storage: {storage.describe()}")

    for season in args.season:
        pull_season(season, args.method, http, storage, gamma_url, run_id, dt, log)
    log.info(f"Done. {http.request_count} requests. Next: python -m pipeline.checks.gamma_match --season "
             + " ".join(str(s) for s in args.season))


if __name__ == "__main__":
    main()
