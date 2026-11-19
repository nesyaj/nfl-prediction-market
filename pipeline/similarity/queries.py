"""Single-wallet similarity queries in both engines (C4, C5; docs/analytics/similarity.md section 6).

    name               Cypher (graph/cypher/)        SQL (sql/analytics/similarity/, MySQL 8)
    wallet_summary     c1v_wallet_summary            s0_wm_<window> + s_pairs + s1_wallet_summary
    neighbours         c1_neighbours                 s0_wm_<window> + s_pairs + s2_neighbours
    pair_detail        c2_pair_detail                s0_wm_<window> + s3_pair_detail
    neighbour_markets  c3_neighbour_markets          s0_wm_<window> + s_pairs + s4_neighbour_markets

The SQL 'all' window reads gold.agg_wallet_game (same grain as TRADED); the 'pre' window aggregates
gold.fact_trade, because gold has no pregame split at that grain (no schema change, D-028).
Results are normalized (Decimal to float, booleans to int, timestamps dropped) so the two engines can
be compared row for row.
"""

from decimal import Decimal
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CYPHER_DIR = REPO / "graph" / "cypher"
SQL_DIR = REPO / "sql" / "analytics" / "similarity"

QUERIES = {
    "wallet_summary": ("c1v_wallet_summary", ("s_pairs", "s1_wallet_summary")),
    "neighbours": ("c1_neighbours", ("s_pairs", "s2_neighbours")),
    "pair_detail": ("c2_pair_detail", ("s3_pair_detail",)),
    "neighbour_markets": ("c3_neighbour_markets", ("s_pairs", "s4_neighbour_markets")),
}
EXTRA_CYPHER = ("c2s_pair_summary",)
FLOAT_TOL = {"wallet_summary": 1e-12, "neighbours": 1e-12, "pair_detail": 1e-6, "neighbour_markets": 0}


def cypher(name):
    file = QUERIES[name][0] if name in QUERIES else name
    return (CYPHER_DIR / f"{file}.cypher").read_text()


def sql(name, window):
    if window not in ("pre", "all"):
        raise ValueError("window must be 'pre' or 'all'")
    parts = [(SQL_DIR / f"s0_wm_{window}.sql").read_text().rstrip()]
    parts += [(SQL_DIR / f"{p}.sql").read_text().rstrip() for p in QUERIES[name][1]]
    return "\n".join(parts) + "\n"


def sql_duckdb(name, window, params):
    from pipeline.similarity.sources import to_duckdb

    return to_duckdb(sql(name, window), params)


def parameters(window, wallet, scope, sim, other=None):
    p = {"window": window, "wallet": wallet, "other": other or wallet,
         "min_degree": sim["min_degree"], "min_shared": sim["min_shared"], "tau": float(sim["tau"]), "k": sim["k"]}
    p.update({k: scope[k] for k in ("season", "game_type", "week_min", "week_max")})
    return p


def _value(v):
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, bool):
        return int(v)
    if hasattr(v, "item") and not isinstance(v, (str, bytes)):     # numpy scalars
        return v.item()
    return v


def normalize(rows):
    """List of dicts -> list of dicts with comparable plain values; *_utc columns dropped."""
    return [{k: _value(v) for k, v in r.items() if not k.endswith("_utc")} for r in rows]


def compare(name, left, right, tol=None):
    """(equal, detail) for two normalized result lists, row by row in order."""
    tol = FLOAT_TOL[name] if tol is None else tol
    if len(left) != len(right):
        return False, f"row count {len(left)} vs {len(right)}"
    for i, (a, b) in enumerate(zip(left, right)):
        if set(a) != set(b):
            return False, f"row {i}: columns {sorted(a)} vs {sorted(b)}"
        for k in a:
            x, y = a[k], b[k]
            if isinstance(x, float) or isinstance(y, float):
                if x is None or y is None or abs(float(x) - float(y)) > tol:
                    return False, f"row {i} {k}: {x!r} vs {y!r}"
            elif x != y:
                return False, f"row {i} {k}: {x!r} vs {y!r}"
    return True, ""
