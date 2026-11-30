"""Phase D feature validation: NULL rates, V10 scale leakage, V6 redundancy, V5 temporal stability.

    python -m pipeline.features.phase_d                 # uses config/trader_analysis.yaml
    python -m pipeline.features.phase_d --config other.yaml

Inputs are validated feature runs only (loaded through pipeline.features.dataset). No database
access. Rules (catalog 5.1, 5.2, approved thresholds):

    NULL rates  NULL share per candidate input in the analysis cohort (reported only)
    V10         |Spearman| of every AB feature with log notional, log trades, n_games in the cohort.
                Above scale_report is reported; above scale_propose_move proposes a move to A.
    V6          |Spearman| above `redundancy` between candidate inputs (A and AB) in the cohort is flagged.
    V5          Spearman between weeks 1-5 and 6-9 values, and between odd and even weeks, for wallets of
                the full-season cohort active in both parts. Reported as a finding; never a filter.

Spearman is computed on pairwise-complete rows with average ranks for ties. Because it is rank based,
"log notional" and "notional" give the same value; the log names follow the catalog.

Writes data/local/analysis/phase_d/<full_run_id>/ (manifest.json last). This module computes; the
recommendations and their reasons are in docs/analytics/feature_validation.md.
"""

import argparse
import hashlib
import json
import platform
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from pipeline.features import registry
from pipeline.features.analysis_config import REPO, load_config, scope_of

SCALE_REFERENCES = {"log_notional": "total_notional_usd", "log_trades": "n_trades", "n_games": "n_games"}
SPLIT_PAIRS = {"early_late": ("early", "late"), "odd_even": ("odd", "even")}
MATCHING_PARAMETERS = ("thresholds", "burst_seconds", "cohort", "cohort_sensitivity")


# ------------------------------------------------------------------ helpers

def spearman(x, y):
    """Spearman correlation on rows where both values exist. Returns (rho, n)."""
    m = pd.concat([pd.Series(x).reset_index(drop=True), pd.Series(y).reset_index(drop=True)], axis=1).dropna()
    n = len(m)
    if n < 3:
        return np.nan, n
    a, b = m.iloc[:, 0].astype(float).rank(), m.iloc[:, 1].astype(float).rank()
    if a.std() == 0 or b.std() == 0:
        return np.nan, n
    return float(a.corr(b)), n


def candidate_inputs():
    """Phase B candidate clustering inputs: sets A and AB (features and indicators)."""
    return registry.experiment_inputs("A")


def ab_inputs():
    return registry.experiment_inputs("B")


def set_of(name):
    return registry.BY_NAME[name].set


# ------------------------------------------------------------------ NULL rates

def null_rates(cohort, cols):
    rows = []
    for c in cols:
        f = registry.BY_NAME[c]
        n_null = int(cohort[c].isna().sum())
        rows.append({"feature": c, "set": f.set, "unit": f.unit, "support": f.support or "",
                     "support_min": f.support_min if f.support else None,
                     "n_null": n_null, "null_share": round(n_null / len(cohort), 4)})
    return pd.DataFrame(rows).sort_values(["null_share", "feature"], ascending=[False, True]).reset_index(drop=True)


# ------------------------------------------------------------------ V10 scale leakage

def scale_leakage(cohort, cols, report=0.5, move=0.7):
    rows = []
    for c in cols:
        row = {"feature": c, "set": set_of(c)}
        for label, ref in SCALE_REFERENCES.items():
            rho, n = spearman(cohort[c], cohort[ref])
            row[f"rho_{label}"] = round(rho, 4) if not np.isnan(rho) else None
            row["n"] = n
        vals = [abs(row[f"rho_{k}"]) for k in SCALE_REFERENCES if row[f"rho_{k}"] is not None]
        row["max_abs_rho"] = max(vals) if vals else None
        row["max_with"] = (max(SCALE_REFERENCES, key=lambda k: abs(row[f"rho_{k}"] or 0)) if vals else None)
        top = row["max_abs_rho"] or 0
        row["flag"] = "propose move to A" if top > move else ("report" if top > report else "")
        rows.append(row)
    return pd.DataFrame(rows).sort_values("max_abs_rho", ascending=False, na_position="last").reset_index(drop=True)


# ------------------------------------------------------------------ V6 redundancy

def spearman_matrix(cohort, cols):
    """Pairwise-complete Spearman for every pair of columns."""
    mat = pd.DataFrame(np.eye(len(cols)), index=cols, columns=cols)
    counts = pd.DataFrame(0, index=cols, columns=cols)
    for i, a in enumerate(cols):
        counts.loc[a, a] = int(cohort[a].notna().sum())
        for b in cols[i + 1:]:
            rho, n = spearman(cohort[a], cohort[b])
            mat.loc[a, b] = mat.loc[b, a] = rho
            counts.loc[a, b] = counts.loc[b, a] = n
    return mat, counts


def redundancy_pairs(mat, counts, threshold=0.9):
    rows = []
    cols = list(mat.columns)
    for i, a in enumerate(cols):
        for b in cols[i + 1:]:
            rho = mat.loc[a, b]
            if not np.isnan(rho) and abs(rho) > threshold:
                rows.append({"feature_1": a, "set_1": set_of(a), "feature_2": b, "set_2": set_of(b),
                             "rho": round(float(rho), 4), "n": int(counts.loc[a, b])})
    out = pd.DataFrame(rows, columns=["feature_1", "set_1", "feature_2", "set_2", "rho", "n"])
    return out.reindex(out.rho.abs().sort_values(ascending=False).index).reset_index(drop=True)


# ------------------------------------------------------------------ V5 temporal stability

def split_population(full_cohort, part_a, part_b):
    """Wallets in the full-season cohort that are present (active) in both parts."""
    keys = set(full_cohort.proxy_wallet) & set(part_a.proxy_wallet) & set(part_b.proxy_wallet)
    return sorted(keys)


def stability(full_cohort, part_a, part_b, cols, keys=None):
    """Per-feature agreement between two parts for the split population (or the given wallets).
    Returns (table, deltas): deltas are part_b minus part_a per wallet, NaN where either is undefined."""
    if keys is None:
        keys = split_population(full_cohort, part_a, part_b)
    a = part_a.set_index("proxy_wallet").loc[keys, cols]
    b = part_b.set_index("proxy_wallet").loc[keys, cols]
    rows, deltas = [], {}
    for c in cols:
        both = a[c].notna() & b[c].notna()
        rho, n = spearman(a[c], b[c])
        d = (b[c] - a[c])[both].astype(float)
        deltas[c] = (b[c] - a[c]).astype(float)
        row = {"feature": c, "set": set_of(c), "unit": registry.BY_NAME[c].unit, "population": len(keys),
               "n_both_defined": n, "rho": round(rho, 4) if not np.isnan(rho) else None,
               "median_delta": float(d.median()) if n else None,
               "q25_delta": float(d.quantile(0.25)) if n else None,
               "q75_delta": float(d.quantile(0.75)) if n else None,
               "share_increase": round(float((d > 0).mean()), 4) if n else None,
               "share_decrease": round(float((d < 0).mean()), 4) if n else None}
        if registry.BY_NAME[c].unit == "flag":
            row["flag_agreement"] = round(float((a[c][both] == b[c][both]).mean()), 4) if n else None
        rows.append(row)
    table = pd.DataFrame(rows)
    delta_frame = pd.DataFrame(deltas)
    delta_frame.index.name = "proxy_wallet"
    return table, delta_frame.reset_index()


def drift_table(el, oe):
    """Early/late next to odd/even per feature. gap = rho_odd_even - rho_early_late (reported, not judged).
    Pass tables computed on the same wallets (common population) so the two correlations are comparable."""
    t = el[["feature", "set", "unit", "n_both_defined", "rho", "median_delta"]].rename(
        columns={"n_both_defined": "n_early_late", "rho": "rho_early_late", "median_delta": "median_delta_late_minus_early"})
    o = oe[["feature", "n_both_defined", "rho"]].rename(columns={"n_both_defined": "n_odd_even", "rho": "rho_odd_even"})
    t = t.merge(o, on="feature", how="left")
    t["gap_oe_minus_el"] = (t.rho_odd_even - t.rho_early_late).round(4)
    return t


# ------------------------------------------------------------------ run checks

def check_runs(cfg, runs):
    """Split runs must have the configured scope and the same thresholds, burst, cohorts as the full run."""
    problems, info = [], {}
    full = runs["full"].manifest
    for role, ds in runs.items():
        man = ds.manifest
        info[role] = {"run_id": ds.run_id, "source": man["source"]["source"], "scope": scope_of(man),
                      "content_sha256": man["content_sha256"], "wallets": man["counts"]["wallets"]}
        if role == "full":
            if scope_of(man) != {"week_min": 1, "week_max": 9, "week_step": 1}:
                problems.append(f"full run {ds.run_id} is not the default scope")
            continue
        want = {"week_step": 1, **cfg.raw["splits"][role]}
        if scope_of(man) != want:
            problems.append(f"{role} run {ds.run_id} has scope {scope_of(man)}, expected {want}")
        for p in MATCHING_PARAMETERS:
            if man["parameters"][p] != full["parameters"][p]:
                problems.append(f"{role} run {ds.run_id}: parameter {p} differs from the full run")
    sources = {v["source"] for v in info.values()}
    return problems, info, sorted(sources)


# ------------------------------------------------------------------ orchestration

def run(cfg):
    full = cfg.load_run("full")
    runs = {"full": full}
    for role in ("early", "late", "odd", "even"):
        ds = cfg.load_run(role)
        if ds is not None:
            runs[role] = ds
    problems, info, sources = check_runs(cfg, runs)
    if problems:
        raise SystemExit("Run checks failed:\n  " + "\n  ".join(problems))

    th = cfg.thresholds
    cohort = full.cohort()
    sens = full.cohort(sensitivity=True)
    cand, ab = candidate_inputs(), ab_inputs()

    results = {"info": info, "sources": sources, "cohort": len(cohort), "cohort_sensitivity": len(sens)}
    results["null_rates"] = null_rates(cohort, cand)
    results["scale_leakage"] = scale_leakage(cohort, ab, th["scale_report"], th["scale_propose_move"])
    results["scale_leakage_sensitivity"] = scale_leakage(sens, ab, th["scale_report"], th["scale_propose_move"])
    mat, counts = spearman_matrix(cohort, cand)
    results["spearman_matrix"] = mat
    results["redundancy_pairs"] = redundancy_pairs(mat, counts, th["redundancy"])
    for name, (ra, rb) in SPLIT_PAIRS.items():
        if ra in runs and rb in runs:
            table, deltas = stability(cohort, runs[ra].df, runs[rb].df, ab)
            results[f"stability_{name}"] = table
            results[f"deltas_{name}"] = deltas
    if "stability_early_late" in results and "stability_odd_even" in results:
        # Same wallets for both comparisons: active in all four parts.
        common = sorted(set(split_population(cohort, runs["early"].df, runs["late"].df))
                        & set(split_population(cohort, runs["odd"].df, runs["even"].df)))
        el, _ = stability(cohort, runs["early"].df, runs["late"].df, ab, keys=common)
        oe, _ = stability(cohort, runs["odd"].df, runs["even"].df, ab, keys=common)
        results["drift"] = drift_table(el, oe)
        results["drift_population"] = len(common)
    return results


def write_outputs(cfg, results, out_dir):
    from pipeline.features.extract import git_commit

    out_dir.mkdir(parents=True, exist_ok=True)
    files = {}
    for name, obj in results.items():
        if not isinstance(obj, pd.DataFrame):
            continue
        if name.startswith("deltas_"):
            path = out_dir / f"{name}.parquet"
            obj.to_parquet(path, index=False)
        else:
            path = out_dir / f"{name}.csv"
            obj.to_csv(path, index=(name == "spearman_matrix"))
        files[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest = {
        "analysis": "phase_d_feature_validation",
        "written_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "config_path": str(cfg.path),
        "thresholds": cfg.thresholds,
        "runs": results["info"],
        "sources": results["sources"],
        "cohort": results["cohort"],
        "cohort_sensitivity": results["cohort_sensitivity"],
        "drift_population": results.get("drift_population"),
        "stability_available": sorted(k for k in results if k.startswith("stability_")),
        "git_commit": git_commit(REPO),
        "python": platform.python_version(),
        "pandas": pd.__version__,
        "numpy": np.__version__,
        "files": files,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str))
    return manifest


def _print(title, df, cols=None, n=60):
    print(f"\n== {title}")
    if df is None or df.empty:
        print("(none)")
        return
    with pd.option_context("display.width", 200, "display.max_columns", 20, "display.max_rows", n):
        print((df[cols] if cols else df).head(n).to_string(index=False))


def main():
    parser = argparse.ArgumentParser(description="Phase D feature validation (V5, V6, V10, NULL rates)")
    parser.add_argument("--config", default=None, help="analysis config (default config/trader_analysis.yaml)")
    args = parser.parse_args()
    cfg = load_config(args.config)
    results = run(cfg)
    out_dir = cfg.analysis_root / "phase_d" / results["info"]["full"]["run_id"]
    manifest = write_outputs(cfg, results, out_dir)
    for role, i in results["info"].items():
        print(f"{role:6s} {i['run_id']}  source={i['source']}  scope={i['scope']}  wallets={i['wallets']:,}")
    print(f"cohort {results['cohort']:,}; sensitivity cohort {results['cohort_sensitivity']:,}")
    sl = results["scale_leakage"]
    _print("V10 scale leakage (AB features above the report cut-off)", sl[sl.flag != ""],
           ["feature", "rho_log_notional", "rho_log_trades", "rho_n_games", "max_abs_rho", "flag"])
    _print("V6 redundancy pairs", results["redundancy_pairs"])
    if "drift" in results:
        _print(f"V5 stability, common population of {results['drift_population']:,} wallets "
               "(early/late vs odd/even)", results["drift"].sort_values("rho_early_late"))
    else:
        missing = [r for r in ("early", "late", "odd", "even") if r not in results["info"]]
        print(f"\nV5 skipped: no validated run for {missing}. Extract them (see config splits) and rerun.")
    print(f"\nWrote {len(manifest['files'])} files to {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
