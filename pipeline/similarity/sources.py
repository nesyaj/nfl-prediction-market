"""Read the wallet x market incidence (Q10) and the scope reference totals (Phase B Q9).

    gold   RDS MySQL, one READ ONLY consistent-snapshot transaction (authoritative)
    local  gold-shaped tables rebuilt from local bronze + the validated graph extract, in DuckDB

Q10 is appended to the Phase B scope CTE (q0_scope_trades.sql), so the scope is defined once.
Phase B modules are reused as-is (read_sql, inline_params, local rebuild, DuckDB loader); none
is modified.
"""

from decimal import Decimal
from pathlib import Path

import pandas as pd

from pipeline.features import queries as fq

SQL_DIR = Path(__file__).resolve().parents[2] / "sql" / "analytics" / "similarity"
Q10_FILE = "q10_wallet_market.sql"
WALLET_MARKET_COLUMNS = ["proxy_wallet", "game_id", "week", "trades", "pre_trades"]
REFERENCE_INT_COLUMNS = ["trades", "pregame_trades", "sell_trades", "wallets", "games", "wallet_games"]


def compose_wallet_market():
    """Q0 scope CTE + Q10 body (MySQL dialect, %(name)s placeholders)."""
    return fq.read_sql(fq.SCOPE_FILE).rstrip() + "\n" + (SQL_DIR / Q10_FILE).read_text()


def compose_reference_totals():
    return fq.compose("reference_totals")


def to_duckdb(sql, params):
    """Inline parameters (values from params.py, not users), drop comments, transpile to DuckDB."""
    import sqlglot

    sql = fq.inline_params(sql, params)
    sql = "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))
    return sqlglot.transpile(sql, read="mysql", write="duckdb")[0]


def sql_params(scope):
    return {k: scope[k] for k in ("season", "game_type", "week_min", "week_max")}


def normalize(wallet_market, reference):
    """Same dtypes and deterministic row order from both sources."""
    wm = wallet_market[WALLET_MARKET_COLUMNS].copy()
    wm["proxy_wallet"] = wm["proxy_wallet"].astype(str)
    wm["game_id"] = wm["game_id"].astype(str)
    for c in ("week", "trades", "pre_trades"):
        wm[c] = wm[c].map(lambda v: int(v) if isinstance(v, Decimal) else v).astype("int64")
    wm = wm.sort_values(["proxy_wallet", "game_id"], kind="mergesort").reset_index(drop=True)

    ref = reference.iloc[0].to_dict()
    out = {c: int(ref[c]) for c in REFERENCE_INT_COLUMNS}
    out["notional_usd"] = str(Decimal(str(ref["notional_usd"])).quantize(Decimal("0.000001")))
    return wm, out


def run_gold(scope):
    from pipeline.silver.rds_load import create_rds_engine

    params = sql_params(scope)
    engine = create_rds_engine()
    raw = engine.raw_connection()
    try:
        cur = raw.cursor()
        cur.execute("SET SESSION TRANSACTION READ ONLY")
        cur.execute("SET time_zone = '+00:00'")
        cur.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT")
        cur.execute("SELECT VERSION(), NOW(6)")
        version, read_at = cur.fetchone()
        frames = {}
        for name, sql in (("wallet_market", compose_wallet_market()),
                          ("reference_totals", compose_reference_totals())):
            cur.execute(sql, params)
            cols = [d[0] for d in cur.description]
            frames[name] = pd.DataFrame(list(cur.fetchall()), columns=cols)
        raw.rollback()                                  # read-only: nothing to commit
        cur.close()
    finally:
        raw.close()
        engine.dispose()
    wm, ref = normalize(frames["wallet_market"], frames["reference_totals"])
    return wm, ref, {"source": "gold", "server_version": str(version), "read_at_db": str(read_at)}


def run_duckdb(con, scope):
    params = sql_params(scope)
    wm = con.execute(to_duckdb(compose_wallet_market(), params)).df()
    ref = con.execute(to_duckdb(compose_reference_totals(), params)).df()
    return normalize(wm, ref)


def run_local(scope, extract_dir=None):
    from pipeline.features.local_source import build_gold_tables
    from pipeline.features.sources import load_duckdb

    tables, meta = build_gold_tables(extract_dir)
    con = load_duckdb(tables)
    try:
        wm, ref = run_duckdb(con, scope)
    finally:
        con.close()
    return wm, ref, {"source": "local", **{k: v for k, v in meta.items() if k != "source"}}
