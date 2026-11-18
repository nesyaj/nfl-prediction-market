# Builds the Gold star schema in RDS from the Silver tables already loaded there.
#
#   python -m pipeline.gold.build              create Gold tables if needed, then rebuild them
#   python -m pipeline.gold.build --checks     only run the reconciliation checks
#
# Gold is derived data: every run empties the Gold tables and refills them from
# Silver with the SQL in sql/gold/build_gold.sql. Silver is never modified.

import argparse
import re
from pathlib import Path

GOLD_DDL = Path("sql/ddl/gold.sql")
GOLD_BUILD = Path("sql/gold/build_gold.sql")

GOLD_TABLES = (
    "dim_team", "dim_date", "dim_kickoff_offset", "dim_game", "dim_outcome", "dim_wallet",
    "fact_trade", "fact_price", "fact_checkpoint_price", "fact_outcome_result",
    "agg_wallet_game",
)

# Each check is a query that must return 0 when Gold matches Silver.
CHECKS = {
    "every silver game is in dim_game":
        "SELECT (SELECT COUNT(*) FROM silver.game) - (SELECT COUNT(*) FROM dim_game)",
    "every silver token is in dim_outcome":
        "SELECT (SELECT COUNT(*) FROM silver.outcome_token) - (SELECT COUNT(*) FROM dim_outcome)",
    "every silver trade is in fact_trade":
        "SELECT (SELECT COUNT(*) FROM silver.trade) - (SELECT COUNT(*) FROM fact_trade)",
    "every silver price is in fact_price":
        "SELECT (SELECT COUNT(*) FROM silver.price_observation) - (SELECT COUNT(*) FROM fact_price)",
    "every market has exactly 2 outcomes":
        "SELECT COUNT(*) FROM (SELECT market_id FROM dim_outcome GROUP BY market_id "
        "HAVING COUNT(*) <> 2) AS bad",
    "each token's team plays in its game":
        "SELECT COUNT(*) FROM dim_outcome AS o JOIN dim_game AS g ON g.game_key = o.game_key "
        "WHERE o.team_key NOT IN (g.home_team_key, g.away_team_key)",
    "7 checkpoints per outcome":
        "SELECT (SELECT COUNT(*) FROM dim_outcome) * 7 - (SELECT COUNT(*) FROM fact_checkpoint_price)",
    "checkpoint probabilities of the two teams sum to 1":
        "SELECT COUNT(*) FROM (SELECT o.market_id, c.checkpoint_label, SUM(c.implied_prob) AS s "
        "FROM fact_checkpoint_price AS c JOIN dim_outcome AS o ON o.outcome_key = c.outcome_key "
        "WHERE c.implied_prob IS NOT NULL GROUP BY o.market_id, c.checkpoint_label "
        "HAVING ABS(s - 1) > 0.000001) AS bad",
    "trade volume reconciles with fact_outcome_result":
        "SELECT ABS((SELECT COALESCE(SUM(notional_usd), 0) FROM fact_trade) - "
        "(SELECT COALESCE(SUM(volume_usd_total), 0) FROM fact_outcome_result)) > 0.01",
}


def split_sql(text):
    """Split a .sql file into single statements (comments removed)."""
    without_comments = re.sub(r"--[^\n]*", "", text)
    return [part.strip() for part in without_comments.split(";") if part.strip()]


def run_sql_file(connection, path):
    """Execute every statement in one .sql file on an open connection."""
    from sqlalchemy import text

    statements = split_sql(Path(path).read_text(encoding="utf-8"))
    for statement in statements:
        connection.execute(text(statement))
    return len(statements)


def table_counts(connection):
    from sqlalchemy import text

    return {
        name: connection.execute(text(f"SELECT COUNT(*) FROM {name}")).scalar()
        for name in GOLD_TABLES
    }


def run_checks(connection):
    """Return {check name: offending count}; every value should be 0."""
    from sqlalchemy import text

    return {name: int(connection.execute(text(sql)).scalar() or 0) for name, sql in CHECKS.items()}


def build_gold(engine, repo_root, log=print, checks_only=False):
    """Create Gold tables if needed, rebuild them from Silver, then check them.

    Silver lives in the `silver` schema and Gold in the `gold`
    schema on the same RDS server; the SQL files qualify Silver tables as
    silver.<table>.
    """
    from sqlalchemy import text

    with engine.begin() as connection:
        if not checks_only:
            created = run_sql_file(connection, repo_root / GOLD_DDL)
            log(f"Gold DDL: {created} statements (tables created if missing)")
            built = run_sql_file(connection, repo_root / GOLD_BUILD)
            log(f"Gold build: {built} statements run")
        connection.execute(text("USE gold"))  # Gold tables live in the gold schema
        counts = table_counts(connection)
        log("Gold rows: " + ", ".join(f"{k} {v:,}" for k, v in counts.items()))
        results = run_checks(connection)
    failed = {name: value for name, value in results.items() if value}
    for name, value in results.items():
        log(f"{'PASS' if not value else 'FAIL'}  {name}" + (f" ({value})" if value else ""))
    return counts, failed


def main():
    from pipeline.common.run_context import get_logger, new_run_id
    from pipeline.common.settings import REPO_ROOT
    from pipeline.silver.rds_load import create_rds_engine

    parser = argparse.ArgumentParser(description="Build Gold from Silver in RDS")
    parser.add_argument("--checks", action="store_true", help="only run the checks")
    args = parser.parse_args()

    run_id = new_run_id("gold")
    log = get_logger(run_id, REPO_ROOT / "data" / "local" / "logs")
    engine = create_rds_engine()
    try:
        _, failed = build_gold(engine, REPO_ROOT, log=log.info, checks_only=args.checks)
    finally:
        engine.dispose()
    if failed:
        log.error(f"{len(failed)} Gold check(s) failed: {', '.join(failed)}")
        return 1
    log.info("Gold build complete; all checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
