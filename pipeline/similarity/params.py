"""Approved parameters for Phase C participation similarity (D-028, docs/analytics/similarity.md).

Every run records the parameters it used. Change values here only with a logged decision; pass
overrides on the command line for sensitivity runs.
"""

from pipeline.features.params import SCOPE  # same scope as Phase B

SIMILARITY_LIBRARY_VERSION = "0.2.1"   # bump when a definition or parameter default changes

WINDOWS = ("pre", "all")

SIM = {
    "min_degree": 3,     # cohort: wallets with at least this many markets in the window
    "min_shared": 3,     # neighbour and co-participant rule: at least this many shared markets
    "k": 5,              # top-k mean Jaccard (sensitivity 3 and 10)
    "tau": 0.5,          # neighbour rule: Jaccard at or above
}
K_SENSITIVITY = (3, 5, 10)

# Null models. D-028, amended by D-029 (approved 2026-11-19): R = 400 and the Bonferroni mixing rule.
# The D-028 settings (R = 200, "two_se") failed VC7 on 2026-11-18 (run trader_similarity_20261118T200901Z_1a6a44).
NULLS = {
    "draws": 400,                 # R (D-029 A2; was 200 under D-028)
    "pilot_draws": 50,            # draws per multiplier in the mixing pilot (5, 10, 20, 40)
    "mixing_rule": "bonferroni",  # D-029 A1; "two_se" is the original D-028 rule
    "mixing_multiplier": 10,      # used only with --skip-pilot (development); the pilot chooses otherwise
    "seed": 20261118,
}
# Independent base seeds for the convergence robustness check (similarity.md 4.5)
ROBUSTNESS_SEEDS = (20261119, 20261120)

BLOCK_ROWS = 1024                 # rows per block in the similarity pass (memory bound, not a result)

# Pair-count thresholds reconciled against the gold-confirmed Phase A profile
PAIR_THRESHOLDS = (1, 2, 3)

__all__ = ["SCOPE", "SIMILARITY_LIBRARY_VERSION", "WINDOWS", "SIM", "K_SENSITIVITY", "NULLS",
           "ROBUSTNESS_SEEDS", "BLOCK_ROWS", "PAIR_THRESHOLDS"]
