"""Validation for the wallet feature table (catalog section 5): structure, V1, V2, V4, V8.

Each check returns {"check", "passed", "actual", "expected", "detail"}. The extract writes a
manifest with status "validated" only when every check passes. V5, V6, V9, V10 are analysis-level
checks for Phase D (feature_validation.md), not run-blocking.
"""

from decimal import Decimal

import numpy as np
import pandas as pd

from pipeline.features import registry

NOTIONAL_TOLERANCE = 0.01


def _check(results, name, actual, expected, passed=None, detail=""):
    ok = (actual == expected) if passed is None else bool(passed)
    results.append({"check": name, "passed": ok, "actual": actual, "expected": expected, "detail": detail})


def structure(df, ref):
    r = []
    names = registry.columns()
    _check(r, "registry names unique", len(set(names)), len(names))
    _check(r, "columns not in registry", sorted(set(df.columns) - set(names)), [])
    _check(r, "registry entries missing from table", sorted(set(names) - set(df.columns)), [])
    bad = [f.name for f in registry.FEATURES
           if f.unit not in registry.UNITS or f.set not in registry.SETS or f.role not in registry.ROLES
           or (f.support and f.support not in names)]
    _check(r, "registry units, sets, roles, supports valid", bad, [])
    _check(r, "one row per proxy_wallet", int(df.proxy_wallet.duplicated().sum()), 0)
    _check(r, "rows = wallets in scope (gold)", len(df), int(ref["wallets"]))
    return r


def reconciliation(df, ref):
    """V1: sums over wallets equal gold totals for the same scope and snapshot."""
    r = []
    _check(r, "V1 sum n_trades = gold trades", int(df.n_trades.sum()), int(ref["trades"]))
    _check(r, "V1 sum n_pre = gold pregame trades", int(df.n_pre.sum()), int(ref["pregame_trades"]))
    _check(r, "V1 sum n_sell = gold SELL trades", int(df.n_sell.sum()), int(ref["sell_trades"]))
    _check(r, "V1 sum n_games = gold wallet-game rows", int(df.n_games.sum()), int(ref["wallet_games"]))
    _check(r, "V1 n_buy + n_sell = n_trades (every wallet)", int(((df.n_buy + df.n_sell) != df.n_trades).sum()), 0)
    _check(r, "V1 n_pre + n_post = n_trades (every wallet)", int(((df.n_pre + df.n_post) != df.n_trades).sum()), 0)
    total = float(df.total_notional_usd.sum())
    exact = float(Decimal(ref["notional_usd"]))
    _check(r, "V1 sum notional = gold notional (+/- $0.01)", round(total, 6), ref["notional_usd"],
           passed=abs(total - exact) <= NOTIONAL_TOLERANCE)
    diff = (df.buy_notional_usd + df.sell_notional_usd - df.total_notional_usd).abs().max()
    _check(r, "V1 BUY + SELL notional = total (every wallet, +/- $0.01)", round(float(diff), 6), 0.0,
           passed=diff <= NOTIONAL_TOLERANCE)
    return r


def ranges(df, scope):
    """V2: values inside the registry range; no infinities."""
    r = []
    week_cols = {"first_week", "last_week"}
    for f in registry.FEATURES:
        if f.name not in df or f.unit in ("id", "label"):
            continue
        s = pd.to_numeric(df[f.name], errors="coerce")
        lo = scope["week_min"] if f.name in week_cols else f.min
        hi = scope["week_max"] if f.name in week_cols else f.max
        n_inf = int(np.isinf(s).sum())
        below = int((s < lo - 1e-9).sum()) if lo is not None else 0
        above = int((s > hi + 1e-9).sum()) if hi is not None else 0
        if n_inf or below or above:
            _check(r, f"V2 range {f.name}", {"inf": n_inf, "below": below, "above": above}, "all in range", passed=False,
                   detail=f"range [{lo}, {hi}]")
    _check(r, "V2 every registered value in range, no inf", len([c for c in r if not c["passed"]]), 0)
    return r


def supports(df):
    """V4: a feature is NULL exactly when its support is below support_min; indicators agree."""
    r = []
    for f in registry.FEATURES:
        if not f.support or f.role not in ("feature", "indicator"):
            continue
        undefined = df[f.support] < f.support_min
        isnull = df[f.name].isna()
        null_when_defined = int((isnull & ~undefined).sum())
        value_when_undefined = int((~isnull & undefined).sum())
        _check(r, f"V4 {f.name} NULL iff {f.support} < {f.support_min}",
               {"value_when_undefined": value_when_undefined, "null_when_defined": null_when_defined},
               {"value_when_undefined": 0, "null_when_defined": 0},
               passed=(value_when_undefined == 0 and null_when_defined == 0))
    for flag, support in (("has_pre", "n_pre"), ("has_post", "n_post"), ("has_sell", "n_sell"), ("has_gaps", "n_gaps")):
        _check(r, f"V4 {flag} = ({support} > 0)", int((df[flag] != (df[support] > 0).astype(int)).sum()), 0)
    _check(r, "V4 has_multi_week = (weeks_active > 1)", int((df.has_multi_week != (df.weeks_active > 1).astype(int)).sum()), 0)
    always = [f.name for f in registry.FEATURES if not f.support and f.role != "key" and f.unit != "label"]
    _check(r, "V4 always-defined columns have no NULLs", sorted(c for c in always if df[c].isna().any()), [])
    return r


def cohorts(df, cohort, sensitivity):
    r = []
    exp = int(((df.n_trades >= cohort["min_trades"]) & (df.n_games >= cohort["min_games"])).sum())
    _check(r, "cohort flag matches rule", int(df.in_cohort.sum()), exp)
    exp_s = int(((df.n_trades >= sensitivity["min_trades"]) & (df.n_games >= sensitivity["min_games"])).sum())
    _check(r, "sensitivity cohort flag matches rule", int(df.in_cohort_sensitivity.sum()), exp_s)
    _check(r, "sensitivity cohort is a subset of the cohort",
           int(((df.in_cohort_sensitivity == 1) & (df.in_cohort == 0)).sum()), 0)
    return r


def null_shares(df):
    """Reported in the manifest (not a pass/fail check)."""
    out = {}
    cohort = df[df.in_cohort == 1]
    for f in registry.FEATURES:
        if f.role in ("feature", "indicator"):
            out[f.name] = {"all": round(float(df[f.name].isna().mean()), 4),
                           "cohort": round(float(cohort[f.name].isna().mean()), 4) if len(cohort) else None}
    return out


def validate(df, ref, scope, cohort, sensitivity):
    checks = structure(df, ref)
    if any(not c["passed"] for c in checks):
        return checks                      # later checks assume the structure is right
    for block in (reconciliation(df, ref), ranges(df, scope), supports(df), cohorts(df, cohort, sensitivity)):
        checks += block
    return checks
