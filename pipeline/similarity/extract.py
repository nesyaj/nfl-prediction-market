"""C2 + C3: build the participation similarity dataset with null models, and validate it.

    python -m pipeline.similarity.extract --source gold            # authoritative (clean tree or --allow-dirty)
    python -m pipeline.similarity.extract --source local           # local bronze rebuild (dev, tests)
    python -m pipeline.similarity.extract --source gold --upload-s3

Writes data/local/similarity/<run_id>/:
    wallet_similarity.parquet   one row per in-scope wallet (20,740): observed metrics and N1/N2 null columns
    similarity_summary.json     population results: null ladder, tests, convergence, MC uncertainty,
                                sensitivity grid, redundancy, pre vs all comparison
    registry.json               column definitions (all set G)
    manifest.json               written LAST: status, parameters, linked runs, checks, hashes

status is "validated" only if every check passes (VC3, VC6, VC7, VC10) and none is skipped.
Nothing is written to MySQL or Neo4j; no wallet pair or null matrix is stored.
"""

import argparse
import hashlib
import json
import math
import os
import time
from pathlib import Path

import numpy as np
import pandas as pd

from pipeline.similarity import (convergence, empirical, incidence, metrics, nulls, params, provenance,
                                 reconcile, registry, simulate, validate)

REPO = Path(__file__).resolve().parents[2]
OUT_ROOT = REPO / "data" / "local" / "similarity"
OUT_FILES = ("wallet_similarity.parquet", "similarity_summary.json", "registry.json")
SENS_TAU = (0.3, 0.5, 0.7)
SENS_MIN_SHARED = (2, 3)
REDUNDANCY_COLUMNS = ("degree", "n_share_any", "coparticipants", "max_jaccard", "topk_jaccard", "n_neighbours",
                      "n_identical", "lift_n1", "lift_n2", "pct_n2")


def _json_default(v):
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating,)):
        return None if math.isnan(v) else float(v)
    if isinstance(v, np.ndarray):
        return v.tolist()
    return str(v)


def _clean(obj):
    """Replace float NaN with None so the JSON is standard."""
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, float) and math.isnan(obj):
        return None
    if isinstance(obj, np.floating):
        return None if math.isnan(float(obj)) else float(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    return obj


# ------------------------------------------------------------------ observed (C2)

def sensitivity(inc, sim, block_rows):
    """Observed-only sensitivity of the parameter choices (no nulls)."""
    out = {"k": {}, "neighbour_grid": []}
    base = metrics.wallet_summaries(inc, sim["k"], sim["tau"], sim["min_shared"], block_rows)
    masks = simulate.band_masks(inc.degree)
    for k in params.K_SENSITIVITY:
        s = base if k == sim["k"] else metrics.wallet_summaries(inc, k, sim["tau"], sim["min_shared"], block_rows)
        t = s.topk_jaccard
        out["k"][str(k)] = {"mean_topk": float(t.mean()),
                            "spearman_with_primary_k": float(t.corr(base.topk_jaccard, method="spearman")),
                            "mean_topk_by_degree": {b: float(t[m].mean()) for b, m in masks.items() if m.any()}}
    for tau in SENS_TAU:
        for ms in SENS_MIN_SHARED:
            s = base if (tau, ms) == (sim["tau"], sim["min_shared"]) else \
                metrics.wallet_summaries(inc, sim["k"], tau, ms, block_rows)
            n = s.n_neighbours
            out["neighbour_grid"].append({"tau": tau, "min_shared": ms,
                                          "share_with_neighbour": float((n > 0).mean()),
                                          "median_neighbours": float(n.median()), "mean_neighbours": float(n.mean()),
                                          "neighbour_pairs": int(n.sum() // 2)})
    return out


def per_wallet_null(obs_topk, null_topk):
    mu = null_topk.mean(axis=0)
    return {"null_topk": mu, "null_topk_se": empirical.mc_standard_error(null_topk),
            "lift": empirical.lift(obs_topk, mu), "pct": empirical.midrank_percentile(obs_topk, null_topk),
            "p": empirical.upper_tail_p(obs_topk, null_topk)}


def build_frame(wm, incs, observed, null_cols):
    """One row per in-scope wallet; cohort-only columns NULL outside the cohort."""
    wallets = pd.Index(sorted(wm.proxy_wallet.unique()), name="proxy_wallet")
    df = pd.DataFrame(index=wallets)
    for w in params.WINDOWS:
        inc = incs[w]
        deg = incidence.degrees(wm, w).reindex(wallets)
        df[f"in_sim_cohort_{w}"] = (deg >= inc.min_degree).astype("int64")
        df[f"sim_degree_{w}"] = deg.astype("int64")
        s = observed[w]
        for col in ("n_share_any", "coparticipants"):
            df[f"sim_{col}_{w}"] = s[col].reindex(wallets).astype("Int64")
        df[f"sim_max_jaccard_{w}"] = s["max_jaccard"].reindex(wallets)
        df[f"sim_topk_jaccard_{w}"] = s["topk_jaccard"].reindex(wallets)
        for col in ("n_neighbours", "n_identical"):
            df[f"sim_{col}_{w}"] = s[col].reindex(wallets).astype("Int64")
        for x in registry.NULL_MODELS:
            for q, values in null_cols[w][x].items():
                df[f"sim_{q}_{x}_{w}"] = pd.Series(values, index=pd.Index(inc.wallets)).reindex(wallets)
    df = df.reset_index()
    return df[registry.columns()]


def redundancy(df, window):
    c = df[df[f"in_sim_cohort_{window}"] == 1]
    cols = {name: c[f"sim_{name}_{window}"].astype(float) for name in REDUNDANCY_COLUMNS if name != "degree"}
    cols = {"degree": c[f"sim_degree_{window}"].astype(float), **cols}
    rho = pd.DataFrame(cols).corr(method="spearman")
    flagged = [{"a": a, "b": b, "spearman": float(rho.loc[a, b])}
               for i, a in enumerate(rho.columns) for b in rho.columns[i + 1:] if abs(rho.loc[a, b]) > 0.9]
    return {"spearman": {a: {b: float(rho.loc[a, b]) for b in rho.columns} for a in rho.columns},
            "flagged_abs_above_0.9": flagged}


def paired_pre_all(df):
    c = df[df.in_sim_cohort_pre == 1]
    out = {"wallets": int(len(c))}
    for name in ("topk_jaccard", "lift_n2", "pct_n2"):
        a, b = c[f"sim_{name}_pre"].astype(float), c[f"sim_{name}_all"].astype(float)
        out[name] = {"spearman_pre_vs_all": float(a.corr(b, method="spearman")),
                     "median_pre": float(a.median()), "median_all": float(b.median()),
                     "share_pre_greater": float((a > b).mean())}
    return out


def calibration(df, window, degree_masks):
    """Share of cohort wallets with p_n2 <= 0.05 (nominal <= 0.05 under the null), overall and by degree."""
    c = df[df[f"in_sim_cohort_{window}"] == 1]
    out = {}
    for x in registry.NULL_MODELS:
        p = c[f"sim_p_{x}_{window}"].to_numpy()
        out[x] = {"share_p_le_0.05": float((p <= 0.05).mean()),
                  "share_pct_ge_0.95": float((c[f"sim_pct_{x}_{window}"] >= 0.95).mean()),
                  "by_degree": {b: float((p[m] <= 0.05).mean()) for b, m in degree_masks.items() if m.any()},
                  "median_lift": float(c[f"sim_lift_{x}_{window}"].median()),
                  "lift_q05_q95": [float(c[f"sim_lift_{x}_{window}"].quantile(q)) for q in (0.05, 0.95)]}
    return out


def ladder(obs_stats, null_stats):
    """Mean top-k under N0 -> N1 -> N2 -> observed, overall and by degree band."""
    out = {}
    for key in [k for k in obs_stats if k.startswith("mean_topk")]:
        o = obs_stats[key]
        m = {x: float(np.nanmean([s[key] for s in null_stats[x]])) for x in null_stats}
        total = o - m["n0"]
        parts = {"popularity_n1_minus_n0": m["n1"] - m["n0"], "timing_n2_minus_n1": m["n2"] - m["n1"],
                 "residual_obs_minus_n2": o - m["n2"]}
        out[key] = {"observed": o, **{f"null_{x}": v for x, v in m.items()}, "excess_over_n0": total, **parts,
                    "shares_of_excess": {k: (v / total if total > 0 else None) for k, v in parts.items()}}
    return out


# ------------------------------------------------------------------ build

def run_pilot(incs, sim, nulls_cfg, block_rows, workers, cache_dir, log):
    """Mixing pilot (similarity.md 4.2): returns (draw results, chosen multipliers, convergence summary, checks)."""
    P = nulls_cfg["pilot_draws"]
    jobs = [(w, x, c, r) for w in params.WINDOWS for x in ("n1", "n2")
            for c in convergence.PILOT_MULTIPLIERS for r in range(P)]
    results = simulate.run_draws(incs, jobs, sim, block_rows, nulls_cfg["seed"], workers, cache_dir, log)
    chosen, conv, checks = {}, {}, []
    for w in params.WINDOWS:
        for x in ("n1", "n2"):
            pilot_stats = {c: [results[(w, x, c, r)][1] for r in range(P)] for c in convergence.PILOT_MULTIPLIERS}
            c_ok, comps = convergence.choose_multiplier(pilot_stats, nulls_cfg["mixing_rule"])
            chosen[(w, x)] = c_ok if c_ok is not None else max(convergence.PILOT_MULTIPLIERS)
            conv[f"{w}_{x}"] = {"chosen_multiplier": c_ok, "pilot_draws": P, "rule": nulls_cfg["mixing_rule"],
                                "comparisons": comps}
            checks.append({"check": f"VC7 mixing: multiplier accepted ({x}, {w})", "actual": c_ok,
                           "expected": "smallest c >= 10 with c vs 2c within tolerance",
                           "passed": c_ok is not None, "detail": ""})
    return results, chosen, conv, checks


def build(wm, ref, scope, sim, nulls_cfg, block_rows, workers, cache_dir, log, references, pilot=True):
    timings, checks, summary = {}, [], {}
    t = time.perf_counter()
    vc3, stats = reconcile.run_checks(wm, ref, scope, sim, block_rows, *references, timings={})
    checks += vc3
    summary["incidence"] = stats
    timings["reconcile"] = round(time.perf_counter() - t, 2)

    incs = {w: incidence.build_incidence(wm, w, sim["min_degree"]) for w in params.WINDOWS}
    t = time.perf_counter()
    observed = {w: metrics.wallet_summaries(incs[w], sim["k"], sim["tau"], sim["min_shared"], block_rows)
                for w in params.WINDOWS}
    timings["observed"] = round(time.perf_counter() - t, 2)
    t = time.perf_counter()
    summary["sensitivity"] = {w: sensitivity(incs[w], sim, block_rows) for w in params.WINDOWS}
    timings["sensitivity"] = round(time.perf_counter() - t, 2)
    obs_stats = {w: simulate.population_stats(observed[w], incs[w].degree) for w in params.WINDOWS}

    R = nulls_cfg["draws"]
    t = time.perf_counter()
    if pilot:
        results, chosen, summary["convergence"], pilot_checks = run_pilot(incs, sim, nulls_cfg, block_rows, workers,
                                                                          cache_dir, log)
        checks += pilot_checks
    else:
        results, chosen, summary["convergence"] = {}, {}, {}
        for w in params.WINDOWS:
            for x in ("n1", "n2"):
                chosen[(w, x)] = nulls_cfg["mixing_multiplier"]
                checks.append({"check": f"VC7 mixing: multiplier accepted ({x}, {w})", "actual": None,
                               "expected": None, "passed": None, "detail": "skipped: --skip-pilot"})
    timings["pilot"] = round(time.perf_counter() - t, 2)

    t = time.perf_counter()
    jobs = [(w, "n0", 0, r) for w in params.WINDOWS for r in range(R)]
    jobs += [(w, x, chosen[(w, x)], r) for w in params.WINDOWS for x in ("n1", "n2") for r in range(R)]
    todo = [j for j in jobs if j not in results]
    results.update(simulate.run_draws(incs, todo, sim, block_rows, nulls_cfg["seed"], workers, cache_dir, log))
    timings["null_draws"] = round(time.perf_counter() - t, 2)
    checks.append({"check": "VC6 null margins preserved in every draw", "actual": len(results),
                   "expected": "all draws", "passed": True,
                   "detail": "checked before each draw is summarized; a violation raises"})

    t = time.perf_counter()
    null_cols, summary["nulls"], summary["monte_carlo"] = {}, {}, {}
    for w in params.WINDOWS:
        inc, obs_topk = incs[w], observed[w]["topk_jaccard"].to_numpy()
        null_stats, null_cols[w] = {}, {}
        for x in ("n0", "n1", "n2"):
            mult = 0 if x == "n0" else chosen[(w, x)]
            topk, st = simulate.stack(results, w, x, mult, R)
            null_stats[x] = st
            if x != "n0":
                null_cols[w][x] = per_wallet_null(obs_topk, topk)
                values, mc = convergence.mc_checks(obs_topk, topk)
                summary["monte_carlo"][f"{w}_{x}"] = values
                for name, actual, expected, ok in mc:
                    checks.append({"check": f"VC7 Monte Carlo: {name} ({x}, {w})", "actual": actual,
                                   "expected": expected, "passed": bool(ok), "detail": ""})
        summary["nulls"][w] = {
            "multipliers": {x: (0 if x == "n0" else chosen[(w, x)]) for x in ("n0", "n1", "n2")},
            "population_tests": {x: {key: empirical.population_test(obs_stats[w][key], [s[key] for s in null_stats[x]])
                                     for key in obs_stats[w] if not math.isnan(obs_stats[w][key])}
                                 for x in ("n0", "n1", "n2")},
            "perturbation": {x: float(np.mean([s["perturbation"] for s in null_stats[x]])) for x in null_stats},
            "ladder": ladder(obs_stats[w], null_stats),
        }
        rigid = nulls.rigid_share(inc)
        lift2 = null_cols[w]["n2"]["lift"]
        summary["nulls"][w]["rigid"] = {
            "wallets_with_rigid_markets": int((rigid > 0).sum()), "fully_rigid_wallets": int((rigid == 1).sum()),
            "lift_n2_range_for_fully_rigid": ([float(np.nanmin(lift2[rigid == 1])), float(np.nanmax(lift2[rigid == 1]))]
                                              if (rigid == 1).any() else None),
            "lift_n2_range_for_partly_rigid": ([float(np.nanmin(lift2[(rigid > 0) & (rigid < 1)])),
                                                float(np.nanmax(lift2[(rigid > 0) & (rigid < 1)]))]
                                               if ((rigid > 0) & (rigid < 1)).any() else None)}
    timings["null_summaries"] = round(time.perf_counter() - t, 2)

    df = build_frame(wm, incs, observed, null_cols)
    summary["observed"] = {w: {"population": obs_stats[w],
                               "topk_quantiles_5_25_50_75_95": [float(observed[w].topk_jaccard.quantile(q))
                                                                 for q in (0.05, 0.25, 0.5, 0.75, 0.95)],
                               "max_jaccard_eq_1_share": float((observed[w].max_jaccard == 1).mean())}
                           for w in params.WINDOWS}
    summary["redundancy"] = {w: redundancy(df, w) for w in params.WINDOWS}
    summary["calibration"] = {w: calibration(df, w, simulate.band_masks(incs[w].degree)) for w in params.WINDOWS}
    summary["paired_pre_vs_all"] = paired_pre_all(df)
    checks += validate.validate(df, ref, R, sim["min_degree"])
    return df, summary, checks, timings, incs


def write_run(out_dir, df, summary, manifest_base, draws):
    from pipeline.features.extract import content_sha256

    out_dir.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out_dir / "wallet_similarity.parquet", index=False)
    (out_dir / "similarity_summary.json").write_text(json.dumps(_clean(summary), indent=2, default=_json_default))
    (out_dir / "registry.json").write_text(json.dumps(_clean(registry.registry_document(draws)), indent=2))
    files = {n: {"sha256": hashlib.sha256((out_dir / n).read_bytes()).hexdigest(), "bytes": (out_dir / n).stat().st_size}
             for n in OUT_FILES}
    files["wallet_similarity.parquet"].update(rows=len(df), columns=len(df.columns))
    manifest = {**manifest_base, "files": files, "content_sha256": content_sha256(df),
                "null_shares": validate.null_shares(df)}
    (out_dir / "manifest.json").write_text(json.dumps(_clean(manifest), indent=2, default=_json_default))
    return manifest


def status_of(checks):
    return reconcile.status_of(checks)


def main(argv=None):
    from pipeline.common.run_context import get_logger, new_run_id, utc_now_iso

    parser = argparse.ArgumentParser(description="Build the participation similarity dataset (Phase C)")
    parser.add_argument("--source", choices=("gold", "local"), default="gold")
    parser.add_argument("--draws", type=int, default=params.NULLS["draws"])
    parser.add_argument("--pilot-draws", type=int, default=params.NULLS["pilot_draws"])
    parser.add_argument("--mixing-rule", choices=convergence.MIXING_RULES, default=params.NULLS["mixing_rule"])
    parser.add_argument("--seed", type=int, default=params.NULLS["seed"],
                        help="base seed; non-default seeds are for the robustness check (similarity.md 4.5)")
    parser.add_argument("--pilot-only", action="store_true",
                        help="run only the mixing pilot and write pilot_<id>.json (robustness check)")
    parser.add_argument("--skip-pilot", action="store_true", help="development only; the run cannot validate")
    parser.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 1))
    parser.add_argument("--block-rows", type=int, default=params.BLOCK_ROWS)
    parser.add_argument("--no-cache", action="store_true")
    parser.add_argument("--features-run")
    parser.add_argument("--extract-dir")
    parser.add_argument("--allow-dirty", action="store_true")
    parser.add_argument("--upload-s3", action="store_true")
    args = parser.parse_args(argv)

    from pipeline.features import deps

    deps.require(args.source)
    scope = dict(params.SCOPE)
    run_id = new_run_id("trader_similarity")
    log = get_logger(run_id, REPO / "data" / "local" / "logs")
    started = utc_now_iso()
    prov = provenance.provenance(REPO)
    if args.source == "gold" and prov["git_dirty"] and not args.allow_dirty:
        log.error(f"Working tree is dirty ({prov['git_dirty_paths'][:3]} ...). Commit first or pass --allow-dirty.")
        return 2

    t0 = time.perf_counter()
    if args.source == "gold":
        from pipeline.similarity.sources import run_gold

        wm, ref, meta = run_gold(scope)
    else:
        from pipeline.similarity.sources import run_local

        wm, ref, meta = run_local(scope, Path(args.extract_dir) if args.extract_dir else None)
    t_query = round(time.perf_counter() - t0, 2)
    try:
        extract_id, traded, pre_rows = reconcile.load_graph_extract(args.extract_dir)
    except Exception as exc:
        log.warning(f"Graph extract unavailable: {exc}")
        extract_id, traded, pre_rows = None, None, None
    features_run, features = reconcile.find_features_run(args.source, scope, args.features_run)
    profile = json.loads(reconcile.PROFILE_FILE.read_text())["similarity_feasibility"] \
        if reconcile.PROFILE_FILE.exists() else None

    inc_sha = incidence.content_sha256(wm)
    cache_dir = None if args.no_cache else OUT_ROOT / "cache" / simulate.cache_key(inc_sha, params.SIM, args.seed)
    nulls_cfg = {**params.NULLS, "draws": args.draws, "pilot_draws": args.pilot_draws,
                 "mixing_rule": args.mixing_rule, "seed": args.seed}
    if args.pilot_only:
        incs = {w: incidence.build_incidence(wm, w, params.SIM["min_degree"]) for w in params.WINDOWS}
        t = time.perf_counter()
        _, chosen, conv, pchecks = run_pilot(incs, params.SIM, nulls_cfg, args.block_rows, args.workers, cache_dir, log)
        ok = all(c["passed"] for c in pchecks)
        report = {"run_id": run_id, "status": "validated" if ok else "failed", "dataset": "similarity_mixing_pilot",
                  "source": meta, **prov, "incidence_content_sha256": inc_sha, "nulls": nulls_cfg,
                  "pilot_multipliers": list(convergence.PILOT_MULTIPLIERS), "mixing_tolerances": convergence.MIX_TOL,
                  "chosen": {f"{w}_{x}": c for (w, x), c in chosen.items()}, "convergence": conv, "checks": pchecks,
                  "seconds": round(time.perf_counter() - t, 1)}
        path = OUT_ROOT / f"pilot_{run_id.removeprefix('trader_similarity_')}.json"
        path.write_text(json.dumps(_clean(report), indent=2, default=_json_default))
        log.info(f"Pilot only (seed {args.seed}): chosen {report['chosen']}; status {report['status']}; {path}")
        return 0 if ok else 1
    amended = {k: nulls_cfg[k] for k in ("draws", "pilot_draws", "mixing_rule") if nulls_cfg[k] != params.NULLS[k]}
    log.info(f"Source {args.source}: {len(wm):,} wallet x market rows; R = {args.draws}, "
             f"pilot {0 if args.skip_pilot else args.pilot_draws}, workers {args.workers}")
    df, summary, checks, timings, _ = build(wm, ref, scope, params.SIM, nulls_cfg, args.block_rows, args.workers,
                                            cache_dir, log, (traded, pre_rows, features, profile),
                                            pilot=not args.skip_pilot)
    timings = {"query": t_query, **timings, "total": round(time.perf_counter() - t0, 2)}
    status = status_of(checks)
    if amended and status == "validated":
        status = "provisional"          # criteria differ from the approved defaults: loaders refuse it
    for c in checks:
        if c["passed"] is not True or not c["check"].startswith("VC10"):
            log.info(f"{ {True: 'PASS', False: 'FAIL', None: 'SKIP'}[c['passed']] }  {c['check']}: {c['actual']}")
    manifest_base = {
        "run_id": run_id, "status": status, "dataset": "trader_wallet_similarity",
        "similarity_library_version": params.SIMILARITY_LIBRARY_VERSION, "decision": "D-028, D-029",
        "source": meta, **prov, "allow_dirty": bool(args.allow_dirty), "started_utc": started,
        "finished_utc": utc_now_iso(), "timings_seconds": timings, "peak_memory_mb": provenance.peak_memory_mb(),
        "peak_memory_largest_worker_mb": provenance.peak_memory_mb(children=True),
        "workers": args.workers,
        "criteria_amended": amended or None,
        "parameters": {"scope": scope, "similarity": params.SIM, "nulls": nulls_cfg,
                       "multipliers": {w: summary["nulls"][w]["multipliers"] for w in params.WINDOWS},
                       "block_rows": args.block_rows, "pilot": not args.skip_pilot,
                       "pilot_multipliers": list(convergence.PILOT_MULTIPLIERS),
                       "mixing_tolerances": convergence.MIX_TOL, "monte_carlo_tolerances": convergence.MC_TOL},
        "linked": {"features_run": features_run, "graph_extract": extract_id,
                   "profile": str(reconcile.PROFILE_FILE.relative_to(REPO)) if profile is not None else None},
        "incidence_content_sha256": inc_sha, "gold_reference": ref,
        "counts": {"wallets": len(df), "cohort_all": int(df.in_sim_cohort_all.sum()),
                   "cohort_pre": int(df.in_sim_cohort_pre.sum())},
        "checks": checks, "failed_checks": sum(c["passed"] is False for c in checks),
        "skipped_checks": sum(c["passed"] is None for c in checks),
    }
    out_dir = OUT_ROOT / run_id
    manifest = write_run(out_dir, df, summary, manifest_base, args.draws)
    passed = sum(c["passed"] is True for c in checks)
    log.info(f"Manifest: {out_dir / 'manifest.json'} status={status} ({passed}/{len(checks)} passed, "
             f"{manifest['skipped_checks']} skipped); total {timings['total']} s; "
             f"peak memory {manifest['peak_memory_mb']} MB")
    if status != "validated":
        log.error(f"Run status is {status!r}; it must not be used or uploaded"
                  + (f" (criteria {amended} differ from the approved defaults)." if amended else "."))
        return 1
    if args.upload_s3:
        from pipeline.similarity import s3

        keys = s3.upload_run(out_dir)
        log.info(f"Uploaded {len(keys)} files: {keys[-1].rsplit('/', 1)[0]}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
