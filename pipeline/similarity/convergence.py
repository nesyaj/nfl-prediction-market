"""Null-model mixing and Monte Carlo tolerances (docs/analytics/similarity.md section 4.2, VC7).

Mixing: pilot draws at curveball multipliers c in {5, 10, 20, 40}. c is accepted when every monitored
statistic agrees between c and 2c within tolerance. The smallest accepted c, not below 10, is used.

Monte Carlo: after the main draws, per-wallet and population uncertainty must meet fixed tolerances.
"""

import math
from statistics import NormalDist

import numpy as np

from pipeline.similarity import params

PILOT_MULTIPLIERS = (5, 10, 20, 40)
MIN_MULTIPLIER = 10
MIX_TOL = {"mean_abs": 0.002, "count_rel": 0.01, "perturbation_abs": 0.005}
MC_TOL = {"se_p95": 0.005, "lift_rel_se": 0.02, "lift_rel_se_share": 0.95, "pop_lift_halfwidth": 0.002}
COUNT_STATS = ("identical_wallets", "neighbour_pairs")


def _values(stats, key):
    v = np.array([s[key] for s in stats], dtype=float)
    return v[~np.isnan(v)] if key != "perturbation" else v


def _mean_se(v):
    if len(v) == 0:
        return float("nan"), float("nan")
    return float(v.mean()), float(v.std(ddof=1) / math.sqrt(len(v))) if len(v) > 1 else 0.0


MIXING_RULES = ("two_se", "bonferroni")
Z_DECIMALS = 6


def z_multiplier(rule, n_se_stats):
    """two_se: the original D-028 rule (2 combined SE per statistic). bonferroni: D-029 A1 (default), which
    controls the chance of a false failure across the n SE-based statistics of one comparison at 5%."""
    if rule == "two_se":
        return 2.0
    if rule == "bonferroni":
        # Rounded to 6 decimals: inv_cdf depends on the platform math library, and its last bit differed
        # between macOS / Python 3.13 and Linux / Python 3.10 (similarity.md 14.1). The rounded value is
        # identical everywhere; the change (< 1e-6) is far below any observed pass margin.
        return round(NormalDist().inv_cdf(1 - 0.05 / (2 * max(n_se_stats, 1))), Z_DECIMALS)
    raise ValueError(f"rule must be one of {MIXING_RULES}")


def compare(stats_a, stats_b, rule=None):
    """Statistic-by-statistic comparison of two pilot multipliers."""
    out = []
    keys = [k for k in stats_a[0] if k.startswith("mean_topk")] + list(COUNT_STATS) + ["perturbation"]
    z = z_multiplier(rule or params.NULLS["mixing_rule"], len(keys) - 1)
    for key in keys:
        (ma, sa), (mb, sb) = _mean_se(_values(stats_a, key)), _mean_se(_values(stats_b, key))
        if math.isnan(ma) or math.isnan(mb):
            continue
        combined = math.sqrt(sa ** 2 + sb ** 2)
        diff = mb - ma
        if key == "perturbation":
            tol = MIX_TOL["perturbation_abs"]
            ok = abs(diff) <= tol
        elif key in COUNT_STATS:
            base = max(abs(ma), 1e-12)
            tol = max(MIX_TOL["count_rel"], z * combined / base)
            ok = abs(diff) / base <= tol
        else:
            tol = max(MIX_TOL["mean_abs"], z * combined)
            ok = abs(diff) <= tol
        out.append({"statistic": key, "mean_a": ma, "mean_b": mb, "difference": diff,
                    "combined_mc_se": combined, "tolerance": tol,
                    "tolerance_type": "relative" if key in COUNT_STATS else "absolute", "z": z, "passed": bool(ok)})
    return out


def choose_multiplier(pilot, rule=None):
    """pilot: {c: [stats per draw]}. Returns (chosen c or None, {"c_vs_2c": comparisons})."""
    cs = sorted(pilot)
    comparisons, chosen = {}, None
    for a, b in zip(cs, cs[1:]):
        rows = compare(pilot[a], pilot[b], rule)
        comparisons[f"{a}_vs_{b}"] = rows
        if chosen is None and a >= MIN_MULTIPLIER and b == 2 * a and all(r["passed"] for r in rows):
            chosen = a
    return chosen, comparisons


def mc_checks(obs_topk, null_topk):
    """Monte Carlo tolerances for the main draws. null_topk has shape (R, n)."""
    R = null_topk.shape[0]
    mu = null_topk.mean(axis=0)
    se = null_topk.std(axis=0, ddof=1) / math.sqrt(R)
    rel = np.divide(se, mu, out=np.full(mu.shape, np.inf), where=mu > 0)
    draw_means = null_topk.mean(axis=1)
    m = float(draw_means.mean())
    lift = float(obs_topk.mean() / m) if m > 0 else float("nan")
    hw = 1.96 * lift * float(draw_means.std(ddof=1) / math.sqrt(R)) / m if m > 0 else float("nan")
    values = {"draws": R, "se_p95": float(np.percentile(se, 95)), "se_median": float(np.median(se)),
              "se_max": float(se.max()), "lift_rel_se_share_ok": float((rel <= MC_TOL["lift_rel_se"]).mean()),
              "population_lift": lift, "population_lift_halfwidth_95": hw}
    checks = [
        ("per-wallet null mean SE, 95th percentile", values["se_p95"], f"<= {MC_TOL['se_p95']}",
         values["se_p95"] <= MC_TOL["se_p95"]),
        ("share of wallets with lift relative MC SE <= 0.02", values["lift_rel_se_share_ok"],
         f">= {MC_TOL['lift_rel_se_share']}", values["lift_rel_se_share_ok"] >= MC_TOL["lift_rel_se_share"]),
        ("population lift 95% MC half-width", hw, f"<= {MC_TOL['pop_lift_halfwidth']}",
         (not math.isnan(hw)) and hw <= MC_TOL["pop_lift_halfwidth"]),
    ]
    return values, checks
