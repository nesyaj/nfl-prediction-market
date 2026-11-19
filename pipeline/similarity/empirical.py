"""Empirical null-model quantities (docs/analytics/similarity.md section 4.1). Used from C3.

All functions take obs with shape (n,) and null draws with shape (R, n) (one row per draw).

    midrank_percentile   (#{null < obs} + 0.5 #{null = obs}) / R        where obs sits; descriptive
    upper_tail_p         (1 + #{null >= obs}) / (R + 1)                  never 0; ties count against obs
    mc_standard_error    sd(null, ddof=1) / sqrt(R)                      simulation uncertainty of the null mean
    lift                 obs / null mean, NaN when the null mean is 0

The percentile and the p-value are different quantities: in general p != 1 - percentile.
"""

import math
from fractions import Fraction

import numpy as np


def _shapes(obs, null):
    obs = np.asarray(obs, dtype=float)
    null = np.asarray(null, dtype=float)
    if null.ndim != 2 or obs.ndim != 1 or null.shape[1] != obs.shape[0]:
        raise ValueError(f"expected obs (n,) and null (R, n); got {obs.shape} and {null.shape}")
    if null.shape[0] < 1:
        raise ValueError("need at least one null draw")
    return obs, null


def midrank_percentile(obs, null):
    obs, null = _shapes(obs, null)
    less = (null < obs).sum(axis=0)
    equal = (null == obs).sum(axis=0)
    return (less + 0.5 * equal) / null.shape[0]


def upper_tail_p(obs, null):
    obs, null = _shapes(obs, null)
    return (1 + (null >= obs).sum(axis=0)) / (null.shape[0] + 1)


def mc_standard_error(null):
    null = np.asarray(null, dtype=float)
    if null.shape[0] < 2:
        raise ValueError("need at least two draws for a standard error")
    return null.std(axis=0, ddof=1) / math.sqrt(null.shape[0])


def lift(obs, null_mean):
    obs = np.asarray(obs, dtype=float)
    null_mean = np.asarray(null_mean, dtype=float)
    out = np.full(obs.shape, np.nan)
    np.divide(obs, null_mean, out=out, where=null_mean > 0)
    return out


def min_attainable_p(draws):
    return 1.0 / (draws + 1)


def p_value_mc_se(p, draws):
    """Monte Carlo standard error of an empirical p-value."""
    return math.sqrt(p * (1 - p) / draws)


def population_test(observed, null_values):
    """Population-level comparison of one statistic with its null distribution (similarity.md 4.3)."""
    v = np.asarray(null_values, dtype=float)
    R = len(v)
    mean = float(v.mean())
    sd = float(v.std(ddof=1)) if R > 1 else 0.0
    p = (1 + int((v >= observed).sum())) / (R + 1)
    return {"observed": float(observed), "null_mean": mean, "null_sd": sd,
            "null_q025": float(np.percentile(v, 2.5)), "null_q975": float(np.percentile(v, 97.5)),
            "ratio": float(observed / mean) if mean > 0 else None,
            "standardized_difference": float((observed - mean) / sd) if sd > 0 else None,
            "p_upper": p, "p_mc_se": p_value_mc_se(p, R), "p_min_attainable": min_attainable_p(R),
            "draws": R}


def draws_needed_for_bh(n_tests, q=0.05):
    """Smallest R for which the minimum attainable p (1 / (R + 1)) can pass the strictest
    Benjamini-Hochberg threshold q / n_tests."""
    return math.ceil(Fraction(n_tests) / Fraction(str(q))) - 1
