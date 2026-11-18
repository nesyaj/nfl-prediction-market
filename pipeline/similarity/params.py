"""Approved parameters for Phase C participation similarity (D-028, docs/analytics/similarity.md).

Every run records the parameters it used. Change values here only with a logged decision; pass
overrides on the command line for sensitivity runs.
"""

from pipeline.features.params import SCOPE  # same scope as Phase B

SIMILARITY_LIBRARY_VERSION = "0.1.0"   # bump when a definition or parameter default changes

WINDOWS = ("pre", "all")

SIM = {
    "min_degree": 3,     # cohort: wallets with at least this many markets in the window
    "min_shared": 3,     # neighbour and co-participant rule: at least this many shared markets
    "k": 5,              # top-k mean Jaccard (sensitivity 3 and 10)
    "tau": 0.5,          # neighbour rule: Jaccard at or above
}
K_SENSITIVITY = (3, 5, 10)

# Null models (used from C3; recorded now so every report carries them)
NULLS = {
    "draws": 200,                 # R
    "mixing_multiplier": 10,      # curveball trades per draw = multiplier x rows (per week block for N2)
    "seed": 20261118,
}

BLOCK_ROWS = 1024                 # rows per block in the similarity pass (memory bound, not a result)

# Pair-count thresholds reconciled against the gold-confirmed Phase A profile
PAIR_THRESHOLDS = (1, 2, 3)

__all__ = ["SCOPE", "SIMILARITY_LIBRARY_VERSION", "WINDOWS", "SIM", "K_SENSITIVITY", "NULLS",
           "BLOCK_ROWS", "PAIR_THRESHOLDS"]
