"""C1 Gold reconciliation of the similarity incidence (VC3, docs/analytics/similarity.md section 8).

    python -m pipeline.similarity.reconcile --source gold     # authoritative; clean tree or --allow-dirty
    python -m pipeline.similarity.reconcile --source local    # development (local bronze + graph extract)

Builds the wallet x market incidence for both windows and checks it against:
    gold Q9 reference totals (same snapshot), the validated graph extract (TRADED rows), the linked
    validated Phase B feature run (n_games, n_games_pre for every wallet), and the gold-confirmed
    Phase A profile pair counts.

Writes data/local/similarity/incidence_check_<run_id>.json LAST. status is "validated" only if every
check passes and none was skipped; "incomplete" if a reference was unavailable; otherwise "failed".
Nothing is written to MySQL or Neo4j, and no wallet pair is stored.
"""

import argparse
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from pipeline.similarity import incidence, metrics, params, provenance

REPO = Path(__file__).resolve().parents[2]
OUT_ROOT = REPO / "data" / "local" / "similarity"
PROFILE_FILE = REPO / "docs" / "analytics" / "profile" / "summary_gold.json"
PROFILE_KEYS = {"all": "all_games>=3", "pre": "pregame_games>=3"}


# ------------------------------------------------------------------ check records

def _check(results, name, actual, expected, passed=None, detail=""):
    ok = (actual == expected) if passed is None else bool(passed)
    results.append({"check": name, "actual": actual, "expected": expected, "passed": ok, "detail": detail})


def _skip(results, name, reason):
    results.append({"check": name, "actual": None, "expected": None, "passed": None, "detail": f"skipped: {reason}"})


# ------------------------------------------------------------------ individual checks (pure, testable)

def structure_checks(wm, results):
    _check(results, "structure: wallet x market rows unique", int(wm.duplicated(["proxy_wallet", "game_id"]).sum()), 0)
    _check(results, "structure: trades >= 1", int((wm.trades < 1).sum()), 0)
    _check(results, "structure: 0 <= pre_trades <= trades",
           int(((wm.pre_trades < 0) | (wm.pre_trades > wm.trades)).sum()), 0)
    _check(results, "structure: one week per market", int((wm.groupby("game_id").week.nunique() != 1).sum()), 0)


def gold_total_checks(wm, ref, results):
    _check(results, "VC3 incidence rows (all) = gold wallet-game rows", len(wm), ref["wallet_games"])
    _check(results, "VC3 wallets = gold wallets", int(wm.proxy_wallet.nunique()), ref["wallets"])
    _check(results, "VC3 markets = gold games", int(wm.game_id.nunique()), ref["games"])
    _check(results, "VC3 trades = gold trades", int(wm.trades.sum()), ref["trades"])
    _check(results, "VC3 pregame trades = gold pregame trades", int(wm.pre_trades.sum()), ref["pregame_trades"])


def graph_extract_checks(wm, traded, pregame_traded_rows, results):
    t = traded[["proxy_wallet", "game_id", "trades", "pre_trades"]].astype(
        {"trades": "int64", "pre_trades": "int64"})
    m = wm.merge(t, on=["proxy_wallet", "game_id"], how="outer", suffixes=("", "_graph"), indicator=True)
    only = int((m["_merge"] != "both").sum())
    both = m[m["_merge"] == "both"]
    diff = int(((both.trades != both.trades_graph) | (both.pre_trades != both.pre_trades_graph)).sum())
    _check(results, "VC3 wallet x market rows missing on one side (vs graph TRADED)", only, 0)
    _check(results, "VC3 wallet x market trades / pre_trades differences (vs graph TRADED)", diff, 0)
    _check(results, "VC3 pregame incidence rows = graph pregame TRADED rows",
           int((wm.pre_trades > 0).sum()), int(pregame_traded_rows))


def phase_b_checks(wm, features, results, min_degree):
    """features: DataFrame with proxy_wallet, n_games, n_games_pre (every wallet in the Phase B run)."""
    f = features.set_index("proxy_wallet")
    for window, col in (("all", "n_games"), ("pre", "n_games_pre")):
        d = incidence.degrees(wm, window)
        joined = pd.concat([d.rename("sim"), f[col].astype("int64").rename("phase_b")], axis=1)
        missing = int(joined.isna().any(axis=1).sum())
        diff = int((joined.dropna().sim != joined.dropna().phase_b).sum())
        _check(results, f"VC3 wallets missing on one side (degree {window} vs Phase B {col})", missing, 0)
        _check(results, f"VC3 per-wallet degree differences ({window} vs Phase B {col})", diff, 0,
               detail=f"{len(joined):,} wallets compared")
        _check(results, f"VC3 cohort size ({window}) = Phase B {col} >= {min_degree}",
               int((d >= min_degree).sum()), int((f[col] >= min_degree).sum()))


def cohort_checks(inc_all, inc_pre, results):
    extra = len(set(inc_pre.wallets) - set(inc_all.wallets))
    _check(results, "VC3 pregame cohort is a subset of the all-trade cohort (wallets outside)", extra, 0)
    for inc in (inc_all, inc_pre):
        _check(results, f"VC3 matrix nonzeros = cohort incidence rows ({inc.window})",
               inc.nnz, int(inc.degree.sum()))


def profile_checks(pairs, profile, results):
    """pairs: {window: {threshold: count}}; profile: summary_gold.json similarity_feasibility."""
    for window, key in PROFILE_KEYS.items():
        ref = profile[key]
        for t, count in pairs[window].items():
            _check(results, f"VC3 pairs sharing {t}+ markets ({window}) = Phase A gold profile",
                   count, int(ref[f"pairs_sharing>={t}"]))


# ------------------------------------------------------------------ linked references

def find_features_run(source, scope, run_id=None):
    """Newest validated Phase B run with the same source and scope (or the named run)."""
    from pipeline.features.dataset import FEATURE_ROOT, list_runs, load_features

    candidates = [run_id] if run_id else list(reversed(list_runs(FEATURE_ROOT)))
    for rid in candidates:
        manifest = json.loads((FEATURE_ROOT / rid / "manifest.json").read_text())
        if run_id or (manifest["source"]["source"] == source and manifest["parameters"]["scope"] == scope):
            ds = load_features(rid)          # verifies status and parquet hash
            return rid, ds.df[["proxy_wallet", "n_games", "n_games_pre"]]
    return None, None


def load_graph_extract(extract_dir=None):
    from pipeline.features.local_source import latest_validated_extract, read_jsonl_gz

    extract_dir = Path(extract_dir) if extract_dir else latest_validated_extract()
    manifest = json.loads((extract_dir / "manifest.json").read_text())
    if manifest.get("status") != "validated":
        raise RuntimeError(f"{extract_dir.name} is not validated")
    traded = pd.DataFrame(read_jsonl_gz(extract_dir / "traded.jsonl.gz"))
    return extract_dir.name, traded, manifest["pregame_traded_rows"]


# ------------------------------------------------------------------ run

def summarize_degrees(inc):
    q = np.percentile(inc.degree, [0, 25, 50, 75, 90, 99, 100]) if inc.n else []
    return {"wallets": inc.n, "nonzeros": inc.nnz,
            "degree_quantiles_0_25_50_75_90_99_100": [int(v) for v in q],
            "share_degree_eq_min": round(float((inc.degree == inc.min_degree).mean()), 4) if inc.n else None}


def run_checks(wm, ref, scope, sim, block_rows, traded=None, pregame_traded_rows=None, features=None,
               profile=None, timings=None):
    """All C1 checks. Returns (checks, stats). References that are None are recorded as skipped."""
    timings = {} if timings is None else timings
    results = []
    default_scope = scope == params.SCOPE
    structure_checks(wm, results)
    gold_total_checks(wm, ref, results)

    t = time.perf_counter()
    incs = {w: incidence.build_incidence(wm, w, sim["min_degree"]) for w in params.WINDOWS}
    timings["incidence"] = round(time.perf_counter() - t, 2)
    cohort_checks(incs["all"], incs["pre"], results)

    if traded is None or not default_scope:
        _skip(results, "VC3 graph extract TRADED comparison",
              "no validated graph extract" if traded is None else "scope differs from the extract scope")
    else:
        graph_extract_checks(wm, traded, pregame_traded_rows, results)

    if features is None:
        _skip(results, "VC3 Phase B degree comparison", "no validated Phase B run with the same source and scope")
    else:
        phase_b_checks(wm, features, results, sim["min_degree"])

    t = time.perf_counter()
    pairs = {w: metrics.pair_counts(incs[w], params.PAIR_THRESHOLDS, block_rows) for w in params.WINDOWS}
    timings["pair_counts"] = round(time.perf_counter() - t, 2)
    if profile is None or not default_scope or sim["min_degree"] != 3:
        _skip(results, "VC3 Phase A profile pair counts",
              "profile unavailable" if profile is None else "profile applies to the default scope and min_degree 3")
    else:
        profile_checks(pairs, profile, results)

    stats = {
        "incidence_rows": {"all": len(wm), "pre": int((wm.pre_trades > 0).sum())},
        "cohorts": {w: summarize_degrees(incs[w]) for w in params.WINDOWS},
        "markets": int(len(incs["all"].markets)),
        "weeks": sorted(int(x) for x in np.unique(incs["all"].weeks)),
        "market_sizes_all_wallets": {
            w: {"min": int(s.min()), "median": float(s.median()), "max": int(s.max())}
            for w, s in ((w, incidence.market_sizes(wm, w)) for w in params.WINDOWS)},
        "pair_counts": {w: {str(t): c for t, c in pairs[w].items()} for w in params.WINDOWS},
    }
    return results, stats


def status_of(results):
    if any(r["passed"] is False for r in results):
        return "failed"
    if any(r["passed"] is None for r in results):
        return "incomplete"
    return "validated"


def main(argv=None):
    from pipeline.common.run_context import get_logger, new_run_id, utc_now_iso

    parser = argparse.ArgumentParser(description="C1: reconcile the similarity incidence against gold")
    parser.add_argument("--source", choices=("gold", "local"), default="gold")
    parser.add_argument("--week-min", type=int, default=params.SCOPE["week_min"])
    parser.add_argument("--week-max", type=int, default=params.SCOPE["week_max"])
    parser.add_argument("--features-run", help="Phase B run_id to reconcile against (default: newest matching)")
    parser.add_argument("--extract-dir", help="graph extract directory (default: newest validated)")
    parser.add_argument("--block-rows", type=int, default=params.BLOCK_ROWS)
    parser.add_argument("--allow-dirty", action="store_true", help="allow a gold run from an uncommitted tree")
    args = parser.parse_args(argv)

    from pipeline.features import deps

    deps.require(args.source)
    scope = {**params.SCOPE, "week_min": args.week_min, "week_max": args.week_max}
    run_id = new_run_id("similarity_incidence")
    log = get_logger(run_id, REPO / "data" / "local" / "logs")
    started = utc_now_iso()

    prov = provenance.provenance(REPO)
    if args.source == "gold" and prov["git_dirty"] and not args.allow_dirty:
        log.error(f"Working tree is dirty ({len(prov['git_dirty_paths'])} paths, for example "
                  f"{prov['git_dirty_paths'][:3]}). Commit first, or pass --allow-dirty (recorded in the report).")
        return 2
    if prov["git_dirty"] is None:
        log.warning("git not available: git_dirty recorded as null")

    timings = {}
    t = time.perf_counter()
    if args.source == "gold":
        from pipeline.similarity.sources import run_gold

        wm, ref, meta = run_gold(scope)
    else:
        from pipeline.similarity.sources import run_local

        wm, ref, meta = run_local(scope, Path(args.extract_dir) if args.extract_dir else None)
    timings["query"] = round(time.perf_counter() - t, 2)
    log.info(f"Source {args.source}: {len(wm):,} wallet x market rows, scope {scope}")

    try:
        extract_id, traded, pre_rows = load_graph_extract(args.extract_dir)
    except Exception as exc:                       # reference missing: recorded as skipped
        log.warning(f"Graph extract unavailable: {exc}")
        extract_id, traded, pre_rows = None, None, None
    features_run, features = find_features_run(args.source, scope, args.features_run)
    profile = json.loads(PROFILE_FILE.read_text())["similarity_feasibility"] if PROFILE_FILE.exists() else None

    checks, stats = run_checks(wm, ref, scope, params.SIM, args.block_rows, traded, pre_rows, features,
                               profile, timings)
    status = status_of(checks)
    for c in checks:
        mark = {True: "PASS", False: "FAIL", None: "SKIP"}[c["passed"]]
        log.info(f"{mark}  {c['check']}: {c['actual']} (expected {c['expected']}) {c['detail']}".rstrip())

    report = {
        "run_id": run_id,
        "status": status,
        "dataset": "similarity_incidence_check",
        "similarity_library_version": params.SIMILARITY_LIBRARY_VERSION,
        "source": meta,
        **prov,
        "allow_dirty": bool(args.allow_dirty),
        "started_utc": started,
        "finished_utc": utc_now_iso(),
        "timings_seconds": timings,
        "peak_memory_mb": provenance.peak_memory_mb(),
        "parameters": {"scope": scope, "similarity": params.SIM, "nulls": params.NULLS,
                       "block_rows": args.block_rows, "pair_thresholds": list(params.PAIR_THRESHOLDS)},
        "linked": {"features_run": features_run, "graph_extract": extract_id,
                   "profile": str(PROFILE_FILE.relative_to(REPO)) if profile is not None else None},
        "gold_reference": ref,
        "stats": stats,
        "checks": checks,
        "failed_checks": sum(c["passed"] is False for c in checks),
        "skipped_checks": sum(c["passed"] is None for c in checks),
        "incidence_content_sha256": incidence.content_sha256(wm),
    }
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    path = OUT_ROOT / f"incidence_check_{run_id.removeprefix('similarity_incidence_')}.json"
    path.write_text(json.dumps(report, indent=2, default=str))
    passed = sum(c["passed"] is True for c in checks)
    log.info(f"Report: {path} status={status} ({passed}/{len(checks)} passed, "
             f"{report['skipped_checks']} skipped); peak memory {report['peak_memory_mb']} MB")
    return 0 if status == "validated" else 1


if __name__ == "__main__":
    raise SystemExit(main())
