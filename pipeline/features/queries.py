"""Parameterized SQL library for the trader features (sql/analytics/features/).

Each query file is appended to the Q0 scope CTE, so the scope filter exists in exactly one place.
Files are written for MySQL 8 with PyMySQL named parameters (%(name)s). For local development and
tests the same text is rendered for DuckDB (parameters inlined, then transpiled with sqlglot).
"""

import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

SQL_DIR = Path(__file__).resolve().parents[2] / "sql" / "analytics" / "features"
SCOPE_FILE = "q0_scope_trades.sql"

# name -> file. Run order does not matter; all run inside one snapshot.
QUERIES = {
    "wallet_activity": "q1_wallet_activity.sql",
    "wallet_game_token": "q2_wallet_game_token.sql",
    "wallet_week": "q3_wallet_week.sql",
    "market_context": "q5_market_context.sql",
    "trade_rows": "q6_trade_rows.sql",
    "wallet_close_drift": "q7_wallet_close_drift.sql",
    "reference_totals": "q9_reference_totals.sql",
}

PARAM_RE = re.compile(r"%\((\w+)\)s")


def read_sql(file_name):
    return (SQL_DIR / file_name).read_text()


def compose(name):
    """Q0 CTE + query body, MySQL dialect with %(name)s placeholders."""
    return read_sql(SCOPE_FILE).rstrip() + "\n" + read_sql(QUERIES[name])


def required_params(sql):
    return sorted(set(PARAM_RE.findall(sql)))


def _literal(value):
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, Decimal)):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, (datetime, date)):
        return f"'{value.isoformat(sep=' ') if isinstance(value, datetime) else value.isoformat()}'"
    if isinstance(value, str):
        if "'" in value:
            raise ValueError(f"Refusing to inline a string with a quote: {value!r}")
        return f"'{value}'"
    raise TypeError(f"Cannot inline parameter of type {type(value)}")


def inline_params(sql, params):
    missing = [p for p in required_params(sql) if p not in params]
    if missing:
        raise KeyError(f"Missing SQL parameters: {missing}")
    return PARAM_RE.sub(lambda m: _literal(params[m.group(1)]), sql)


def render_duckdb(name, params):
    """Same query for DuckDB: parameters inlined (values come from params.py, not users), then transpiled."""
    import sqlglot

    sql = inline_params(compose(name), params)
    sql = "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))
    return sqlglot.transpile(sql, read="mysql", write="duckdb")[0]
