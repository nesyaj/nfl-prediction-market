"""Run the feature SQL library against a source and return one DataFrame per query.

    gold   RDS MySQL, one READ ONLY consistent-snapshot transaction (authoritative)
    local  gold-shaped tables rebuilt from local bronze, loaded into in-memory DuckDB (dev and tests)

Both return the same query outputs with the same dtypes: integers as int64, sums as float64, times as
timezone-naive UTC. reference_totals keeps the exact decimal notional as a string for validation V1.
"""

from decimal import Decimal

import pandas as pd

from pipeline.features import queries

INT_COLUMNS = {"is_home_team", "is_pregame", "week", "trades", "pre_trades", "games", "wallets_all",
               "wallets_pre", "pregame_trades", "sell_trades", "wallets", "wallet_games"}


def _is_count(name):
    return name in INT_COLUMNS or name.startswith("n_")


def _normalize(df):
    for c in df.columns:
        s = df[c]
        if s.dtype == object and len(s.dropna()) and isinstance(s.dropna().iloc[0], Decimal):
            s = df[c] = s.astype(float)
        if _is_count(c) or str(s.dtype).startswith(("int", "Int", "uint")):
            df[c] = s.astype("int64") if not s.isna().any() else s.astype("Int64")
        elif str(s.dtype) == "bool":
            df[c] = s.astype("int64")
        elif str(s.dtype).startswith("datetime64") and getattr(s.dt, "tz", None) is not None:
            df[c] = s.dt.tz_convert("UTC").dt.tz_localize(None)
    return df


# Deterministic row order, so every floating-point step in derive.py sums in the same order on
# every run and on both sources (V8 repeatability needs bit-identical results).
SORT_KEYS = {
    "wallet_activity": ["proxy_wallet"],
    "wallet_game_token": ["proxy_wallet", "game_id", "is_home_team"],
    "wallet_week": ["proxy_wallet", "week"],
    "market_context": ["game_id"],
    "trade_rows": None,                        # all columns
    "wallet_close_drift": ["proxy_wallet"],
}


def _finish(frames):
    ref = frames["reference_totals"]
    for c in ref.columns:
        if c != "notional_usd":
            ref[c] = ref[c].astype("int64")
    ref["notional_usd"] = ref["notional_usd"].map(lambda x: str(Decimal(str(x)).quantize(Decimal("0.000001"))))
    for name, df in frames.items():
        if name != "reference_totals":
            df = _normalize(df)
            keys = SORT_KEYS[name] or list(df.columns)
            frames[name] = df.sort_values(keys, na_position="first", kind="mergesort").reset_index(drop=True)
    return frames


# ------------------------------------------------------------------ gold (RDS MySQL)

def run_gold(params):
    from pipeline.silver.rds_load import create_rds_engine

    engine = create_rds_engine()
    raw = engine.raw_connection()
    frames = {}
    try:
        cur = raw.cursor()
        cur.execute("SET SESSION TRANSACTION READ ONLY")
        cur.execute("SET time_zone = '+00:00'")
        cur.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT")
        cur.execute("SELECT VERSION(), NOW(6)")
        version, read_at = cur.fetchone()
        for name in queries.QUERIES:
            cur.execute(queries.compose(name, params.get("week_step", 1)), params)
            cols = [d[0] for d in cur.description]
            frames[name] = pd.DataFrame(list(cur.fetchall()), columns=cols)
        raw.rollback()                                  # read-only: nothing to commit
        cur.close()
    finally:
        raw.close()
        engine.dispose()
    meta = {"source": "gold", "server_version": str(version), "read_at_db": str(read_at)}
    return _finish(frames), meta


# ------------------------------------------------------------------ local (DuckDB on rebuilt tables)

DUCKDB_TYPES = {
    "fact_trade": {"size_shares": "DECIMAL(20,6)", "price": "DECIMAL(7,6)", "notional_usd": "DECIMAL(20,6)"},
    "dim_outcome": {"settlement_price": "DECIMAL(7,6)"},
    "fact_checkpoint_price": {"implied_prob": "DECIMAL(7,6)"},
}


def load_duckdb(tables):
    import duckdb

    con = duckdb.connect()
    con.execute("CREATE SCHEMA gold")
    for name, df in tables.items():
        con.register(f"src_{name}", df)
        casts = DUCKDB_TYPES.get(name, {})
        cols = ", ".join(f"CAST({c} AS {casts[c]}) AS {c}" if c in casts else c for c in df.columns)
        con.execute(f"CREATE TABLE gold.{name} AS SELECT {cols} FROM src_{name}")
        con.unregister(f"src_{name}")
    return con


def run_duckdb(con, params):
    return _finish({name: con.execute(queries.render_duckdb(name, params)).df() for name in queries.QUERIES})


def run_local(params, extract_dir=None):
    from pipeline.features.local_source import build_gold_tables

    tables, meta = build_gold_tables(extract_dir)
    con = load_duckdb(tables)
    try:
        return run_duckdb(con, params), meta
    finally:
        con.close()
