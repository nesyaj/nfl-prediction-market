"""Compare two similarity runs (or a run and a mixing-pilot report).

    python -m pipeline.similarity.compare <run_a> <run_b>          # run ids under data/local/similarity/ or paths
    python -m pipeline.similarity.compare <run_or_pilot> pilot_<id>.json

Modes, chosen automatically:
    identity     same base seed and parameters (for example Gold vs local, or a rerun): parquet content hash
                 and summary file must be identical.
    robustness   different base seeds: the pre-specified criteria R1 to R8 (docs/analytics/similarity.md 4.5).
    pilot        one side is a pilot-only report: chosen multipliers must be identical (R2).

Writes data/local/similarity/compare_<a>__<b>.json; exit code 0 only if every criterion passes.
"""

import argparse
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from pipeline.similarity import registry

REPO = Path(__file__).resolve().parents[2]
SIM_ROOT = REPO / "data" / "local" / "similarity"
TOL = {"population_lift": 0.002, "ladder_share": 0.01, "z_mean": 0.1, "z_sd": (0.9, 1.1), "lift_spearman": 0.99,
       "calibration_share": 0.01}
NULL_COLUMNS = ("sim_null_topk_", "sim_lift_", "sim_pct_", "sim_p_")


def _resolve(ref):
    p = Path(ref)
    if not p.exists():
        p = SIM_ROOT / ref
    return p


def load(ref):
    p = _resolve(ref)
    if p.is_file():
        doc = json.loads(p.read_text())
        return {"kind": "pilot", "name": p.stem, "chosen": doc["chosen"], "seed": doc["nulls"]["seed"],
                "incidence": doc["incidence_content_sha256"]}
    manifest = json.loads((p / "manifest.json").read_text())
    return {"kind": "run", "name": p.name, "path": p, "manifest": manifest,
            "summary": json.loads((p / "similarity_summary.json").read_text()),
            "df": pd.read_parquet(p / "wallet_similarity.parquet").set_index("proxy_wallet").sort_index(),
            "seed": manifest["parameters"]["nulls"]["seed"], "incidence": manifest["incidence_content_sha256"],
            "chosen": {f"{w}_{x}": m[x] for w, m in manifest["parameters"]["multipliers"].items() for x in ("n1", "n2")}}


def _crit(out, code, name, actual, tolerance, passed):
    out.append({"criterion": code, "name": name, "actual": actual, "tolerance": tolerance, "passed": bool(passed)})


def chosen_check(a, b, out):
    _crit(out, "R2", "chosen multipliers identical", {"a": a["chosen"], "b": b["chosen"]}, "equal",
          a["chosen"] == b["chosen"])


def identity(a, b):
    out = []
    ma, mb = a["manifest"], b["manifest"]
    _crit(out, "I1", "incidence content identical", [ma["incidence_content_sha256"][:16], mb["incidence_content_sha256"][:16]],
          "equal", ma["incidence_content_sha256"] == mb["incidence_content_sha256"])
    _crit(out, "I2", "parquet content hash identical", [ma["content_sha256"][:16], mb["content_sha256"][:16]], "equal",
          ma["content_sha256"] == mb["content_sha256"])
    sa, sb = (ma["files"]["similarity_summary.json"]["sha256"], mb["files"]["similarity_summary.json"]["sha256"])
    _crit(out, "I3", "summary file identical", [sa[:16], sb[:16]], "equal", sa == sb)
    return out


def robustness(a, b):
    out = []
    da, db = a["df"], b["df"]
    observed = [c for c in registry.columns() if c != "proxy_wallet" and not c.startswith(NULL_COLUMNS)]
    same_obs = da[observed].equals(db[observed])
    _crit(out, "R1", "observed columns identical", same_obs, "exact", same_obs)
    chosen_check(a, b, out)
    sa, sb = a["summary"], b["summary"]
    for key in sa["monte_carlo"]:
        la, lb = sa["monte_carlo"][key]["population_lift"], sb["monte_carlo"][key]["population_lift"]
        _crit(out, "R3", f"population lift {key}", abs(la - lb), f"<= {TOL['population_lift']}",
              abs(la - lb) <= TOL["population_lift"])
    for w in sa["nulls"]:
        ga = sa["nulls"][w]["ladder"]["mean_topk"]["shares_of_excess"]
        gb = sb["nulls"][w]["ladder"]["mean_topk"]["shares_of_excess"]
        diff = max(abs(ga[k] - gb[k]) for k in ga)
        _crit(out, "R4", f"null-ladder shares ({w})", diff, f"<= {TOL['ladder_share']}", diff <= TOL["ladder_share"])
        for x in ("n1", "n2"):
            c = da[f"in_sim_cohort_{w}"] == 1
            mu_a, mu_b = da.loc[c, f"sim_null_topk_{x}_{w}"].astype(float), db.loc[c, f"sim_null_topk_{x}_{w}"].astype(float)
            se = np.sqrt(da.loc[c, f"sim_null_topk_se_{x}_{w}"].astype(float) ** 2
                         + db.loc[c, f"sim_null_topk_se_{x}_{w}"].astype(float) ** 2)
            keep = se > 0
            z = ((mu_a - mu_b)[keep] / se[keep]).to_numpy()
            zm, zs = float(z.mean()), float(z.std(ddof=1))
            _crit(out, "R5", f"per-wallet null-mean z ({x}, {w}): mean, sd over {int(keep.sum())} wallets",
                  [round(zm, 4), round(zs, 4)], f"|mean| <= {TOL['z_mean']}, sd in {TOL['z_sd']}",
                  abs(zm) <= TOL["z_mean"] and TOL["z_sd"][0] <= zs <= TOL["z_sd"][1])
            rho = float(da.loc[c, f"sim_lift_{x}_{w}"].astype(float).corr(db.loc[c, f"sim_lift_{x}_{w}"].astype(float),
                                                                           method="spearman"))
            _crit(out, "R6", f"per-wallet lift Spearman ({x}, {w})", round(rho, 5), f">= {TOL['lift_spearman']}",
                  rho >= TOL["lift_spearman"])
            ca = sa["calibration"][w][x]["share_p_le_0.05"]
            cb = sb["calibration"][w][x]["share_p_le_0.05"]
            _crit(out, "R8", f"share of wallets with p <= 0.05 ({x}, {w})", abs(ca - cb),
                  f"<= {TOL['calibration_share']}", abs(ca - cb) <= TOL["calibration_share"])
        for x in ("n0", "n1", "n2"):
            ta, tb = sa["nulls"][w]["population_tests"][x], sb["nulls"][w]["population_tests"][x]
            diff = [k for k in ta if not math.isclose(ta[k]["p_upper"], tb[k]["p_upper"])]
            _crit(out, "R7", f"population test p-values identical ({x}, {w})", diff, "no differences", not diff)
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description="Compare two similarity runs or a run and a pilot report")
    parser.add_argument("a")
    parser.add_argument("b")
    args = parser.parse_args(argv)
    a, b = load(args.a), load(args.b)
    if a["incidence"] != b["incidence"]:
        print("Different incidence content: the runs are not comparable.")
        return 1
    if "pilot" in (a["kind"], b["kind"]):
        mode, out = "pilot", []
        chosen_check(a, b, out)
    elif a["seed"] == b["seed"]:
        mode, out = "identity", identity(a, b)
    else:
        mode, out = "robustness", robustness(a, b)
    for c in out:
        print(f"{'PASS' if c['passed'] else 'FAIL'}  {c['criterion']} {c['name']}: {c['actual']} ({c['tolerance']})")
    ok = all(c["passed"] for c in out)
    report = {"mode": mode, "a": a["name"], "b": b["name"], "seeds": [a["seed"], b["seed"]], "status": "pass" if ok else "fail",
              "tolerances": TOL, "criteria": out}
    path = SIM_ROOT / f"compare_{a['name']}__{b['name']}.json"
    path.write_text(json.dumps(report, indent=2, default=str))
    print(f"{mode}: {'PASS' if ok else 'FAIL'} ({sum(c['passed'] for c in out)}/{len(out)}); report {path}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
