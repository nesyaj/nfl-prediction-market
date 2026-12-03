# Coordinates the four Silver steps in order.

import argparse
import re

import pandas as pd

from pipeline.common.run_context import RejectionLog, get_logger, new_run_id
from pipeline.common.settings import REPO_ROOT, load_settings
from pipeline.silver.rds_load import create_rds_engine, insert_ignore_frame, upsert_frame
from pipeline.silver.s3_connection import (
    bronze_keys,
    create_s3_client,
    latest_run_keys,
    load_s3_config,
    read_bronze_json,
    read_latest_bronze,
)
from pipeline.silver.tables import (
    create_tables,
    game,
    market,
    outcome_token,
    price_observation,
    team,
    trade,
    wallet,
)
from pipeline.silver.transforms import (
    build_game_frame,
    build_market_frames,
    build_price_frame,
    build_team_frame,
    build_trade_frames,
    events_from_envelopes,
    loaded_at_utc,
    _drop_logged,
)


LOG_DIR = REPO_ROOT / "data" / "local" / "logs"


def _page_keys(s3, bucket, prefix, pattern):
    expression = re.compile(pattern)
    return [key for key in bronze_keys(s3, bucket, prefix) if expression.search(key)]


def loaded_trade_counts(engine):
    """Return the number of committed RDS trades for each market slug."""
    from sqlalchemy import text

    query = text("""
        SELECT m.event_slug, COUNT(t.trade_id) AS trade_count
        FROM market AS m
        JOIN outcome_token AS ot ON ot.market_id = m.market_id
        LEFT JOIN trade AS t ON t.token_id = ot.token_id
        GROUP BY m.market_id, m.event_slug
    """)
    with engine.connect() as connection:
        return {slug: int(count) for slug, count in connection.execute(query)}


def expected_trade_counts(s3, bucket, bronze_prefix, seasons):
    """Return expected unique trades per completed market from Bronze manifests."""
    expected = {}
    for season in seasons:
        prefix = f"{bronze_prefix}/polymarket_data/trades/season={season}"
        manifest_keys = [
            key for key in bronze_keys(s3, bucket, prefix)
            if key.endswith("/_manifest.json")
        ]
        for key in manifest_keys:
            manifest = read_bronze_json(s3, bucket, key)
            for market_summary in manifest.get("markets") or []:
                if market_summary.get("status") != "complete":
                    continue
                slug = market_summary["slug"]
                unique_trades = int(market_summary.get("trades") or 0) - int(
                    market_summary.get("composite_key_duplicates") or 0
                )
                expected[slug] = max(expected.get(slug, 0), unique_trades)
    return expected


def incomplete_trade_keys(keys, expected_counts, loaded_counts):
    """Keep page keys only for markets that are incomplete in RDS."""
    needed = {
        slug for slug, expected in expected_counts.items()
        if loaded_counts.get(slug, 0) < expected
    }
    return [
        key for key in keys
        if key.rsplit("/", 2)[-2] not in expected_counts
        or key.rsplit("/", 2)[-2] in needed
    ]


def build_dimensions(s3, bucket, bronze_prefix, seasons, run_id, loaded_at, quality=None):
    """Read NFLverse and Gamma from S3 and build four dimension DataFrames."""
    nfl_prefix = f"{bronze_prefix}/nflverse/schedules"
    nfl_key, nfl_bytes = read_latest_bronze(
        s3, bucket, nfl_prefix, suffix="games.csv"
    )
    teams = build_team_frame(run_id, loaded_at)
    games = build_game_frame(nfl_bytes, seasons, run_id, loaded_at,
                             reject=(lambda *args: quality.reject(*args, source=nfl_key)) if quality else None)

    envelopes = []
    for season in seasons:
        prefix = f"{bronze_prefix}/polymarket_gamma/events_keyset/season={season}"
        keys = latest_run_keys(s3, bucket, prefix)
        keys = [key for key in keys if re.search(r"/events_p\d+\.json$", key)]
        envelopes.extend(read_bronze_json(s3, bucket, key) for key in keys)
    events = events_from_envelopes(envelopes)
    markets, tokens = build_market_frames(events, games, run_id, loaded_at,
                                         reject=(lambda *args: quality.reject(*args, source=f"{bronze_prefix}/polymarket_gamma/events_keyset")) if quality else None)
    return nfl_key, teams, games, markets, tokens


def run_pipeline(seasons, dry_run=False, limit_files=None, only="all"):
    run_id = new_run_id("silver")
    log = get_logger(run_id, LOG_DIR)
    quality = RejectionLog(LOG_DIR, run_id, "silver")
    log.info(f"Rejection records: {quality.path}")
    try:
        return _run_pipeline(seasons, dry_run, limit_files, only, run_id, quality)
    except Exception as exc:
        log.error(f"Silver run failed: {type(exc).__name__}")
        raise
    finally:
        log.info(f"Rejections by rule: {quality.counts}")


def _run_pipeline(seasons, dry_run, limit_files, only, run_id, quality):
    """Build all seven Silver tables and optionally upsert them into RDS."""
    settings = load_settings()
    s3_config = load_s3_config()
    s3 = create_s3_client(s3_config)
    bucket = s3_config["bucket"]
    bronze_prefix = s3_config["bronze_prefix"]
    loaded_at = loaded_at_utc()
    log = get_logger(run_id, LOG_DIR)

    nfl_key, teams, games, markets, tokens = build_dimensions(
        s3, bucket, bronze_prefix, seasons, run_id, loaded_at, quality
    )
    valid_tokens = set(tokens["token_id"])
    log.info(f"NFLverse: {nfl_key}")
    log.info(
        f"Pandas tables: team {len(teams):,}, game {len(games):,}, "
        f"market {len(markets):,}, outcome_token {len(tokens):,}"
    )

    engine = None if dry_run else create_rds_engine()
    counts = {
        "team": len(teams), "game": len(games), "market": len(markets),
        "outcome_token": len(tokens), "price_observation": 0, "wallet": 0, "trade": 0,
    }
    try:
        if engine is not None:
            create_tables(engine)
            for table_def, frame in (
                (team, teams), (game, games), (market, markets), (outcome_token, tokens),
            ):
                upsert_frame(engine, table_def, frame)

        if only in ("all", "prices"):
            price_sources = (
                ("prices_history_long", "history_long"),
                ("prices_history", "history_fine"),
            )
            for endpoint, source in price_sources:
                for season in seasons:
                    prefix = f"{bronze_prefix}/polymarket_data/{endpoint}/season={season}"
                    keys = _page_keys(s3, bucket, prefix, r"_p\d+\.json$")
                    if limit_files:
                        keys = keys[:limit_files]
                    for key in keys:
                        frame = build_price_frame(
                            read_bronze_json(s3, bucket, key), source, run_id, loaded_at,
                            reject=lambda *args: quality.reject(*args, source=key)
                        )
                        frame = _drop_logged(frame, ~frame["token_id"].isin(valid_tokens),
                                             lambda *args: quality.reject(*args, source=key),
                                             "price_observation", "token_unmapped")
                        counts["price_observation"] += len(frame)
                        if engine is not None:
                            upsert_frame(engine, price_observation, frame)

        if only in ("all", "trades"):
            wallet_buffer, trade_buffer, buffered_rows = [], [], 0
            expected_counts = expected_trade_counts(
                s3, bucket, bronze_prefix, seasons
            ) if engine is not None else {}
            existing_counts = loaded_trade_counts(engine) if engine is not None else {}

            def flush_trade_buffer():
                nonlocal wallet_buffer, trade_buffer, buffered_rows
                if not trade_buffer or engine is None:
                    wallet_buffer, trade_buffer, buffered_rows = [], [], 0
                    return
                wallet_frame = pd.concat(wallet_buffer, ignore_index=True)
                trade_frame = pd.concat(trade_buffer, ignore_index=True)
                wallet_frame = wallet_frame.sort_values("first_seen_utc").drop_duplicates(
                    "proxy_wallet", keep="first"
                )
                trade_frame = _drop_logged(trade_frame, trade_frame.duplicated("dedup_key", keep="first"),
                                           lambda *args: quality.reject(*args, source="trade_buffer"),
                                           "trade", "duplicate_key")
                upsert_frame(engine, wallet, wallet_frame, chunk_size=5000)
                insert_ignore_frame(engine, trade, trade_frame, chunk_size=5000)
                wallet_buffer, trade_buffer, buffered_rows = [], [], 0

            for season in seasons:
                prefix = f"{bronze_prefix}/polymarket_data/trades/season={season}"
                keys = _page_keys(s3, bucket, prefix, r"/p\d+\.json$")
                if engine is not None:
                    before = len(keys)
                    keys = incomplete_trade_keys(keys, expected_counts, existing_counts)
                    log.info(
                        f"Season {season}: skipped {before - len(keys):,} trade pages "
                        f"already complete in RDS; loading {len(keys):,} pages"
                    )
                if limit_files:
                    keys = keys[:limit_files]
                for key in keys:
                    wallets, trades = build_trade_frames(
                        read_bronze_json(s3, bucket, key), run_id, loaded_at,
                        reject=lambda *args: quality.reject(*args, source=key)
                    )
                    trades = _drop_logged(trades, ~trades["token_id"].isin(valid_tokens),
                                          lambda *args: quality.reject(*args, source=key),
                                          "trade", "token_unmapped")
                    wallets = wallets[wallets["proxy_wallet"].isin(set(trades["proxy_wallet"]))]
                    counts["wallet"] += len(wallets)
                    counts["trade"] += len(trades)
                    wallet_buffer.append(wallets)
                    trade_buffer.append(trades)
                    buffered_rows += len(trades)
                    if buffered_rows >= 20000:
                        flush_trade_buffer()
            flush_trade_buffer()
        log.info("Rows transformed: " + ", ".join(f"{k} {v:,}" for k, v in counts.items()))
        if dry_run:
            log.info("Dry run complete. Nothing was written to RDS.")
        else:
            log.info("Silver tables created and upserted in RDS.")
        return counts
    finally:
        if engine is not None:
            engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--season", type=int, nargs="+", help="default: seasons in settings.yaml")
    parser.add_argument("--dry-run", action="store_true", help="transform only; do not write RDS")
    parser.add_argument(
        "--limit-files", type=int,
        help="limit price and trade pages per season for a quick test",
    )
    parser.add_argument(
        "--only",
        choices=("all", "prices", "trades"),
        default="all",
        help="run all activity data or only one fact-table phase",
    )
    args = parser.parse_args()
    seasons = args.season or load_settings()["seasons"]
    run_pipeline(
        seasons,
        dry_run=args.dry_run,
        limit_files=args.limit_files,
        only=args.only,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
