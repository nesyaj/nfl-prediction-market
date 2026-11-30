"""Phase A profiling: load the 2026 REG trade set at gold grain.

Two sources give the same rows:

  gold   read-only query on RDS (the authoritative path; needs .env MySQL values)
  local  local bronze trade pages + the validated graph extract (no database needed)

The local source rebuilds gold's fact_trade rows (silver dedup key, gold notional rounding,
gold kickoff and week) and must reconcile EXACTLY to the extract manifest's gold reference
and to every TRADED row before it is used. If any check fails, it raises.

No pseudonyms or profile fields are read into the frame (gold PII rule).
"""

from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[2]
SCOPE = {"season": 2026, "game_type": "REG", "week_min": 1, "week_max": 9}
COLUMNS = ["proxy_wallet", "game_id", "week", "kickoff_utc", "is_home_team", "side", "size_shares",
           "price", "notional_usd", "traded_at_utc", "minutes_before_kickoff", "is_pregame"]

GOLD_TRADES_SQL = """
SELECT w.proxy_wallet, g.game_id, g.week, g.kickoff_utc, o.is_home_team,
       ft.side, ft.size_shares, ft.price, ft.notional_usd, ft.traded_at_utc,
       ft.minutes_before_kickoff, ft.is_pregame
FROM gold.fact_trade ft
JOIN gold.dim_game    g ON g.game_key    = ft.game_key
JOIN gold.dim_outcome o ON o.outcome_key = ft.outcome_key
JOIN gold.dim_wallet  w ON w.wallet_key  = ft.wallet_key
WHERE g.season = %(season)s AND g.game_type = %(game_type)s
  AND g.week BETWEEN %(week_min)s AND %(week_max)s
"""

# first_seen_utc only for wallets in scope; it spans every season in our dataset.
GOLD_WALLETS_SQL = """
SELECT DISTINCT w.proxy_wallet, w.first_seen_utc
FROM gold.fact_trade ft
JOIN gold.dim_game   g ON g.game_key   = ft.game_key
JOIN gold.dim_wallet w ON w.wallet_key = ft.wallet_key
WHERE g.season = %(season)s AND g.game_type = %(game_type)s
  AND g.week BETWEEN %(week_min)s AND %(week_max)s
"""

GOLD_GAMES_SQL = """
SELECT g.game_id, g.week, g.kickoff_utc
FROM gold.dim_game g
WHERE g.season = %(season)s AND g.game_type = %(game_type)s
  AND g.week BETWEEN %(week_min)s AND %(week_max)s
  AND EXISTS (SELECT 1 FROM gold.fact_trade ft WHERE ft.game_key = g.game_key)
"""


def _finish(trades, wallets, games):
    trades["traded_at_utc"] = pd.to_datetime(trades["traded_at_utc"], utc=True)
    trades["kickoff_utc"] = pd.to_datetime(trades["kickoff_utc"], utc=True)
    for c in ("size_shares", "price", "notional_usd"):
        trades[c] = trades[c].astype(float)
    trades["is_pregame"] = trades["is_pregame"].astype(bool)
    trades["is_home_team"] = trades["is_home_team"].astype(bool)
    trades["week"] = trades["week"].astype(int)
    trades["minutes_before_kickoff"] = trades["minutes_before_kickoff"].astype(int)
    wallets["first_seen_utc"] = pd.to_datetime(wallets["first_seen_utc"], utc=True)
    games["kickoff_utc"] = pd.to_datetime(games["kickoff_utc"], utc=True)
    return trades[COLUMNS], wallets, games


def load_gold(scope=SCOPE):
    """Authoritative path. Read-only transaction on RDS."""
    import sys

    sys.path.insert(0, str(REPO))
    from pipeline.silver.rds_load import create_rds_engine

    engine = create_rds_engine()
    raw = engine.raw_connection()
    try:
        cur = raw.cursor()
        cur.execute("SET SESSION TRANSACTION READ ONLY")
        cur.execute("SET time_zone = '+00:00'")
        cur.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT")
        cur.execute("SELECT VERSION(), NOW(6)")
        server_version, read_at = cur.fetchone()
        frames = []
        for sql in (GOLD_TRADES_SQL, GOLD_WALLETS_SQL, GOLD_GAMES_SQL):
            cur.execute(sql, scope)
            cols = [d[0] for d in cur.description]
            frames.append(pd.DataFrame(cur.fetchall(), columns=cols))
        raw.rollback()
    finally:
        raw.close()
        engine.dispose()
    meta = {"source": "gold", "server_version": str(server_version), "read_at_db": str(read_at)}
    return _finish(*frames) + (meta,)


def load_local(extract_dir=None):
    """Rebuild gold fact_trade rows from local bronze and reconcile them to the extract.

    The rebuild itself lives in pipeline/features/local_source.py (shared with the Phase B feature
    pipeline); this wrapper keeps the Phase A frame layout.
    """
    import sys

    sys.path.insert(0, str(REPO))
    from pipeline.features import local_source as ls

    extract_dir, manifest, frames = ls.read_extract(extract_dir)
    t = ls.rebuild_trades(frames)
    checks = ls.reconcile(t, frames["traded"], manifest)
    ls.require_reconciled(checks)
    t["size_shares"] = t["size_dec"].astype(float)
    t["price"] = t["price_dec"].astype(float)
    t["notional_usd"] = t["notional_dec"].astype(float)
    trades, wallets, games = _finish(t, frames["traders"], frames["games"])
    return trades, wallets, games, {"source": "local", "extract": extract_dir.name, "checks": checks}
