"""Pull every taker trade for each NFL game moneyline market in a season (D-020).

Which markets: the latest gamma_events run for the season, keeping only games matched
to NFLverse (so no preseason, D-022) whose NFLverse kickoff is at least 6 hours ago.

For each market, walks /v2/trades?condition=<id>&taker_only=true&limit=1000 to the end
and saves every page unchanged. When a market finishes, a small _market.json records
the result, including a completeness check: summed trade shares vs Gamma volumeNum
(EDA 02 found them exactly equal).

Resuming: markets with a complete _market.json from any earlier run are skipped, so
an interrupted run can simply be started again. Use --no-skip to pull everything.

Outputs (one run, one season):
  Bronze/polymarket_data/trades/season=<YYYY>/dt=<date>/run_id=<id>/<slug>/p<NNNN>.json
  Bronze/polymarket_data/trades/season=<YYYY>/dt=<date>/run_id=<id>/<slug>/_market.json
  Bronze/polymarket_data/trades/season=<YYYY>/dt=<date>/run_id=<id>/_manifest.json

Run from the repo root:
  python -m pipeline.ingest.trades --season 2025 --dry-run        # list markets, pull nothing
  python -m pipeline.ingest.trades --season 2025 --limit-markets 3
  python -m pipeline.ingest.trades --season 2025
"""

import argparse
import json
import time
from datetime import timedelta

from pipeline.checks.coverage_2026 import latest
from pipeline.checks.gamma_match import load_latest_gamma_run, load_nflverse_season, match_season
from pipeline.common.gamma import moneyline_games, parse_utc
from pipeline.common.http_client import HttpClient
from pipeline.common.run_context import get_logger, new_run_id, utc_now, utc_now_iso
from pipeline.common.settings import REPO_ROOT, load_settings
from pipeline.ingest.storage import BronzeStorage, bronze_key, envelope
import pipeline.ingest.storage as storage_mod

LOCAL_DIR = REPO_ROOT / "data" / "local"
PAGE_SIZE = 1000
MAX_PAGES_PER_MARKET = 5000       # safety stop at 5M trades; the biggest 2025 market is far below this
FINISHED_AFTER_HOURS = 6
TRADE_KEY = ("transaction_hash", "token_id", "proxy_wallet", "side", "size", "price", "timestamp")  # D-020


def select_markets(season, log):
    """Gamma moneyline markets matched to an NFLverse game that kicked off at least 6 hours ago."""
    root = storage_mod.LOCAL_ROOT
    nfl_path = latest(root.glob("Bronze/nflverse/schedules/season=all/dt=*/run_id=*/games.csv"))
    if nfl_path is None:
        raise FileNotFoundError("No NFLverse games.csv in data/bronze. Run python -m pipeline.ingest.nflverse first.")
    gamma_manifest, events = load_latest_gamma_run(root, season)
    games = {g["slug"]: g for g in moneyline_games(events)}
    rows = match_season(load_nflverse_season(nfl_path, season), list(games.values()))

    cutoff = utc_now() - timedelta(hours=FINISHED_AFTER_HOURS)
    markets = []
    for r in rows:
        if r["side"] != "nflverse" or r["status"] != "matched":
            continue
        kickoff = parse_utc(r["nfl_kickoff_utc"])
        if kickoff is None or kickoff > cutoff:
            continue
        g = games[r["slug"]]
        markets.append({**g, "game_id": r["game_id"], "nfl_kickoff_utc": kickoff})
    markets.sort(key=lambda m: m["nfl_kickoff_utc"])
    log.info(f"Season {season}: {len(markets)} finished, matched moneyline markets "
             f"(Gamma run {gamma_manifest['run_id']}, NFLverse {nfl_path.parent.name})")
    return markets


def completed_slugs(season):
    """Slugs with a complete _market.json from any earlier run (local bronze only)."""
    done = set()
    for p in storage_mod.LOCAL_ROOT.glob(f"Bronze/polymarket_data/trades/season={season}/dt=*/run_id=*/*/_market.json"):
        try:
            m = json.loads(p.read_text())
        except ValueError:
            continue
        if m.get("status") == "complete":
            done.add(m["slug"])
    return done


def pull_market(http, storage, data_url, run_id, season, dt, market):
    """Walk all trade pages for one market. Returns the _market.json summary."""
    url = f"{data_url}/v2/trades"
    base = {"condition": market["condition_id"], "taker_only": "true", "limit": PAGE_SIZE}
    started = time.time()
    pages, trades, shares, wallets, keys = 0, 0, 0.0, set(), set()
    first_ts = last_ts = None
    duplicates = 0
    cursor, status, http_status = None, None, None
    while True:
        params = dict(base, cursor=cursor) if cursor else dict(base)  # re-send identical filters every page
        resp = http.get(url, params)
        storage.write_json(
            bronze_key("Bronze", "polymarket_data", "trades", season, dt, f"run_id={run_id}",
                       market["slug"], f"p{pages:04d}.json"),
            envelope(run_id, "polymarket_data", "/v2/trades", url, params, resp, utc_now_iso()))
        http_status = resp.status_code if resp is not None else None
        if resp is None or resp.status_code != 200:
            status = "http_error"
            break
        body = resp.json()
        rows = body.get("data") or []
        pages += 1
        for t in rows:
            trades += 1
            shares += float(t.get("size") or 0)
            wallets.add(t.get("proxy_wallet"))
            k = tuple(str(t.get(f)) for f in TRADE_KEY)
            duplicates += k in keys
            keys.add(k)
            ts = t.get("timestamp")
            if ts is not None:
                first_ts = ts if first_ts is None else min(first_ts, ts)
                last_ts = ts if last_ts is None else max(last_ts, ts)
        cursor = (body.get("pagination") or {}).get("next_cursor")
        if not cursor:
            status = "complete"
            break
        if pages >= MAX_PAGES_PER_MARKET:
            status = "page_cap"
            break

    gamma_volume = float(market["volume_shares"]) if market.get("volume_shares") not in (None, "") else None
    ratio = round(shares / gamma_volume, 4) if gamma_volume else None
    return {
        "run_id": run_id, "season": season, "slug": market["slug"], "game_id": market["game_id"],
        "event_id": market["event_id"], "market_id": market["market_id"], "condition_id": market["condition_id"],
        "nfl_kickoff_utc": market["nfl_kickoff_utc"].isoformat(),
        "status": status, "last_http_status": http_status, "pages": pages, "trades": trades,
        "distinct_wallets": len(wallets), "composite_key_duplicates": duplicates,
        "shares_sum": round(shares, 6), "gamma_volume_shares": gamma_volume, "shares_to_gamma_ratio": ratio,
        "first_trade_ts": first_ts, "last_trade_ts": last_ts,
        "elapsed_seconds": round(time.time() - started, 1), "finished_utc": utc_now_iso(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--season", type=int, required=True)
    parser.add_argument("--dry-run", action="store_true", help="list markets to pull, pull nothing")
    parser.add_argument("--limit-markets", type=int, help="only the N oldest markets still to do (for testing)")
    parser.add_argument("--slugs", nargs="*", help="only these event slugs")
    parser.add_argument("--no-skip", action="store_true", help="pull markets even if an earlier run completed them")
    args = parser.parse_args()

    settings = load_settings()
    http_cfg = settings["http"]
    run_id = new_run_id(f"trades_{args.season}")
    dt = utc_now().strftime("%Y-%m-%d")
    log = get_logger(run_id, LOCAL_DIR / "logs")
    storage = BronzeStorage()
    log.info(f"Run started. Bronze storage: {storage.describe()}")

    markets = select_markets(args.season, log)
    if args.slugs:
        markets = [m for m in markets if m["slug"] in set(args.slugs)]
    if not args.no_skip:
        done = completed_slugs(args.season)
        before = len(markets)
        markets = [m for m in markets if m["slug"] not in done]
        if before != len(markets):
            log.info(f"Skipping {before - len(markets)} markets already complete in earlier runs")
    if args.limit_markets:
        markets = markets[:args.limit_markets]
    log.info(f"Markets to pull: {len(markets)}")

    if args.dry_run:
        for m in markets:
            log.info(f"  {m['slug']}  {m['game_id']}  Gamma volume {float(m['volume_shares'] or 0):,.0f} shares")
        log.info("Dry run: nothing pulled.")
        return

    http = HttpClient(http_cfg["max_requests_per_second"], http_cfg["timeout_seconds"], http_cfg["max_retries"], log)
    data_url = settings["sources"]["polymarket_data"]["base_url"]
    progress_path = LOCAL_DIR / "manifests" / f"{run_id}.jsonl"
    progress_path.parent.mkdir(parents=True, exist_ok=True)
    results, started = [], time.time()
    with open(progress_path, "w") as pf:
        for i, m in enumerate(markets, start=1):
            r = pull_market(http, storage, data_url, run_id, args.season, dt, m)
            storage.write_json(bronze_key("Bronze", "polymarket_data", "trades", args.season, dt,
                                          f"run_id={run_id}", m["slug"], "_market.json"), r)
            results.append(r)
            pf.write(json.dumps(r) + "\n")
            pf.flush()
            flag = "" if r["status"] == "complete" else f"  <-- {r['status']}"
            if r["shares_to_gamma_ratio"] is not None and abs(r["shares_to_gamma_ratio"] - 1) > 0.01:
                flag += f"  <-- shares/Gamma volume {r['shares_to_gamma_ratio']}"
            total = sum(x["trades"] for x in results)
            log.info(f"  {i}/{len(markets)} {m['slug']}: {r['trades']:,} trades, {r['pages']} pages, "
                     f"{r['elapsed_seconds']}s (total {total:,}, {(time.time() - started) / 60:.1f} min){flag}")

    complete = [r for r in results if r["status"] == "complete"]
    off_ratio = [r["slug"] for r in complete
                 if r["shares_to_gamma_ratio"] is not None and abs(r["shares_to_gamma_ratio"] - 1) > 0.01]
    summary = {
        "run_id": run_id, "season": args.season, "finished_utc": utc_now_iso(),
        "markets": len(results), "complete": len(complete),
        "not_complete": [r["slug"] for r in results if r["status"] != "complete"],
        "trades": sum(r["trades"] for r in results), "requests": http.request_count,
        "composite_key_duplicates": sum(r["composite_key_duplicates"] for r in results),
        "markets_off_gamma_volume_by_more_than_1pct": off_ratio,
        "minutes": round((time.time() - started) / 60, 1),
    }
    storage.write_json(bronze_key("Bronze", "polymarket_data", "trades", args.season, dt,
                                  f"run_id={run_id}", "_manifest.json"), {"summary": summary, "markets": results})
    log.info("Summary: " + json.dumps(summary, indent=2))
    if summary["not_complete"]:
        log.warning("Some markets did not finish. Run the same command again; completed markets are skipped.")


if __name__ == "__main__":
    main()
