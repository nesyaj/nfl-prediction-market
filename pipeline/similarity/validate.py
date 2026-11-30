"""VC10 checks for wallet_similarity.parquet: structure, cohort flags, NULL rules, ranges, logic."""

import numpy as np

from pipeline.similarity import params, registry


def _check(results, name, actual, expected, passed=None, detail=""):
    ok = (actual == expected) if passed is None else bool(passed)
    results.append({"check": name, "actual": actual, "expected": expected, "passed": ok, "detail": detail})


def validate(df, ref, draws, min_degree=None):
    min_degree = params.SIM["min_degree"] if min_degree is None else min_degree
    r = []
    _check(r, "VC10 one row per in-scope wallet", len(df), ref["wallets"])
    _check(r, "VC10 proxy_wallet unique", int(df.proxy_wallet.duplicated().sum()), 0)
    _check(r, "VC10 columns match the registry", list(df.columns), registry.columns())
    entries = {e["name"]: e for e in registry.entries(draws)}
    for w in params.WINDOWS:
        cohort = df[f"in_sim_cohort_{w}"] == 1
        _check(r, f"VC10 cohort flag = degree >= {min_degree} ({w})",
               int((cohort != (df[f"sim_degree_{w}"] >= min_degree)).sum()), 0)
        for name, e in entries.items():
            if e["window"] != w or e["support"] == "":
                continue
            isnull = df[name].isna()
            if name.startswith("sim_lift_"):
                null_mean = df[name.replace("sim_lift_", "sim_null_topk_")]
                expected_null = ~cohort | ~(null_mean > 0)
            else:
                expected_null = ~cohort
            _check(r, f"VC10 NULL exactly outside support: {name}", int((isnull != expected_null).sum()), 0)
            v = df.loc[~isnull, name].astype(float).to_numpy()
            bad = int((~np.isfinite(v)).sum())
            if e["min"] is not None:
                bad += int((v < e["min"] - 1e-12).sum())
            if e["max"] is not None:
                bad += int((v > e["max"] + 1e-12).sum())
            _check(r, f"VC10 range: {name}", bad, 0)
        c = df[cohort]
        chain = ((c[f"sim_n_identical_{w}"] <= c[f"sim_n_neighbours_{w}"])
                 & (c[f"sim_n_neighbours_{w}"] <= c[f"sim_coparticipants_{w}"])
                 & (c[f"sim_coparticipants_{w}"] <= c[f"sim_n_share_any_{w}"]))
        _check(r, f"VC10 identical <= neighbours <= coparticipants <= share_any ({w})", int((~chain).sum()), 0)
        _check(r, f"VC10 top-k <= max Jaccard ({w})",
               int((c[f"sim_topk_jaccard_{w}"] > c[f"sim_max_jaccard_{w}"] + 1e-15).sum()), 0)
        for x in registry.NULL_MODELS:
            lift = c[f"sim_lift_{x}_{w}"]
            recomputed = c[f"sim_topk_jaccard_{w}"] / c[f"sim_null_topk_{x}_{w}"]
            ok = lift.isna() | (np.abs(lift - recomputed) <= 1e-12)
            _check(r, f"VC10 lift = top-k / null mean ({x}, {w})", int((~ok).sum()), 0)
    _check(r, "VC10 pregame cohort is a subset of the all-trade cohort",
           int(((df.in_sim_cohort_pre == 1) & (df.in_sim_cohort_all == 0)).sum()), 0)
    _check(r, "VC10 pregame degree <= all-trade degree", int((df.sim_degree_pre > df.sim_degree_all).sum()), 0)
    return r


def null_shares(df):
    return {c: round(float(df[c].isna().mean()), 6) for c in df.columns if c != "proxy_wallet"}
