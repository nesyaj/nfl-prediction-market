"""Build the wallet feature dataset from gold (or the local rebuild) and validate it.

    python -m pipeline.features.extract --source gold                 # authoritative, RDS read-only
    python -m pipeline.features.extract --source local                # local bronze rebuild (dev, tests)
    python -m pipeline.features.extract --source gold --upload-s3     # also publish a validated run to S3
    python -m pipeline.features.extract --week-min 1 --week-max 5     # scope override (for example halves)
    python -m pipeline.features.extract --week-min 1 --week-max 9 --week-step 2   # odd weeks (Phase D V5)
    python -m pipeline.features.extract --week-min 2 --week-max 8 --week-step 2   # even weeks

Writes data/local/features/<run_id>/:
    wallet_features.parquet   one row per wallet: raw features, supports, indicators, cohort flags
    registry.json             the feature registry used for this run
    manifest.json             written LAST: status, parameters, checks, NULL shares, hashes

status is "validated" only if every check passes; otherwise "failed" and the command exits 1.
Notebooks load runs through pipeline.features.dataset, which refuses anything not validated.
Nothing is written to MySQL or Neo4j.
"""

import argparse
import hashlib
import json
import math
import time
from datetime import date, datetime, timezone
from decimal import Decimal

import numpy as np
import pandas as pd

from pipeline.features import derive, params, registry, sources, validate

OUT_FILES = ("wallet_features.parquet", "registry.json")


def _plain(v):
    if v is None or v is pd.NA or v is pd.NaT:
        return None
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        return None if math.isnan(v) else repr(float(v))
    if isinstance(v, (pd.Timestamp, datetime, date)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return str(v)
    return v


def content_sha256(df):
    """Order-independent content hash: rows sorted by key, columns sorted, floats as exact repr."""
    cols = sorted(df.columns)
    h = hashlib.sha256()
    for row in df.sort_values("proxy_wallet")[cols].itertuples(index=False, name=None):
        h.update(json.dumps([_plain(v) for v in row], separators=(",", ":")).encode())
        h.update(b"\n")
    return h.hexdigest()


def git_commit(repo):
    """Current commit read from .git files (no git command)."""
    head = (repo / ".git" / "HEAD")
    if not head.exists():
        return None
    ref = head.read_text().strip()
    if ref.startswith("ref: "):
        path = repo / ".git" / ref[5:]
        if path.exists():
            return path.read_text().strip()
        packed = repo / ".git" / "packed-refs"
        if packed.exists():
            for line in packed.read_text().splitlines():
                if line.endswith(ref[5:]):
                    return line.split()[0]
        return None
    return ref


def _json_default(v):
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating,)):
        return float(v)
    if isinstance(v, (datetime, date, pd.Timestamp)):
        return v.isoformat()
    raise TypeError(type(v))


def build(source, scope, thresholds, burst_seconds, extract_dir=None):
    """Run queries, derive, validate. Returns (features DataFrame, reference totals, checks, meta, timings)."""
    timings = {}
    t = time.perf_counter()
    sql_params = params.sql_params(scope, thresholds)
    frames, meta = sources.run_gold(sql_params) if source == "gold" else sources.run_local(sql_params, extract_dir)
    timings["queries"] = round(time.perf_counter() - t, 1)

    t = time.perf_counter()
    df = derive.derive_features(frames, scope, burst_seconds)
    timings["derive"] = round(time.perf_counter() - t, 1)
    ref = frames["reference_totals"].iloc[0].to_dict()

    t = time.perf_counter()
    checks = validate.validate(df, ref, scope, params.COHORT, params.COHORT_SENSITIVITY)
    timings["validate"] = round(time.perf_counter() - t, 1)
    ordered = [c for c in registry.columns() if c in df.columns] + [c for c in df.columns if c not in registry.columns()]
    return df[ordered], ref, checks, meta, timings


def write_run(out_dir, df, ref, checks, meta, timings, run_id, started, scope, thresholds, burst_seconds, repo):
    out_dir.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out_dir / "wallet_features.parquet", index=False)
    (out_dir / "registry.json").write_text(json.dumps(registry.registry_document(), indent=2, default=_json_default))
    files = {name: {"sha256": hashlib.sha256((out_dir / name).read_bytes()).hexdigest(),
                    "bytes": (out_dir / name).stat().st_size} for name in OUT_FILES}
    files["wallet_features.parquet"]["rows"] = len(df)
    files["wallet_features.parquet"]["columns"] = len(df.columns)
    failed = [c for c in checks if not c["passed"]]
    manifest = {
        "run_id": run_id,
        "status": "validated" if not failed else "failed",
        "dataset": "trader_wallet_features",
        "feature_library_version": params.FEATURE_LIBRARY_VERSION,
        "source": meta,
        "git_commit": git_commit(repo),
        "started_utc": started,
        "finished_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "timings_seconds": timings,
        "parameters": {"scope": scope, "thresholds": {k: str(v) for k, v in thresholds.items()},
                       "burst_seconds": burst_seconds, "cohort": params.COHORT,
                       "cohort_sensitivity": params.COHORT_SENSITIVITY},
        "gold_reference": ref,
        "counts": {"wallets": len(df), "cohort": int(df.in_cohort.sum()),
                   "cohort_sensitivity": int(df.in_cohort_sensitivity.sum())},
        "experiment_inputs": {"A": registry.experiment_inputs("A"), "B": registry.experiment_inputs("B")},
        "checks": checks,
        "failed_checks": len(failed),
        "null_shares": validate.null_shares(df),
        "files": files,
        "content_sha256": content_sha256(df),
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, default=_json_default))
    return manifest


def main():
    from pipeline.common.run_context import get_logger, new_run_id, utc_now_iso
    from pipeline.common.settings import REPO_ROOT

    parser = argparse.ArgumentParser(description="Build the trader wallet feature dataset")
    parser.add_argument("--source", choices=("gold", "local"), default="gold")
    parser.add_argument("--week-min", type=int, default=params.SCOPE["week_min"])
    parser.add_argument("--week-max", type=int, default=params.SCOPE["week_max"])
    parser.add_argument("--week-step", type=int, default=1,
                        help="keep every Nth week from --week-min (2 = odd or even weeks); --week-max must be on that grid")
    parser.add_argument("--burst-seconds", type=int, default=params.BURST_SECONDS)
    parser.add_argument("--upload-s3", action="store_true", help="publish to S3 after validation")
    args = parser.parse_args()
    from pipeline.features import deps

    deps.require(args.source)

    scope = {**params.SCOPE, "week_min": args.week_min, "week_max": args.week_max}
    if args.week_step != 1:
        if args.week_step < 1 or (args.week_max - args.week_min) % args.week_step:
            parser.error("--week-step must be >= 1 and --week-max - --week-min must be a multiple of it")
        scope["week_step"] = args.week_step   # recorded only when used, so default manifests are unchanged
    thresholds = dict(params.THRESHOLDS)
    run_id = new_run_id("trader_features")
    log = get_logger(run_id, REPO_ROOT / "data" / "local" / "logs")
    started = utc_now_iso()
    log.info(f"Source {args.source}, scope {scope}, burst {args.burst_seconds}s")

    df, ref, checks, meta, timings = build(args.source, scope, thresholds, args.burst_seconds)
    for c in checks:
        if not c["passed"] or not c["check"].startswith(("V2 range", "V4 ")):
            log.info(f"{'PASS' if c['passed'] else 'FAIL'}  {c['check']}: {c['actual']}")
    out_dir = REPO_ROOT / "data" / "local" / "features" / run_id
    manifest = write_run(out_dir, df, ref, checks, meta, timings, run_id, started, scope, thresholds,
                         args.burst_seconds, REPO_ROOT)
    log.info(f"{len(df):,} wallets, {manifest['counts']['cohort']:,} in cohort, {len(df.columns)} columns")
    log.info(f"Manifest: {out_dir / 'manifest.json'} status={manifest['status']} "
             f"({len(checks) - manifest['failed_checks']}/{len(checks)} checks passed)")
    if manifest["status"] != "validated":
        log.error("Run failed validation; it must not be used or uploaded.")
        return 1
    if args.upload_s3:
        from pipeline.features import s3

        keys = s3.upload_run(out_dir)
        log.info(f"Uploaded {len(keys)} files to S3: {keys[-1].rsplit('/', 1)[0]}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
