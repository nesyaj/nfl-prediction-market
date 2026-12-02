"""
Data layer: every query against the gold schema lives here.

The gold tables are used as-is, so these rules are applied in SQL/pandas:
  * fact_price is deduplicated (each timestamp exists once per window_seconds).
  * Game-level accuracy uses ONE outcome per game (the home token).
  * NULL offset_key (more than 7 days before kickoff) is labeled "7d+".
  * Sportsbook no-vig probabilities, kickoff slots, and neutral sites come from dim_game.
"""
import os
import numpy as np
import pandas as pd
import streamlit as st

from lib import metrics

TTL = 600  # seconds; each query re-runs at most every 10 minutes


def conn():
    url = os.environ.get("GOLD_DB_URL")          # given by AWS on ECS
    if url:
        return st.connection("gold", type="sql", url=url)
    return st.connection("gold", type="sql")     # laptop: uses secrets.toml


def q(sql: str, params: dict | None = None) -> pd.DataFrame:
    return conn().query(sql, params=params, ttl=TTL)


def in_list(values) -> str:
    """SQL IN-list for integers. Values are cast to int, so nothing user-typed reaches SQL."""
    vals = [str(int(v)) for v in values]
    return ",".join(vals) if vals else "NULL"


def _num(df: pd.DataFrame, cols) -> pd.DataFrame:
    """MySQL DECIMAL arrives as Python Decimal; convert to float (NULL becomes NaN)."""
    for c in cols:
        if c in df:
            df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
    return df


# --------------------------------------------------------------------------- dimensions
@st.cache_data(ttl=TTL)
def games() -> pd.DataFrame:
    df = q("""
        SELECT g.game_key, g.game_id, g.season, g.game_type, g.is_playoff, g.week, g.kickoff_utc,
               g.home_team_key, g.away_team_key, g.winner_team_key, g.home_score, g.away_score,
               g.overtime, g.home_moneyline, g.away_moneyline,
               hm.team_code AS home_code, hm.team_name AS home_name,
               aw.team_code AS away_code, aw.team_name AS away_name
        FROM dim_game AS g
        JOIN dim_team AS hm ON hm.team_key = g.home_team_key
        JOIN dim_team AS aw ON aw.team_key = g.away_team_key
    """)
    df = _num(df, ["home_moneyline", "away_moneyline", "home_score", "away_score"])
    for c in ["game_key", "season", "is_playoff", "week", "home_team_key", "away_team_key"]:
        df[c] = pd.to_numeric(df[c]).astype(int)
    df["kickoff_utc"] = pd.to_datetime(df["kickoff_utc"])
    df["book_home_prob"] = metrics.novig_home(df["home_moneyline"], df["away_moneyline"])
    df["slot"] = metrics.kickoff_slot(df)
    df["is_neutral"] = metrics.is_neutral_site(df)
    df["label"] = df["away_code"] + " at " + df["home_code"]
    df["played"] = df["home_score"].notna() & df["away_score"].notna()
    return df


@st.cache_data(ttl=TTL)
def teams() -> pd.DataFrame:
    df = q("SELECT team_key, team_code, team_name, nickname, conference, division FROM dim_team")
    df["team_key"] = df["team_key"].astype(int)
    return df


def seasons() -> list[int]:
    return sorted(games()["season"].unique().tolist())


# --------------------------------------------------------------------------- checkpoints
@st.cache_data(ttl=TTL)
def checkpoints() -> pd.DataFrame:
    """All checkpoints for both tokens of every game (about 14 rows per game)."""
    df = q("""
        SELECT cp.outcome_key, cp.game_key, cp.team_key, cp.checkpoint_label, cp.minutes_before_kickoff,
               cp.implied_prob, cp.price_age_minutes, cp.is_stale, cp.is_winner, cp.brier_score,
               o.is_home_team
        FROM fact_checkpoint_price AS cp
        JOIN dim_outcome AS o ON o.outcome_key = cp.outcome_key
    """)
    df = _num(df, ["implied_prob", "brier_score", "price_age_minutes", "is_stale", "is_winner"])
    for c in ["outcome_key", "game_key", "team_key", "minutes_before_kickoff", "is_home_team"]:
        df[c] = pd.to_numeric(df[c]).astype(int)
    # Brier is (price - result)^2; fill it where the stored value is NULL but both inputs exist
    df["brier_score"] = df["brier_score"].fillna((df["implied_prob"] - df["is_winner"]) ** 2)
    return df


def checkpoint_order(cp: pd.DataFrame) -> list[str]:
    """Checkpoint labels from farthest to closest to kickoff (never alphabetical)."""
    return (cp[["checkpoint_label", "minutes_before_kickoff"]].drop_duplicates()
              .sort_values("minutes_before_kickoff", ascending=False)["checkpoint_label"].tolist())


def complete_pairs(cp: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Keep (game, checkpoint) pairs where BOTH tokens have a price and a result.

    Returns the clean rows and a report {reason: games affected}.
    """
    key = ["game_key", "checkpoint_label"]
    report = {}
    if cp["implied_prob"].isna().any():
        report["No price (no trade before the checkpoint)"] = int(cp.loc[cp["implied_prob"].isna(), "game_key"].nunique())
    if cp["is_winner"].isna().any():
        report["No result yet (unresolved or upcoming)"] = int(cp.loc[cp["is_winner"].isna(), "game_key"].nunique())
    bad = cp.loc[cp["implied_prob"].isna() | cp["is_winner"].isna(), key].drop_duplicates().assign(_bad=1)
    clean = cp.merge(bad, on=key, how="left")
    clean = clean[clean["_bad"].isna()].drop(columns="_bad").copy()
    clean["is_winner"] = clean["is_winner"].astype(int)
    clean["is_stale"] = clean["is_stale"].fillna(0).astype(int)
    return clean, report


def drop_stale(cp: pd.DataFrame) -> pd.DataFrame:
    """Drop every (game, checkpoint) where either token's price is stale."""
    key = ["game_key", "checkpoint_label"]
    stale = cp.loc[cp["is_stale"] == 1, key].drop_duplicates().assign(_s=1)
    out = cp.merge(stale, on=key, how="left")
    return out[out["_s"].isna()].drop(columns="_s")


# --------------------------------------------------------------------------- results & overview
@st.cache_data(ttl=TTL)
def outcome_results() -> pd.DataFrame:
    df = q("""
        SELECT r.outcome_key, r.game_key, r.team_key, r.is_winner, r.trades_total, r.trades_pregame,
               r.volume_usd_total, r.volume_usd_pregame, r.unique_wallets_pregame, o.is_home_team
        FROM fact_outcome_result AS r
        JOIN dim_outcome AS o ON o.outcome_key = r.outcome_key
    """)
    df = _num(df, ["volume_usd_total", "volume_usd_pregame", "trades_total", "trades_pregame",
                   "unique_wallets_pregame", "is_winner"])
    for c in ["outcome_key", "game_key", "team_key", "is_home_team"]:
        df[c] = df[c].astype(int)
    return df


@st.cache_data(ttl=TTL)
def overview_kpis(season_list: tuple, playoff_clause: str) -> dict:
    """Totals for the selected seasons. Unique wallets use COUNT(DISTINCT), never a sum."""
    s = in_list(season_list)
    t = q(f"""
        SELECT COUNT(*) AS trades, SUM(ft.notional_usd) AS volume_usd, COUNT(DISTINCT ft.wallet_key) AS wallets
        FROM fact_trade AS ft JOIN dim_game AS g ON g.game_key = ft.game_key
        WHERE g.season IN ({s}) {playoff_clause}
    """).iloc[0]
    m = q(f"""
        SELECT COUNT(DISTINCT o.market_id) AS markets, COUNT(DISTINCT o.game_key) AS games
        FROM dim_outcome AS o JOIN dim_game AS g ON g.game_key = o.game_key
        WHERE g.season IN ({s}) {playoff_clause}
    """).iloc[0]

    def as_int(v):
        return int(v) if pd.notna(v) else 0

    return {"games": as_int(m["games"]), "markets": as_int(m["markets"]), "trades": as_int(t["trades"]),
            "volume_usd": float(t["volume_usd"]) if pd.notna(t["volume_usd"]) else 0.0,
            "wallets": as_int(t["wallets"])}


@st.cache_data(ttl=TTL)
def outcomes_without_trades() -> pd.DataFrame:
    df = q("""
        SELECT o.game_key, COUNT(*) AS outcomes,
               SUM(COALESCE(r.trades_total, 0) = 0) AS outcomes_no_trades
        FROM dim_outcome AS o
        LEFT JOIN fact_outcome_result AS r ON r.outcome_key = o.outcome_key
        GROUP BY o.game_key
    """)
    df = _num(df, ["outcomes", "outcomes_no_trades"])
    df["game_key"] = df["game_key"].astype(int)
    return df


# --------------------------------------------------------------------------- one game
@st.cache_data(ttl=TTL)
def game_prices(game_key: int) -> pd.DataFrame:
    """Price history for both tokens of one game, one row per token per timestamp."""
    df = q("""
        SELECT fp.outcome_key, fp.observed_at_utc, fp.window_seconds, fp.minutes_before_kickoff, fp.price,
               o.outcome_label, o.is_home_team
        FROM fact_price AS fp JOIN dim_outcome AS o ON o.outcome_key = fp.outcome_key
        WHERE fp.game_key = :g
    """, {"g": int(game_key)})
    df = _num(df, ["price", "minutes_before_kickoff", "window_seconds", "is_home_team"])
    # Duplicate windows: keep the finest window for each token and timestamp
    return (df.sort_values("window_seconds")
              .drop_duplicates(["outcome_key", "observed_at_utc"], keep="first")
              .sort_values("observed_at_utc"))


@st.cache_data(ttl=TTL)
def game_trades(game_key: int) -> pd.DataFrame:
    """Every trade on one game (both tokens): small enough to pull in full."""
    df = q("""
        SELECT ft.outcome_key, ft.minutes_before_kickoff, ft.is_pregame, ft.side, ft.price, ft.notional_usd
        FROM fact_trade AS ft WHERE ft.game_key = :g
    """, {"g": int(game_key)})
    return _num(df, ["minutes_before_kickoff", "is_pregame", "price", "notional_usd"])


@st.cache_data(ttl=TTL)
def checkpoint_interval_volume(minutes: tuple) -> pd.DataFrame:
    """Pregame volume per game in each window between consecutive checkpoints.

    minutes: checkpoint offsets sorted descending, e.g. (1440, 720, ..., 15, 0).
    Interval i holds trades with minutes_before_kickoff in (minutes[i+1], minutes[i]].
    """
    m = [int(x) for x in minutes]
    cases = []
    for i in range(len(m) - 1):
        hi, lo = m[i], m[i + 1]
        lower = f"ft.minutes_before_kickoff >= {lo}" if lo == 0 else f"ft.minutes_before_kickoff > {lo}"
        cases.append(f"WHEN ft.minutes_before_kickoff <= {hi} AND {lower} THEN {i}")
    df = q(f"""
        SELECT ft.game_key, CASE {' '.join(cases)} END AS interval_idx,
               SUM(ft.notional_usd) AS volume_usd, COUNT(*) AS trades
        FROM fact_trade AS ft
        WHERE ft.is_pregame = 1 AND ft.minutes_before_kickoff <= {m[0]}
        GROUP BY ft.game_key, interval_idx
    """)
    df = _num(df, ["volume_usd", "trades", "interval_idx"]).dropna(subset=["interval_idx"])
    df["interval_idx"] = df["interval_idx"].astype(int)
    df["game_key"] = df["game_key"].astype(int)
    return df


# --------------------------------------------------------------------------- trading
NEAR_CERTAIN = 0.98  # after kickoff, a trade at or beyond this price is treated as "result already known"
SIZE_BINS = ["< $1", "$1–10", "$10–100", "$100–1k", "$1k–10k", "$10k+"]
PHASES = ["Pregame", "After kickoff, live", "After kickoff, near-certain price"]


@st.cache_data(ttl=TTL, show_spinner="Summarizing trades…")
def trade_breakdown() -> pd.DataFrame:
    """One small table that powers the phase, size, side, and winner/loser charts."""
    hi, lo = NEAR_CERTAIN, round(1 - NEAR_CERTAIN, 4)
    df = q(f"""
        SELECT g.season, g.is_playoff, o.is_winner, ft.side,
               CASE WHEN ft.is_pregame = 1 THEN 'Pregame'
                    WHEN ft.price >= {hi} OR ft.price <= {lo} THEN 'After kickoff, near-certain price'
                    ELSE 'After kickoff, live' END AS phase,
               CASE WHEN ft.notional_usd < 1 THEN 0
                    WHEN ft.notional_usd < 10 THEN 1
                    WHEN ft.notional_usd < 100 THEN 2
                    WHEN ft.notional_usd < 1000 THEN 3
                    WHEN ft.notional_usd < 10000 THEN 4
                    ELSE 5 END AS size_bin,
               COUNT(*) AS trades, SUM(ft.notional_usd) AS volume_usd
        FROM fact_trade AS ft
        JOIN dim_outcome AS o ON o.outcome_key = ft.outcome_key
        JOIN dim_game AS g ON g.game_key = ft.game_key
        GROUP BY g.season, g.is_playoff, o.is_winner, ft.side, phase, size_bin
    """)
    df = _num(df, ["trades", "volume_usd", "is_winner", "size_bin", "season", "is_playoff"])
    df["size_label"] = df["size_bin"].astype(int).map(dict(enumerate(SIZE_BINS)))
    return df


@st.cache_data(ttl=TTL)
def volume_by_bucket() -> pd.DataFrame:
    df = q("""
        SELECT g.season, g.is_playoff,
               CASE WHEN ft.is_pregame = 1 THEN COALESCE(ko.bucket_label, '7d+') ELSE 'After kickoff' END AS bucket,
               CASE WHEN ft.is_pregame = 1 THEN COALESCE(ko.bucket_order, 99) ELSE -1 END AS bucket_order,
               COUNT(*) AS trades, SUM(ft.notional_usd) AS volume_usd
        FROM fact_trade AS ft
        JOIN dim_game AS g ON g.game_key = ft.game_key
        LEFT JOIN dim_kickoff_offset AS ko ON ko.offset_key = ft.offset_key
        GROUP BY g.season, g.is_playoff, bucket, bucket_order
    """)
    return _num(df, ["trades", "volume_usd", "bucket_order", "season", "is_playoff"])


@st.cache_data(ttl=TTL)
def volume_by_weekday() -> pd.DataFrame:
    df = q("""
        SELECT g.season, g.is_playoff, d.day_of_week, d.is_weekend,
               COUNT(*) AS trades, SUM(ft.notional_usd) AS volume_usd
        FROM fact_trade AS ft
        JOIN dim_game AS g ON g.game_key = ft.game_key
        JOIN dim_date AS d ON d.date_key = ft.trade_date_key
        GROUP BY g.season, g.is_playoff, d.day_of_week, d.is_weekend
    """)
    return _num(df, ["trades", "volume_usd", "season", "is_playoff", "is_weekend"])


# --------------------------------------------------------------------------- traders
@st.cache_data(ttl=TTL, show_spinner="Profiling wallets…")
def wallet_profiles(season_list: tuple, playoff_clause: str) -> pd.DataFrame:
    """One row per wallet with the signals used for concentration and bot checks.

    gap = seconds since the wallet's previous trade. A "hop" is a trade placed within
    N seconds of the previous one on a DIFFERENT game, which humans rarely do repeatedly.
    """
    s = in_list(season_list)
    df = q(f"""
        WITH t AS (
            SELECT ft.wallet_key, ft.game_key, ft.notional_usd,
                   TIMESTAMPDIFF(SECOND,
                       LAG(ft.traded_at_utc) OVER (PARTITION BY ft.wallet_key ORDER BY ft.traded_at_utc, ft.trade_key),
                       ft.traded_at_utc) AS gap_s,
                   LAG(ft.game_key) OVER (PARTITION BY ft.wallet_key ORDER BY ft.traded_at_utc, ft.trade_key) AS prev_game
            FROM fact_trade AS ft JOIN dim_game AS g ON g.game_key = ft.game_key
            WHERE g.season IN ({s}) {playoff_clause}
        )
        SELECT t.wallet_key, w.proxy_wallet,
               COUNT(*) AS trades, COUNT(DISTINCT t.game_key) AS games, SUM(t.notional_usd) AS volume_usd,
               AVG(t.notional_usd) AS avg_notional, STDDEV_POP(t.notional_usd) AS sd_notional,
               SUM(t.notional_usd <= 1.01) AS size_le_1, SUM(t.notional_usd <= 5) AS size_le_5,
               SUM(t.gap_s <= 5  AND t.prev_game <> t.game_key) AS hop_5,
               SUM(t.gap_s <= 10 AND t.prev_game <> t.game_key) AS hop_10,
               SUM(t.gap_s <= 30 AND t.prev_game <> t.game_key) AS hop_30
        FROM t JOIN dim_wallet AS w ON w.wallet_key = t.wallet_key
        GROUP BY t.wallet_key, w.proxy_wallet
    """)
    df = _num(df, [c for c in df.columns if c != "proxy_wallet"])
    return df.fillna({c: 0 for c in ["hop_5", "hop_10", "hop_30", "size_le_1", "size_le_5", "sd_notional"]})


@st.cache_data(ttl=TTL)
def weekly_wallets() -> pd.DataFrame:
    new = q("""
        SELECT DATE(first_seen_utc - INTERVAL WEEKDAY(first_seen_utc) DAY) AS week_start, COUNT(*) AS new_wallets
        FROM dim_wallet GROUP BY week_start
    """)
    active = q("""
        SELECT DATE(traded_at_utc - INTERVAL WEEKDAY(traded_at_utc) DAY) AS week_start,
               COUNT(DISTINCT wallet_key) AS active_wallets
        FROM fact_trade GROUP BY week_start
    """)
    new["week_start"] = pd.to_datetime(new["week_start"])
    active["week_start"] = pd.to_datetime(active["week_start"])
    df = active.merge(new, on="week_start", how="outer")
    df = _num(df, ["new_wallets", "active_wallets"]).fillna({"new_wallets": 0, "active_wallets": 0})
    df = df.sort_values("week_start")
    # NFL season year: weeks from August onward belong to that year's season
    df["season"] = np.where(df["week_start"].dt.month >= 8, df["week_start"].dt.year, df["week_start"].dt.year - 1)
    return df


@st.cache_data(ttl=TTL, show_spinner="Computing approximate profit…")
def wallet_season_pnl() -> pd.DataFrame:
    """Approximate profit per wallet per season, measured against settlement (fees ignored).

    BUY earns (settlement - price) x shares; SELL earns (price - settlement) x shares.
    For a wallet that buys and later sells the same token, this nets to (sell - buy) x shares.
    """
    df = q("""
        SELECT ft.wallet_key, w.proxy_wallet, g.season,
               SUM(CASE WHEN ft.side = 'BUY' THEN (o.settlement_price - ft.price) * ft.size_shares
                        ELSE (ft.price - o.settlement_price) * ft.size_shares END) AS pnl_usd,
               SUM(ft.notional_usd) AS volume_usd, COUNT(*) AS trades, COUNT(DISTINCT ft.game_key) AS games
        FROM fact_trade AS ft
        JOIN dim_outcome AS o ON o.outcome_key = ft.outcome_key
        JOIN dim_game AS g ON g.game_key = ft.game_key
        JOIN dim_wallet AS w ON w.wallet_key = ft.wallet_key
        WHERE o.settlement_price IS NOT NULL
        GROUP BY ft.wallet_key, w.proxy_wallet, g.season
    """)
    return _num(df, ["pnl_usd", "volume_usd", "trades", "games", "season"])
