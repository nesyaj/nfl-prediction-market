"""Approved parameters for the trader feature library (docs/analytics/trader_features.md, section 1.2).

Every run records the parameters it used in its manifest. Change values here only with a decision
logged in the catalog; pass overrides on the command line for sensitivity runs.
"""

from decimal import Decimal

FEATURE_LIBRARY_VERSION = "1.0.0"     # bump when a definition, unit, or set assignment changes

SCOPE = {"season": 2026, "game_type": "REG", "week_min": 1, "week_max": 9}

# Cohorts are computed on all in-scope trades (both windows). Approved 2026-11-18.
COHORT = {"min_trades": 5, "min_games": 3}
COHORT_SENSITIVITY = {"min_trades": 10, "min_games": 5}

# Price cut-offs are compared with gold DECIMAL(7,6) prices inside SQL. Decimal values are bound as
# unquoted exact literals (PyMySQL), so the comparison is exact. Approved 2026-11-18.
THRESHOLDS = {
    "fav_cut": Decimal("0.65"),          # pregame BUY at or above = favourite
    "longshot_cut": Decimal("0.35"),     # pregame BUY below = longshot
    "near_cert_cut": Decimal("0.95"),    # post-kickoff trade at or above = near-certain price
    "early_minutes": 1440,      # pregame trade at least this many minutes before kickoff = early
    "close_drift_min_minutes": 60,  # D3 uses pregame BUYs more than this many minutes before kickoff
}
BURST_SECONDS = 10              # gap at or below = burst; sensitivity 60

# Kickoff slots in US/Eastern (S7, S8)
SLOTS = ("TNF", "SUN_EARLY", "SUN_LATE", "SNF", "MNF", "OTHER")
PRIMETIME_SLOTS = ("TNF", "SNF", "MNF")


def sql_params(scope=None, thresholds=None):
    """Named parameters bound into every SQL file."""
    p = dict(SCOPE if scope is None else scope)
    p.update(THRESHOLDS if thresholds is None else thresholds)
    return p
