"""Capture 5-minute and 30-minute price history for finished 2026 NFL games (D-019).

Fine-grained price history expires (5-min after about 60 days, 30-min after
about 90), so this runs now, oldest games first, and saves raw JSON to bronze.

Steps:
  1. Find the Gamma series id for nfl-2026 and list its closed events.
  2. Keep finished regular-season game events and their moneyline market.
  3. For each outcome token and each bucket size (300s, 1800s), walk
     /v2/prices-history in 14-day windows across the market's life.
  4. Save every API page as a bronze file with a metadata envelope, and
     write a manifest of what was pulled.

Run from the repo root:
  python -m pipeline.ingest.prices_fine_2026 --dry-run        # list games only
  python -m pipeline.ingest.prices_fine_2026 --limit-games 2  # small test
  python -m pipeline.ingest.prices_fine_2026                  # full capture
"""

import argparse
import json
import re
from datetime import datetime, timedelta, timezone

from pipeline.common.http_client import HttpClient
from pipeline.common.run_context import get_logger, new_run_id, utc_now, utc_now_iso
from pipeline.common.settings import REPO_ROOT, load_settings
from pipeline.ingest.storage import BronzeStorage, bronze_key, envelope

SEASON = 2026
GAME_SLUG = re.compile(r"^nfl-[a-z]+-[a-z]+-\d{4}-\d{2}-\d{2}$")
LOCAL_DIR = REPO_ROOT / "data" / "local"


# ---------- helpers ----------

def parse_utc(value):
    """Parse Gamma timestamps such as '2026-09-10T00:20:00Z' or '2026-09-10 00:20:00+00'."""
    if not value:
        return None
    text = str(value).strip().replace(" ", "T").replace("Z", "+00:00")
    if re.search(r"[+-]\d{2}$", text):  # '+00' -> '+00:00'
        text += ":00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def to_epoch(dt):
    return int(dt.timestamp())


def time_windows(start, end, window_days):
    """Split [start, end) into windows no longer than window_days."""
    windows, step = [], timedelta(days=window_days)
    while start < end:
        windows.append((start, min(start + step, end)))
        start += step
    return windows


# ---------- step 1 and 2: find finished games ----------

def list_finished_games(http, storage, cfg, gamma_url, run_id, dt, log):
    """Return finished 2026 games (one row per moneyline market), oldest kickoff first."""
    # Series id for nfl-2026
    url = f"{gamma_url}/series"
    params = {"slug": cfg["series_slug"]}
    resp = http.get(url, params)
    storage.write_json(
        bronze_key("Bronze", "polymarket_gamma", "series", SEASON, dt, f"run_id={run_id}", "series.json"),
        envelope(run_id, "polymarket_gamma", "/series", url, params, resp, utc_now_iso()))
    series = resp.json() if resp is not None and resp.status_code == 200 else []
    if not series:
        raise RuntimeError(f"Series {cfg['series_slug']} not found")
    series_id = series[0]["id"]
    log.info(f"Series {cfg['series_slug']} has id {series_id}")

    # Closed events in the series (keyset pagination)
    url = f"{gamma_url}/events/keyset"
    events, cursor, page = [], None, 0
    while True:
        # closed=any: a finished game can stay open on Gamma for days (SEA at DEN 10/16 did),
        # so we filter on kickoff time instead of closed state.
        params = {"series_id": series_id, "closed": cfg.get("events_closed", "any"), "limit": 100,
                  "after_cursor": cursor}
        resp = http.get(url, params)
        storage.write_json(
            bronze_key("Bronze", "polymarket_gamma", "events_keyset", SEASON, dt, f"run_id={run_id}",
                       f"events_p{page:03d}.json"),
            envelope(run_id, "polymarket_gamma", "/events/keyset", url, params, resp, utc_now_iso()))
        if resp is None or resp.status_code != 200:
            raise RuntimeError(f"Gamma events page {page} failed: {resp.status_code if resp else 'network'}")
        body = resp.json()
        events.extend(body.get("events") or [])
        cursor, page = body.get("next_cursor"), page + 1
        if not cursor:
            break
    log.info(f"Events in series (closed={params['closed']}): {len(events)} ({page} pages)")

    min_kickoff = parse_utc(cfg["min_kickoff_utc"])
    finished_before = utc_now() - timedelta(hours=cfg["finished_after_hours"])
    games = []
    for e in events:
        if not GAME_SLUG.match(e.get("slug", "")):
            continue
        for m in e.get("markets") or []:
            if m.get("sportsMarketType") != "moneyline":
                continue
            kickoff = parse_utc(m.get("gameStartTime"))
            if kickoff is None or kickoff < min_kickoff or kickoff > finished_before:
                continue
            opened = (parse_utc(m.get("acceptingOrdersTimestamp")) or parse_utc(m.get("startDate"))
                      or parse_utc(m.get("createdAt")) or kickoff - timedelta(days=30))
            closed = parse_utc(m.get("closedTime")) or kickoff + timedelta(days=1)
            games.append({
                "slug": e["slug"],
                "event_id": str(e.get("id")),
                "market_id": str(m.get("id")),
                "condition_id": m.get("conditionId"),
                "kickoff_utc": kickoff,
                "opened_utc": opened,
                "closed_utc": closed,
                # JSON-encoded strings, paired by position. Token ids stay strings.
                "outcomes": json.loads(m.get("outcomes") or "[]"),
                "token_ids": [str(t) for t in json.loads(m.get("clobTokenIds") or "[]")],
            })
    games.sort(key=lambda g: g["kickoff_utc"])
    return games


# ---------- step 3 and 4: pull price history ----------

def pull_token_window(http, storage, data_url, run_id, dt, game, outcome, token_id, bucket, w_idx, w_start, w_end):
    """Walk every page of one token/bucket/window. Returns one manifest row."""
    url = f"{data_url}/v2/prices-history"
    base = {"token_id": token_id, "start": to_epoch(w_start), "end": to_epoch(w_end), "bucket_seconds": bucket}
    row = {"slug": game["slug"], "event_id": game["event_id"], "market_id": game["market_id"],
           "condition_id": game["condition_id"], "token_id": token_id, "outcome": outcome,
           "kickoff_utc": game["kickoff_utc"].isoformat(), "bucket_seconds": bucket, "window": w_idx,
           "window_start_utc": w_start.isoformat(), "window_end_utc": w_end.isoformat(),
           "pages": 0, "points": 0, "first_ts": None, "last_ts": None,
           "status": None, "http_status": None, "keys": []}
    cursor, page = None, 0
    while True:
        params = dict(base, cursor=cursor) if cursor else dict(base)  # re-send identical filters
        resp = http.get(url, params)
        key = bronze_key("Bronze", "polymarket_data", "prices_history", SEASON, dt, f"run_id={run_id}",
                         game["slug"], f"{token_id}_b{bucket}_w{w_idx:02d}_p{page:03d}.json")
        storage.write_json(key, envelope(run_id, "polymarket_data", "/v2/prices-history", url, params, resp,
                                         utc_now_iso()))
        row["keys"].append(key)
        row["http_status"] = resp.status_code if resp is not None else None
        if resp is None or resp.status_code != 200:
            row["status"] = "http_error"
            return row
        body = resp.json()
        points = body.get("data") or []
        row["pages"] += 1
        row["points"] += len(points)
        if points:
            ts = [p.get("timestamp") for p in points if p.get("timestamp") is not None]
            if ts:
                row["first_ts"] = min(ts) if row["first_ts"] is None else min(row["first_ts"], min(ts))
                row["last_ts"] = max(ts) if row["last_ts"] is None else max(row["last_ts"], max(ts))
        cursor, page = (body.get("pagination") or {}).get("next_cursor"), page + 1
        if not cursor:
            row["status"] = "complete" if row["points"] else "empty"
            return row


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="list finished games and planned requests, pull nothing")
    parser.add_argument("--limit-games", type=int, help="only the N oldest games (for testing)")
    parser.add_argument("--slugs", nargs="*", help="only these event slugs")
    args = parser.parse_args()

    settings = load_settings()
    cfg = settings["prices_fine_2026"]
    http_cfg = settings["http"]
    run_id = new_run_id("prices_fine_2026")
    dt = utc_now().strftime("%Y-%m-%d")
    log = get_logger(run_id, LOCAL_DIR / "logs")
    http = HttpClient(http_cfg["max_requests_per_second"], http_cfg["timeout_seconds"], http_cfg["max_retries"], log)
    storage = BronzeStorage()
    log.info(f"Run started. Bronze storage: {storage.describe()}")

    games = list_finished_games(http, storage, cfg, settings["sources"]["polymarket_gamma"]["base_url"],
                                run_id, dt, log)
    if args.slugs:
        games = [g for g in games if g["slug"] in set(args.slugs)]
    if args.limit_games:
        games = games[:args.limit_games]
    log.info(f"Finished 2026 games to capture: {len(games)}"
             + (f" (kickoffs {games[0]['kickoff_utc']:%Y-%m-%d} to {games[-1]['kickoff_utc']:%Y-%m-%d})" if games else ""))

    # Plan the windows for every token and bucket
    now = utc_now()
    plan = []
    for g in games:
        for bucket, lookback_days in cfg["buckets"].items():
            start = max(g["opened_utc"], now - timedelta(days=lookback_days))
            end = min(g["closed_utc"], now)
            for w_idx, (w_start, w_end) in enumerate(time_windows(start, end, cfg["window_days"])):
                for outcome, token_id in zip(g["outcomes"], g["token_ids"]):
                    plan.append((g, outcome, token_id, int(bucket), w_idx, w_start, w_end))
    log.info(f"Planned windows: {len(plan)} (at least one request each)")

    if args.dry_run:
        for g in games:
            age = (now - g["kickoff_utc"]).days
            log.info(f"  {g['slug']}  kickoff {g['kickoff_utc']:%Y-%m-%d %H:%M}Z  ({age} days ago)")
        log.info("Dry run: nothing pulled.")
        return

    data_url = settings["sources"]["polymarket_data"]["base_url"]
    manifest_path = LOCAL_DIR / "manifests" / f"{run_id}.jsonl"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    with open(manifest_path, "w") as mf:
        for i, (g, outcome, token_id, bucket, w_idx, w_start, w_end) in enumerate(plan, start=1):
            row = pull_token_window(http, storage, data_url, run_id, dt, g, outcome, token_id,
                                    bucket, w_idx, w_start, w_end)
            rows.append(row)
            mf.write(json.dumps(row) + "\n")  # written as we go, so a crash keeps progress
            mf.flush()
            if i % 25 == 0 or i == len(plan):
                log.info(f"  {i}/{len(plan)} windows done ({http.request_count} requests)")

    # Summary
    summary = {"run_id": run_id, "finished_utc": utc_now_iso(), "games": len(games),
               "requests": http.request_count, "windows": len(rows), "by_bucket": {}}
    for bucket in sorted({r["bucket_seconds"] for r in rows}):
        b = [r for r in rows if r["bucket_seconds"] == bucket]
        tokens_with_data = {r["token_id"] for r in b if r["points"]}
        summary["by_bucket"][bucket] = {
            "windows": len(b),
            "points": sum(r["points"] for r in b),
            "empty_windows": sum(r["status"] == "empty" for r in b),
            "error_windows": sum(r["status"] == "http_error" for r in b),
            "tokens_with_data": len(tokens_with_data),
            "tokens_total": len({r["token_id"] for r in b}),
        }
    # Oldest game that still had data at each grain: shows how close we are to expiry
    for bucket in summary["by_bucket"]:
        with_data = sorted({r["kickoff_utc"] for r in rows if r["bucket_seconds"] == bucket and r["points"]})
        summary["by_bucket"][bucket]["oldest_kickoff_with_data"] = with_data[0] if with_data else None

    storage.write_json(
        bronze_key("Bronze", "polymarket_data", "prices_history", SEASON, dt, f"run_id={run_id}", "_manifest.json"),
        {"summary": summary, "rows": rows})
    log.info("Summary: " + json.dumps(summary, indent=2))
    errors = sum(v["error_windows"] for v in summary["by_bucket"].values())
    if errors:
        log.warning(f"{errors} windows failed. Re-run with --slugs for the affected games (see manifest).")
    log.info(f"Done. Manifest: {manifest_path}")


if __name__ == "__main__":
    main()
