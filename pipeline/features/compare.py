"""Compare two feature runs wallet by wallet (for example gold vs local, or a rerun for V8).

    python -m pipeline.features.compare RUN_A RUN_B          # run IDs under data/local/features/
    python -m pipeline.features.compare --latest             # newest validated local run vs newest gold run

Integers, flags, and labels must match exactly. Floats match within a relative tolerance of 1e-9
(MySQL and DuckDB can differ in the last digits of averages and standard deviations). NULL must
match NULL. Prints mismatches per column; exits 1 on any unexpected difference.

Expected gold-vs-local difference: close_drift_prob (descriptive only). In 4 of 136 markets the last
pregame trades share a second at prices one tick apart; gold breaks the tie by load order, which the
local rebuild cannot see. Measured 2026-11-18: 787 wallets, at most 0.01 apart. Reported, not failed.
Details: pipeline/features/README.md, "Known discrepancy".
"""

import argparse
import json
import sys

import numpy as np
import pandas as pd

from pipeline.features.dataset import FEATURE_ROOT, list_runs, load_features

REL_TOL, ABS_TOL = 1e-9, 1e-12
KNOWN_LOCAL_DIFFERENCES = {"close_drift_prob"}


def compare_frames(a, b, key="proxy_wallet"):
    out = {"rows_a": len(a), "rows_b": len(b)}
    out["keys_only_in_a"] = int((~a[key].isin(b[key])).sum())
    out["keys_only_in_b"] = int((~b[key].isin(a[key])).sum())
    out["columns_only_in_a"] = sorted(set(a.columns) - set(b.columns))
    out["columns_only_in_b"] = sorted(set(b.columns) - set(a.columns))
    m = a.merge(b, on=key, suffixes=("__a", "__b"))
    per_col = {}
    for c in sorted((set(a.columns) & set(b.columns)) - {key}):
        x, y = m[f"{c}__a"], m[f"{c}__b"]
        both_null = x.isna() & y.isna()
        if pd.api.types.is_float_dtype(x) or pd.api.types.is_float_dtype(y):
            xv, yv = x.astype("float64").to_numpy(), y.astype("float64").to_numpy()
            with np.errstate(invalid="ignore"):
                close = np.isclose(xv, yv, rtol=REL_TOL, atol=ABS_TOL)
            ok = both_null.to_numpy() | close
        else:
            ok = (both_null | (x == y)).to_numpy()
        per_col[c] = int((~ok).sum())
    out["mismatches_by_column"] = per_col
    out["columns_with_mismatches"] = sorted(c for c, n in per_col.items() if n)
    return out


def latest_by_source(source, root=FEATURE_ROOT):
    for run_id in reversed(list_runs(root)):
        if json.loads((root / run_id / "manifest.json").read_text())["source"].get("source") == source:
            return run_id
    raise SystemExit(f"No validated {source} run under {root}")


def main():
    parser = argparse.ArgumentParser(description="Compare two trader feature runs")
    parser.add_argument("run_a", nargs="?")
    parser.add_argument("run_b", nargs="?")
    parser.add_argument("--latest", action="store_true", help="newest local run vs newest gold run")
    args = parser.parse_args()
    if args.latest:
        args.run_a, args.run_b = latest_by_source("local"), latest_by_source("gold")
    if not (args.run_a and args.run_b):
        parser.error("give RUN_A RUN_B or --latest")
    a, b = load_features(args.run_a, FEATURE_ROOT), load_features(args.run_b, FEATURE_ROOT)
    res = compare_frames(a.df, b.df)
    res["content_sha256"] = [a.manifest["content_sha256"], b.manifest["content_sha256"]]
    res["sources"] = [a.manifest["source"].get("source"), b.manifest["source"].get("source")]
    bad = [c for c in res["columns_with_mismatches"] if c not in KNOWN_LOCAL_DIFFERENCES or res["sources"][0] == res["sources"][1]]
    structural = res["keys_only_in_a"] or res["keys_only_in_b"] or res["columns_only_in_a"] or res["columns_only_in_b"]
    for c in res["columns_with_mismatches"]:
        note = "" if c in bad else "  (known gold vs local tie-break difference; not a failure)"
        print(f"  DIFF  {c}: {res['mismatches_by_column'][c]} wallets{note}")
    print(json.dumps({k: res[k] for k in ("rows_a", "rows_b", "keys_only_in_a", "keys_only_in_b",
                                          "columns_only_in_a", "columns_only_in_b", "sources")}))
    identical = res["content_sha256"][0] == res["content_sha256"][1]
    status = "IDENTICAL" if identical else ("MATCH" if not bad and not structural else "DIFFERENT")
    print(f"RESULT: {status}  ({len(res['mismatches_by_column'])} columns compared)")
    out = FEATURE_ROOT / f"compare_{args.run_a}__{args.run_b}.json"
    out.write_text(json.dumps(res, indent=2))
    print(f"report: {out}")
    return 0 if status in ("IDENTICAL", "MATCH") else 1


if __name__ == "__main__":
    sys.exit(main())
