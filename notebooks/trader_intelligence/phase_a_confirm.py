"""Confirm the Phase A profile against authoritative Gold.

    python notebooks/trader_intelligence/phase_a_profile.py --source gold   # writes summary_gold.json (RDS, read-only)
    python notebooks/trader_intelligence/phase_a_confirm.py                 # compares it with summary_local.json

Every number in the two summaries is compared. Integers and strings must match exactly; floats
within a relative tolerance of 1e-9 (float sums can differ in the last digits when rows arrive in
a different order). Top-10 outlier lists are compared regardless of row order.
Writes docs/analytics/profile/gold_confirmation.json and exits 1 on any difference.
"""

import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

PROFILE = Path(__file__).resolve().parents[2] / "docs" / "analytics" / "profile"
IGNORED = {"generated_utc", "environment", "reconciliation.source", "reconciliation.extract", "reconciliation.checks",
           "reconciliation.server_version", "reconciliation.read_at_db"}
UNORDERED_LISTS = {"outliers.top10_by_notional", "outliers.top10_by_trades"}
REL_TOL = 1e-9


def flatten(obj, prefix=""):
    """Dict/list tree -> {dotted.path: leaf}. Unordered lists are sorted by their JSON text first."""
    out = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.update(flatten(v, f"{prefix}.{k}" if prefix else str(k)))
    elif isinstance(obj, list):
        items = sorted(obj, key=lambda x: json.dumps(x, sort_keys=True)) if prefix in UNORDERED_LISTS else obj
        for i, v in enumerate(items):
            out.update(flatten(v, f"{prefix}[{i}]"))
    else:
        out[prefix] = obj
    return out


def same(a, b):
    if isinstance(a, bool) or isinstance(b, bool) or not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
        return a == b
    if isinstance(a, int) and isinstance(b, int):
        return a == b
    return math.isclose(a, b, rel_tol=REL_TOL, abs_tol=1e-12)


def compare(local, gold):
    fl, fg = flatten(local), flatten(gold)
    keys = sorted((set(fl) | set(fg)) - {k for k in set(fl) | set(fg) if any(k == i or k.startswith(i + ".") or k.startswith(i + "[") for i in IGNORED)})
    diffs = [{"path": k, "local": fl.get(k, "<missing>"), "gold": fg.get(k, "<missing>")}
             for k in keys if k not in fl or k not in fg or not same(fl[k], fg[k])]
    sections = sorted({k.split(".")[0].split("[")[0] for k in keys})
    by_section = {s: sum(1 for d in diffs if d["path"].split(".")[0].split("[")[0] == s) for s in sections}
    return {"values_compared": len(keys), "differences": diffs, "differences_by_section": by_section}


def main():
    local_path, gold_path = PROFILE / "summary_local.json", PROFILE / "summary_gold.json"
    if not gold_path.exists():
        print(f"{gold_path} not found. Run: python notebooks/trader_intelligence/phase_a_profile.py --source gold")
        return 1
    local, gold = json.loads(local_path.read_text()), json.loads(gold_path.read_text())
    rec = gold.get("reconciliation", {})
    if rec.get("source") != "gold" or not rec.get("server_version"):
        print("summary_gold.json was not produced by a real --source gold run (no database version recorded)")
        return 1
    result = compare(local, gold)
    status = "confirmed" if not result["differences"] else "differences_found"
    report = {"checked_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "status": status,
              "local_generated_utc": local.get("generated_utc"), "gold_generated_utc": gold.get("generated_utc"),
              "gold_server_version": rec.get("server_version"), "gold_read_at_db": rec.get("read_at_db"),
              "local_environment": local.get("environment"), "gold_environment": gold.get("environment"),
              "rel_tol": REL_TOL, **result}
    (PROFILE / "gold_confirmation.json").write_text(json.dumps(report, indent=2, default=str))
    for section, n in result["differences_by_section"].items():
        print(f"  {'PASS' if n == 0 else 'FAIL'}  {section}" + (f" ({n} differences)" if n else ""))
    for d in result["differences"][:20]:
        print(f"    {d['path']}: local={d['local']} gold={d['gold']}")
    print(f"RESULT: {status.upper()}  ({result['values_compared']} values compared)  report: {PROFILE / 'gold_confirmation.json'}")
    return 0 if status == "confirmed" else 1


if __name__ == "__main__":
    sys.exit(main())
