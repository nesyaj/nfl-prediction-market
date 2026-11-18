# Repeatability test for the Neo4j wallet graph. Never writes to MySQL; only run-all writes to Neo4j.
#
#   python -m pipeline.graph.repeatability fingerprint --tag before    hash the live graph
#   python -m pipeline.graph.repeatability compare FP_A FP_B           compare two fingerprints
#   python -m pipeline.graph.repeatability compare-extracts DIR_A DIR_B compare two extracts' content
#   python -m pipeline.graph.repeatability run-all                     tests A, B, C in one command
#
# run-all is the only subcommand that changes Neo4j, and only by calling the approved loader
# (python -m pipeline.graph.load_neo4j) twice. It writes data/local/graph/repeatability_<stamp>.json.
#
# Why content hashes and not the manifest SHA-256s: extract rows have no ORDER BY and gzip stores a
# timestamp, so two extracts of the same Gold data have different file hashes. Here every row is
# serialized with sorted keys, the rows are sorted, and only then hashed. load_id is excluded
# because it changes on every load by design.
#
# Procedure: pipeline/graph/README.md, "Repeatability test".

import argparse
import hashlib
import json
from datetime import date, datetime, timezone
from pathlib import Path

IGNORED_PROPS = {"load_id"}

NODE_LABELS = {"Team": "team_code", "Week": "week_id", "Game": "game_id",
               "Market": "condition_id", "Trader": "proxy_wallet"}

# type: (start label, end label). Endpoint keys come from NODE_LABELS.
REL_TYPES = {
    "TRADED": ("Trader", "Market"),
    "FOR_GAME": ("Market", "Game"),
    "IN_WEEK": ("Game", "Week"),
    "HOME": ("Game", "Team"),
    "AWAY": ("Game", "Team"),
}

EXTRACT_FILES = ("teams", "weeks", "games", "markets", "traders", "traded")


# ------------------------------------------------------------------ pure helpers (tested offline)

def canonical_value(value):
    """Turn Neo4j / JSON values into a stable, JSON-safe form."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return repr(value)                      # exact round-trip text for the stored float
    if hasattr(value, "iso_format"):            # neo4j.time.DateTime / Date
        return value.iso_format()
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return [canonical_value(v) for v in value]
    return str(value)


def canonical_row(row, ignore=IGNORED_PROPS):
    return json.dumps({k: canonical_value(v) for k, v in row.items() if k not in ignore},
                      sort_keys=True, separators=(",", ":"))


def content_digest(rows, ignore=IGNORED_PROPS):
    """Order-independent SHA-256 of a collection of dict rows."""
    lines = sorted(canonical_row(r, ignore) for r in rows)
    h = hashlib.sha256()
    for line in lines:
        h.update(line.encode("utf-8"))
        h.update(b"\n")
    return {"rows": len(lines), "sha256": h.hexdigest()}


def overall_digest(parts):
    h = hashlib.sha256()
    for name in sorted(parts):
        h.update(f"{name}:{parts[name]['rows']}:{parts[name]['sha256']}\n".encode())
    return h.hexdigest()


def compare_parts(a, b):
    """Return a list of {item, passed, a, b} for every node label / relationship / file."""
    results = []
    for name in sorted(set(a) | set(b)):
        pa, pb = a.get(name), b.get(name)
        passed = pa is not None and pb is not None and pa == pb
        results.append({"item": name, "passed": passed,
                        "a": pa and f"{pa['rows']} rows {pa['sha256'][:12]}",
                        "b": pb and f"{pb['rows']} rows {pb['sha256'][:12]}"})
    return results


# ------------------------------------------------------------------ extracts (offline)

def extract_fingerprint(extract_dir):
    from pipeline.graph.load_neo4j import read_jsonl_gz

    parts = {name: content_digest(read_jsonl_gz(extract_dir / f"{name}.jsonl.gz"), ignore=set())
             for name in EXTRACT_FILES}
    return {"extract": str(extract_dir), "parts": parts, "overall_sha256": overall_digest(parts)}


# ------------------------------------------------------------------ live graph (read-only)

def graph_fingerprint(session):
    parts = {}
    for label in NODE_LABELS:
        rows = [r["p"] for r in session.run(f"MATCH (n:{label}) RETURN properties(n) AS p")]
        parts[f"node:{label}"] = content_digest(rows)
    for rel, (start, end) in REL_TYPES.items():
        cypher = (f"MATCH (a:{start})-[r:{rel}]->(b:{end}) "
                  f"RETURN a.{NODE_LABELS[start]} AS src, b.{NODE_LABELS[end]} AS dst, properties(r) AS p")
        rows = [{**r["p"], "_src": r["src"], "_dst": r["dst"]} for r in session.run(cypher)]
        parts[f"rel:{rel}"] = content_digest(rows)

    # Anything outside the design would not be caught above, so count it explicitly.
    labels = sorted(r["label"] for r in session.run("CALL db.labels() YIELD label RETURN label"))
    types = sorted(r["t"] for r in session.run("CALL db.relationshipTypes() YIELD relationshipType AS t RETURN t"))
    total_nodes = session.run("MATCH (n) RETURN count(n) AS c").single()["c"]
    total_rels = session.run("MATCH ()-[r]->() RETURN count(r) AS c").single()["c"]
    load_ids = sorted(r["id"] for r in session.run(
        "MATCH (n) WHERE n.load_id IS NOT NULL RETURN DISTINCT n.load_id AS id"))
    return {
        "parts": parts,
        "overall_sha256": overall_digest(parts),
        "labels": labels,
        "relationship_types": types,
        "total_nodes": total_nodes,
        "total_relationships": total_rels,
        "unexpected_nodes": total_nodes - sum(p["rows"] for k, p in parts.items() if k.startswith("node:")),
        "unexpected_relationships": total_rels - sum(p["rows"] for k, p in parts.items() if k.startswith("rel:")),
        "load_ids": load_ids,
    }


# ------------------------------------------------------------------ run-all (tests A, B, C)

def newest(paths):
    paths = sorted(paths)
    return paths[-1] if paths else None


def evaluate_run(fp1, fp2, fp3, extract_cmp, load2, load3):
    """Pure pass/fail logic for run-all. Inputs are fingerprints, compare results, load stats."""
    def same(a, b):
        return all(r["passed"] for r in compare_parts(a["parts"], b["parts"]))

    def clean_load(stats):
        d = stats.get("cleanup_deleted") or {}
        return stats.get("status") == "success" and d.get("relationships") == 0 and d.get("nodes") == 0

    def clean_fp(fp):
        return len(fp["load_ids"]) == 1 and not fp["unexpected_nodes"] and not fp["unexpected_relationships"]

    checks = [
        ("A: reload same extract -> identical graph", same(fp1, fp2)),
        ("A: reload succeeded, cleanup deleted 0/0", clean_load(load2)),
        ("B: fresh extract content identical to first extract", all(r["passed"] for r in extract_cmp)),
        ("C: load of fresh extract -> identical graph", same(fp1, fp3)),
        ("C: load succeeded, cleanup deleted 0/0", clean_load(load3)),
        ("every fingerprint: one load_id, no unexpected elements", all(clean_fp(f) for f in (fp1, fp2, fp3))),
    ]
    return [{"check": name, "passed": bool(ok)} for name, ok in checks]


def take_fingerprint(tag):
    from neo4j import READ_ACCESS, GraphDatabase

    from pipeline.common.settings import REPO_ROOT
    from pipeline.graph.load_neo4j import neo4j_config

    uri, user, password, database = neo4j_config()
    driver = GraphDatabase.driver(uri, auth=(user, password))
    try:
        with driver.session(database=database, default_access_mode=READ_ACCESS) as session:
            result = graph_fingerprint(session)
    finally:
        driver.close()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    result = {"taken_utc": stamp, "tag": tag, **result}
    out_dir = REPO_ROOT / "data" / "local" / "graph" / "fingerprints"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{stamp}_{tag}.json"
    out.write_text(json.dumps(result, indent=2))
    return out, result


def run_all():
    import subprocess
    import sys

    from pipeline.common.settings import REPO_ROOT
    from pipeline.graph.load_neo4j import latest_validated_extract

    graph_root = REPO_ROOT / "data" / "local" / "graph"

    def step(*args):
        print("\n$ python -m", " ".join(args), flush=True)
        subprocess.run([sys.executable, "-m", *args], cwd=REPO_ROOT, check=True)

    first = latest_validated_extract(graph_root)
    print(f"Baseline extract: {first.name}")
    fp1_path, fp1 = take_fingerprint("load1")
    print(f"Fingerprint 1: {fp1_path.name}")

    step("pipeline.graph.load_neo4j", "--extract", str(first))                  # test A
    load2 = json.loads(newest(first.glob("load_*.json")).read_text())
    fp2_path, fp2 = take_fingerprint("load2")

    step("pipeline.graph.extract")                                                # test B
    second = latest_validated_extract(graph_root)
    if second == first:
        raise RuntimeError("No new validated extract was written")
    extract_cmp = compare_parts(extract_fingerprint(first)["parts"], extract_fingerprint(second)["parts"])

    step("pipeline.graph.load_neo4j", "--extract", str(second))                 # test C
    load3 = json.loads(newest(second.glob("load_*.json")).read_text())
    fp3_path, fp3 = take_fingerprint("load3")

    checks = evaluate_run(fp1, fp2, fp3, extract_cmp, load2, load3)
    report = {
        "finished_utc": datetime.now(timezone.utc).isoformat(),
        "status": "repeatable" if all(c["passed"] for c in checks) else "not_repeatable",
        "checks": checks,
        "extracts": [first.name, second.name],
        "loads": [load2.get("load_id"), load3.get("load_id")],
        "fingerprints": [fp1_path.name, fp2_path.name, fp3_path.name],
        "graph_overall_sha256": [fp1["overall_sha256"], fp2["overall_sha256"], fp3["overall_sha256"]],
        "extract_comparison": extract_cmp,
        "load_seconds": [load2.get("timings_seconds", {}).get("total"), load3.get("timings_seconds", {}).get("total")],
    }
    out = graph_root / f"repeatability_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
    out.write_text(json.dumps(report, indent=2))
    print()
    for c in checks:
        print(f"  {'PASS' if c['passed'] else 'FAIL'}  {c['check']}")
    print(f"RESULT: {report['status'].upper()}   report: {out}")
    return 0 if report["status"] == "repeatable" else 1


# ------------------------------------------------------------------ CLI

def _print_results(results, title):
    print(title)
    for r in results:
        print(f"  {'PASS' if r['passed'] else 'FAIL'}  {r['item']:<16} A: {r['a']}   B: {r['b']}")
    ok = all(r["passed"] for r in results)
    print("RESULT:", "IDENTICAL" if ok else "DIFFERENT")
    return 0 if ok else 1


def main():
    parser = argparse.ArgumentParser(description="Neo4j graph repeatability test (read-only)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    fp = sub.add_parser("fingerprint", help="hash the live graph content")
    fp.add_argument("--tag", default="snapshot", help="label used in the output file name")
    cmp_ = sub.add_parser("compare", help="compare two fingerprint JSON files")
    cmp_.add_argument("a", type=Path)
    cmp_.add_argument("b", type=Path)
    ce = sub.add_parser("compare-extracts", help="compare the content of two extract folders")
    ce.add_argument("a", type=Path)
    ce.add_argument("b", type=Path)
    sub.add_parser("run-all", help="tests A, B, C in one command (calls the loader and extractor)")
    args = parser.parse_args()

    if args.cmd == "run-all":
        return run_all()

    if args.cmd == "compare":
        fa, fb = json.loads(args.a.read_text()), json.loads(args.b.read_text())
        code = _print_results(compare_parts(fa["parts"], fb["parts"]), f"Graph: {args.a.name} vs {args.b.name}")
        for key in ("unexpected_nodes", "unexpected_relationships"):
            if fa.get(key) or fb.get(key):
                print(f"  FAIL  {key}: A={fa.get(key)} B={fb.get(key)}")
                code = 1
        return code

    if args.cmd == "compare-extracts":
        fa, fb = extract_fingerprint(args.a), extract_fingerprint(args.b)
        return _print_results(compare_parts(fa["parts"], fb["parts"]), f"Extract content: {args.a.name} vs {args.b.name}")

    # fingerprint
    out, result = take_fingerprint(args.tag)
    for name, p in result["parts"].items():
        print(f"  {name:<16} {p['rows']:>7} rows  {p['sha256'][:12]}")
    print(f"  load_ids: {result['load_ids']}")
    print(f"  unexpected nodes/rels: {result['unexpected_nodes']}/{result['unexpected_relationships']}")
    print(f"Fingerprint: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
