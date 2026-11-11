"""Pull the permanent price history (12-hour and 3-hour grains) for every game moneyline token.

These grains never expire, so this is the long-range price series for charts and as a
cross-check on trade-based checkpoint prices (D-017). For 2024 and 2025 games only the
12-hour grain exists; the 3-hour request still runs and the manifest shows what came back.

Which markets: same rule as the trades ingest (matched to NFLverse, kicked off 6+ hours ago).
Request per token and grain: /v2/prices-history?token_id=<id>&interval=max&bucket_seconds=<grain>
(interval=max is unbounded at these two grains), following the cursor to the end.

Resuming: markets with a complete _market.json from an earlier run are skipped.

Outputs (one run, one season):
  Bronze/polymarket_data/prices_history_long/season=<YYYY>/dt=<date>/run_id=<id>/<slug>/<token>_b<grain>_p<NNN>.json
  .../<slug>/_market.json  and  .../_manifest.json

Run from the repo root:
  python -m pipeline.ingest.prices_history --season 2025 --limit-markets 2
  python -m pipeline.ingest.prices_history --season 2025
"""

import argparse
import json
import statistics
import time

import pipeline.ingest.storage as storage_mod
from pipeline.common.http_client import HttpClient
from pipeline.common.run_context import get_logger, new_run_id, utc_now, utc_now_iso
from pipeline.common.settings import REPO_ROOT, load_settings
from pipeline.ingest.storage import BronzeStorage, bronze_key, envelope
from pipeline.ingest.trades import select_markets

LOCAL_DIR = REPO_ROOT / "data" / "local"
ENDPOINT_FOLDER = "prices_history_long"   # kept apart from the 2026 fine-grain capture (prices_history)
GRAINS = (43200, 10800)                   # 12-hour, 3-hour


def completed_slugs(season):
    done = set()
    for p in storage_mod.LOCAL_ROOT.glob(
            f"Bronze/polymarket_data/{ENDPOINT_FOLDER}/season={season}/dt=*/run_id=*/*/_market.json"):
        try:
            if json.loads(p.read_text()).get("status") == "complete":
                done.add(p.parent.name)
        except ValueError:
            continue
    return done


def pull_token(http, storage, data_url, run_id, season, dt, slug, token_id, grain):
    """Walk every page for one token and grain. Returns a small result dict."""
    url = f"{data_url}/v2/prices-history"
    base = {"token_id": token_id, "interval": "max", "bucket_seconds": grain}
    pages, timestamps, resolutions, cursor = 0, [], set(), None
    while True:
        params = dict(base, cursor=cursor) if cursor else dict(base)
        resp = http.get(url, params)
        storage.write_json(
            bronze_key("Bronze", "polymarket_data", ENDPOINT_FOLDER, season, dt, f"run_id={run_id}",
                       slug, f"{token_id}_b{grain}_p{pages:03d}.json"),
            envelope(run_id, "polymarket_data", "/v2/prices-history", url, params, resp, utc_now_iso()))
        if resp is None or resp.status_code != 200:
            return {"grain": grain, "token_id": token_id, "status": "http_error", "pages": pages,
                    "http_status": resp.status_code if resp is not None else None}
        body = resp.json()
        pages += 1
        for p in body.get("data") or []:
            if p.get("timestamp") is not None:
                timestamps.append(p["timestamp"])
            resolutions.add(p.get("resolution_seconds"))
        cursor = (body.get("pagination") or {}).get("next_cursor")
        if not cursor:
            break
    ts = sorted(timestamps)
    gaps = [b - a for a, b in zip(ts, ts[1:])]
    return {"grain": grain, "token_id": token_id, "status": "complete", "pages": pages, "points": len(ts),
            "median_spacing_hours": round(statistics.median(gaps) / 3600, 2) if gaps else None,
            "resolution_seconds_values": sorted(r for r in resolutions if r is not None),
            "first_ts": ts[0] if ts else None, "last_ts": ts[-1] if ts else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--season", type=int, required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--limit-markets", type=int)
    parser.add_argument("--slugs", nargs="*")
    parser.add_argument("--no-skip", action="store_true")
    args = parser.parse_args()

    settings = load_settings()
    http_cfg = settings["http"]
    run_id = new_run_id(f"prices_history_{args.season}")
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
    log.info(f"Markets to pull: {len(markets)} ({len(markets) * 2 * len(GRAINS)} token/grain series)")
    if args.dry_run:
        log.info("Dry run: nothing pulled.")
        return

    http = HttpClient(http_cfg["max_requests_per_second"], http_cfg["timeout_seconds"], http_cfg["max_retries"], log)
    data_url = settings["sources"]["polymarket_data"]["base_url"]
    results, started = [], time.time()
    for i, m in enumerate(markets, start=1):
        series = [pull_token(http, storage, data_url, run_id, args.season, dt, m["slug"], tok, grain)
                  for tok in m["token_ids"] for grain in GRAINS]
        r = {"run_id": run_id, "season": args.season, "slug": m["slug"], "game_id": m["game_id"],
             "status": "complete" if all(s["status"] == "complete" for s in series) else "incomplete",
             "series": series, "finished_utc": utc_now_iso()}
        storage.write_json(bronze_key("Bronze", "polymarket_data", ENDPOINT_FOLDER, args.season, dt,
                                      f"run_id={run_id}", m["slug"], "_market.json"), r)
        results.append(r)
        if i % 25 == 0 or i == len(markets) or r["status"] != "complete":
            flag = "" if r["status"] == "complete" else "  <-- incomplete"
            log.info(f"  {i}/{len(markets)} markets ({http.request_count} requests, "
                     f"{(time.time() - started) / 60:.1f} min){flag}")

    by_grain = {}
    for grain in GRAINS:
        s = [x for r in results for x in r["series"] if x["grain"] == grain and x["status"] == "complete"]
        spacings = [x["median_spacing_hours"] for x in s if x["median_spacing_hours"] is not None]
        by_grain[grain] = {
            "series": len(s),
            "empty_series": sum(x["points"] == 0 for x in s),
            "points": sum(x["points"] for x in s),
            "median_points_per_token": statistics.median([x["points"] for x in s]) if s else None,
            "median_spacing_hours": statistics.median(spacings) if spacings else None,
        }
    summary = {"run_id": run_id, "season": args.season, "finished_utc": utc_now_iso(),
               "markets": len(results), "complete": sum(r["status"] == "complete" for r in results),
               "not_complete": [r["slug"] for r in results if r["status"] != "complete"],
               "requests": http.request_count, "minutes": round((time.time() - started) / 60, 1),
               "by_grain": by_grain}
    storage.write_json(bronze_key("Bronze", "polymarket_data", ENDPOINT_FOLDER, args.season, dt,
                                  f"run_id={run_id}", "_manifest.json"), {"summary": summary, "markets": results})
    log.info("Summary: " + json.dumps(summary, indent=2))
    if summary["not_complete"]:
        log.warning("Some markets did not finish. Run the same command again; completed markets are skipped.")


if __name__ == "__main__":
    main()
