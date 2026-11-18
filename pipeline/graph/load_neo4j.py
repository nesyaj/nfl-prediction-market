# Loads a validated Gold extract into Neo4j (AuraDB) as the wallet-participation graph.
#
#   python -m pipeline.graph.load_neo4j                 load the newest validated extract
#   python -m pipeline.graph.load_neo4j --extract DIR   load a specific extract folder
#   python -m pipeline.graph.load_neo4j --check-only    verify the manifest and files; no Neo4j
#
# Safety rules (docs/data_model/graph.md, section 6):
#   1. Refuse any extract whose manifest is not "validated" or whose files do not match it.
#   2. MERGE on source keys, then SET n = props (full overwrite, never increment).
#   3. Every node and relationship gets this run's load_id.
#   4. Stale cleanup (load_id <> current) runs ONLY after every batch committed AND the
#      post-load counts and sums equal the manifest. Any failure before that skips cleanup.
#
# Credentials: NEO4J_URI, NEO4J_USERNAME, NEO4J_PASSWORD, NEO4J_DATABASE in .env.

import argparse
import gzip
import hashlib
import json
import os
import time
from datetime import datetime
from pathlib import Path

from pipeline.graph.extract import TRADED_PROPS

BATCH_SIZE = 5000
FILES = ("teams", "weeks", "games", "markets", "traders", "traded")
NOTIONAL_TOLERANCE = 0.01   # Neo4j stores floats; exact values stay in MySQL


class ManifestError(Exception):
    """The extract is not safe to load."""


class LoadValidationError(Exception):
    """Neo4j does not match the manifest after loading; cleanup is skipped."""


# ------------------------------------------------------------------ manifest

def latest_validated_extract(graph_root):
    """Newest extract folder whose manifest says validated."""
    candidates = sorted(graph_root.glob("graph_extract_*/manifest.json"), reverse=True)
    for path in candidates:
        if json.loads(path.read_text()).get("status") == "validated":
            return path.parent
    raise ManifestError(f"No validated extract under {graph_root}. Run python -m pipeline.graph.extract")


def verify_manifest(extract_dir):
    """Return the manifest if the extract is complete and unchanged; raise ManifestError otherwise."""
    path = extract_dir / "manifest.json"
    if not path.exists():
        raise ManifestError(f"{path} missing: the extract did not finish")
    manifest = json.loads(path.read_text())
    if manifest.get("status") != "validated":
        raise ManifestError(f"Manifest status is {manifest.get('status')!r}, not 'validated'")
    if any(not c["passed"] for c in manifest.get("checks", [])):
        raise ManifestError("Manifest lists a failed check")
    if manifest.get("traded_properties") != TRADED_PROPS:
        raise ManifestError("Manifest TRADED properties differ from the approved 29")
    for name in FILES:
        info = manifest["files"].get(name)
        if info is None:
            raise ManifestError(f"Manifest has no entry for {name}")
        file_path = extract_dir / info["file"]
        if not file_path.exists():
            raise ManifestError(f"{file_path.name} missing")
        if hashlib.sha256(file_path.read_bytes()).hexdigest() != info["sha256"]:
            raise ManifestError(f"{file_path.name} SHA-256 does not match the manifest")
        if sum(1 for _ in read_jsonl_gz(file_path)) != info["rows"]:
            raise ManifestError(f"{file_path.name} row count does not match the manifest")
    return manifest


def read_jsonl_gz(path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


# ------------------------------------------------------------------ row conversion

TIME_PROPS = {"kickoff_utc", "first_seen_utc"} | {p for p in TRADED_PROPS if p.endswith("_utc")}
FLOAT_PROPS = {"home_settlement_price", "away_settlement_price"} | {
    p for p in TRADED_PROPS if p.endswith("_shares") or p.endswith("_notional_usd")}

# Node properties per label (design section 2). Keys are included; relationship columns are not.
NODE_PROPS = {
    "Team": ["team_code", "team_name", "conference", "division"],
    "Week": ["week_id", "season", "week"],
    "Game": ["game_id", "season", "week", "game_type", "kickoff_utc", "home_score", "away_score",
             "is_tie", "winner_team_code"],
    "Market": ["condition_id", "market_id", "event_slug", "question", "home_token_id", "away_token_id",
               "home_settlement_price", "away_settlement_price", "settlement_status", "winner_team_code"],
    "Trader": ["proxy_wallet", "first_seen_utc"],
}


def convert(name, value):
    """Extract JSON -> Neo4j types: ISO strings to datetimes, decimal strings to floats."""
    if value is None:
        return None
    if name in TIME_PROPS:
        return datetime.fromisoformat(value)
    if name in FLOAT_PROPS or name == "notional_usd":
        return float(value)
    return value


def props(row, names):
    return {n: convert(n, row[n]) for n in names}


def batches(rows, size=BATCH_SIZE):
    for start in range(0, len(rows), size):
        yield rows[start:start + size]


# ------------------------------------------------------------------ Cypher

CONSTRAINTS = [
    "CREATE CONSTRAINT trader_wallet IF NOT EXISTS FOR (n:Trader) REQUIRE n.proxy_wallet IS UNIQUE",
    "CREATE CONSTRAINT market_condition IF NOT EXISTS FOR (n:Market) REQUIRE n.condition_id IS UNIQUE",
    "CREATE CONSTRAINT game_id IF NOT EXISTS FOR (n:Game) REQUIRE n.game_id IS UNIQUE",
    "CREATE CONSTRAINT week_id IF NOT EXISTS FOR (n:Week) REQUIRE n.week_id IS UNIQUE",
    "CREATE CONSTRAINT team_code IF NOT EXISTS FOR (n:Team) REQUIRE n.team_code IS UNIQUE",
]

KEYS = {"Team": "team_code", "Week": "week_id", "Game": "game_id",
        "Market": "condition_id", "Trader": "proxy_wallet"}


def node_cypher(label):
    key = KEYS[label]
    return (f"UNWIND $rows AS row "
            f"MERGE (n:{label} {{{key}: row.{key}}}) "
            f"SET n = row, n.load_id = $load_id "
            f"RETURN count(n) AS written")


# Each statement MATCHes both ends; a missing end returns fewer rows than sent and the batch fails.
GAME_RELS_CYPHER = """
UNWIND $rows AS row
MATCH (g:Game {game_id: row.game_id})
MATCH (w:Week {week_id: row.week_id})
MATCH (h:Team {team_code: row.home_team_code})
MATCH (a:Team {team_code: row.away_team_code})
MERGE (g)-[r1:IN_WEEK]->(w) SET r1.load_id = $load_id
MERGE (g)-[r2:HOME]->(h)    SET r2.load_id = $load_id
MERGE (g)-[r3:AWAY]->(a)    SET r3.load_id = $load_id
RETURN count(g) AS written
"""

MARKET_RELS_CYPHER = """
UNWIND $rows AS row
MATCH (m:Market {condition_id: row.condition_id})
MATCH (g:Game {game_id: row.game_id})
MERGE (m)-[r:FOR_GAME]->(g) SET r.load_id = $load_id
RETURN count(m) AS written
"""

TRADED_CYPHER = """
UNWIND $rows AS row
MATCH (t:Trader {proxy_wallet: row.proxy_wallet})
MATCH (m:Market {condition_id: row.condition_id})
MERGE (t)-[r:TRADED]->(m)
SET r = row.props, r.load_id = $load_id
RETURN count(r) AS written
"""

# Post-load checks, restricted to elements written by this load.
COUNT_NODES = "MATCH (n:{label}) WHERE n.load_id = $load_id RETURN count(n) AS c"
COUNT_RELS = "MATCH ()-[r:{rel}]->() WHERE r.load_id = $load_id RETURN count(r) AS c"
TRADED_SUMS = """
MATCH ()-[r:TRADED]->() WHERE r.load_id = $load_id
RETURN sum(r.trades) AS trades, sum(r.notional_usd) AS notional,
       sum(CASE WHEN r.pre_trades > 0 THEN 1 ELSE 0 END) AS pregame_rels
"""
GAME_SHAPE = """
MATCH (g:Game) WHERE g.load_id = $load_id
OPTIONAL MATCH (g)-[h:HOME]->(:Team) WITH g, count(h) AS homes
OPTIONAL MATCH (g)-[a:AWAY]->(:Team) WITH g, homes, count(a) AS aways
OPTIONAL MATCH (g)-[w:IN_WEEK]->(:Week) WITH g, homes, aways, count(w) AS weeks
OPTIONAL MATCH (:Market)-[f:FOR_GAME]->(g) WITH g, homes, aways, weeks, count(f) AS markets
RETURN sum(CASE WHEN homes = 1 AND aways = 1 AND weeks = 1 AND markets = 1 THEN 0 ELSE 1 END) AS bad
"""
DUPLICATE_TRADED = """
MATCH (t:Trader)-[r:TRADED]->(m:Market)
WITH t, m, count(r) AS n WHERE n > 1
RETURN count(*) AS c
"""

# Cleanup: anything without the current load_id is stale (corrected or removed upstream).
STALE_RELS = """
MATCH ()-[r]->() WHERE type(r) IN ['TRADED','FOR_GAME','IN_WEEK','HOME','AWAY']
  AND (r.load_id IS NULL OR r.load_id <> $load_id)
WITH r LIMIT 10000 DELETE r RETURN count(*) AS deleted
"""
STALE_NODES = """
MATCH (n) WHERE (n:Trader OR n:Market OR n:Game OR n:Week OR n:Team)
  AND (n.load_id IS NULL OR n.load_id <> $load_id)
WITH n LIMIT 10000 DETACH DELETE n RETURN count(*) AS deleted
"""
TOTAL_NODES = "MATCH (n:{label}) RETURN count(n) AS c"
TOTAL_RELS = "MATCH ()-[r:{rel}]->() RETURN count(r) AS c"


# ------------------------------------------------------------------ expected counts and checks

def expected_counts(manifest):
    rows = {name: manifest["files"][name]["rows"] for name in FILES}
    nodes = {"Team": rows["teams"], "Week": rows["weeks"], "Game": rows["games"],
             "Market": rows["markets"], "Trader": rows["traders"]}
    rels = {"TRADED": rows["traded"], "FOR_GAME": rows["markets"], "IN_WEEK": rows["games"],
            "HOME": rows["games"], "AWAY": rows["games"]}
    return nodes, rels


def compare(name, actual, expected, results, tolerance=0):
    ok = abs((actual or 0) - expected) <= tolerance
    results.append({"check": name, "passed": ok, "actual": actual, "expected": expected})
    return ok


# ------------------------------------------------------------------ Neo4j operations

def _run(session, cypher, **params):
    return session.execute_write(lambda tx: tx.run(cypher, **params).single())


def _read(session, cypher, **params):
    return session.execute_read(lambda tx: tx.run(cypher, **params).single())


def write_batches(session, cypher, rows, load_id, label, log):
    written = 0
    for batch in batches(rows):
        n = _run(session, cypher, rows=batch, load_id=load_id)["written"]
        if n != len(batch):
            raise LoadValidationError(f"{label}: wrote {n} of {len(batch)} rows in a batch "
                                      "(a MATCH found no node); stopping before cleanup")
        written += n
    log.info(f"{label}: {written:,} written")
    return written


def load(session, extract_dir, manifest, load_id, log):
    data = {name: list(read_jsonl_gz(extract_dir / manifest["files"][name]["file"])) for name in FILES}

    for stmt in CONSTRAINTS:                      # constraints before any data
        session.run(stmt).consume()
    log.info(f"Constraints: {len(CONSTRAINTS)} ensured")

    write_batches(session, node_cypher("Team"), [props(r, NODE_PROPS["Team"]) for r in data["teams"]],
                  load_id, "Team", log)
    write_batches(session, node_cypher("Week"), [props(r, NODE_PROPS["Week"]) for r in data["weeks"]],
                  load_id, "Week", log)
    write_batches(session, node_cypher("Game"), [props(r, NODE_PROPS["Game"]) for r in data["games"]],
                  load_id, "Game", log)
    write_batches(session, GAME_RELS_CYPHER,
                  [{k: r[k] for k in ("game_id", "week_id", "home_team_code", "away_team_code")}
                   for r in data["games"]], load_id, "IN_WEEK/HOME/AWAY", log)
    write_batches(session, node_cypher("Market"),
                  [props(r, NODE_PROPS["Market"]) for r in data["markets"]], load_id, "Market", log)
    write_batches(session, MARKET_RELS_CYPHER,
                  [{"condition_id": r["condition_id"], "game_id": r["game_id"]} for r in data["markets"]],
                  load_id, "FOR_GAME", log)
    write_batches(session, node_cypher("Trader"),
                  [props(r, NODE_PROPS["Trader"]) for r in data["traders"]], load_id, "Trader", log)
    write_batches(session, TRADED_CYPHER,
                  [{"proxy_wallet": r["proxy_wallet"], "condition_id": r["condition_id"],
                    "props": props(r, TRADED_PROPS)} for r in data["traded"]],
                  load_id, "TRADED", log)


def validate_load(session, manifest, load_id):
    """Counts and sums of this load's elements must equal the manifest before any cleanup."""
    results = []
    exp_nodes, exp_rels = expected_counts(manifest)
    for label, n in exp_nodes.items():
        compare(f"{label} nodes (this load)", _read(session, COUNT_NODES.format(label=label),
                                                    load_id=load_id)["c"], n, results)
    for rel, n in exp_rels.items():
        compare(f"{rel} relationships (this load)", _read(session, COUNT_RELS.format(rel=rel),
                                                          load_id=load_id)["c"], n, results)
    sums = _read(session, TRADED_SUMS, load_id=load_id)
    ref = manifest["gold_reference"]
    compare("sum(TRADED.trades) = gold fact_trade", sums["trades"], ref["trades"], results)
    compare("sum(TRADED.notional_usd) = gold notional (float, +/- $0.01)", sums["notional"],
            float(ref["notional_usd"]), results, tolerance=NOTIONAL_TOLERANCE)
    compare("TRADED with pregame activity", sums["pregame_rels"], manifest["pregame_traded_rows"], results)
    compare("every Game has 1 HOME, 1 AWAY, 1 IN_WEEK, 1 Market",
            _read(session, GAME_SHAPE, load_id=load_id)["bad"], 0, results)
    compare("no duplicate TRADED per Trader x Market", _read(session, DUPLICATE_TRADED)["c"], 0, results)
    return results


def cleanup(session, load_id, log):
    deleted = {"relationships": 0, "nodes": 0}
    for kind, cypher in (("relationships", STALE_RELS), ("nodes", STALE_NODES)):
        while True:
            n = _run(session, cypher, load_id=load_id)["deleted"]
            deleted[kind] += n
            if n == 0:
                break
    log.info(f"Cleanup: deleted {deleted['relationships']:,} stale relationships, "
             f"{deleted['nodes']:,} stale nodes")
    return deleted


def validate_totals(session, manifest):
    """After cleanup, the whole graph (not just this load) must equal the manifest."""
    results = []
    exp_nodes, exp_rels = expected_counts(manifest)
    for label, n in exp_nodes.items():
        compare(f"{label} nodes (total)", _read(session, TOTAL_NODES.format(label=label))["c"], n, results)
    for rel, n in exp_rels.items():
        compare(f"{rel} relationships (total)", _read(session, TOTAL_RELS.format(rel=rel))["c"], n, results)
    return results


def _log_checks(results, log):
    for c in results:
        log.info(f"{'PASS' if c['passed'] else 'FAIL'}  {c['check']}: "
                 f"{c['actual']} (expected {c['expected']})")


def load_validate_cleanup(session, extract_dir, manifest, load_id, log, stats):
    """The only path to cleanup: load -> post-load checks pass -> cleanup -> total checks."""
    t = time.perf_counter()
    load(session, extract_dir, manifest, load_id, log)
    stats["timings_seconds"]["load"] = round(time.perf_counter() - t, 1)

    t = time.perf_counter()
    stats["post_load_checks"] = validate_load(session, manifest, load_id)
    stats["timings_seconds"]["post_load_checks"] = round(time.perf_counter() - t, 1)
    _log_checks(stats["post_load_checks"], log)
    failed = [c for c in stats["post_load_checks"] if not c["passed"]]
    if failed:
        raise LoadValidationError(f"{len(failed)} post-load check(s) failed; cleanup skipped")

    t = time.perf_counter()                       # safe: every batch committed and validated
    stats["cleanup_deleted"] = cleanup(session, load_id, log)
    stats["cleanup_ran"] = True
    stats["timings_seconds"]["cleanup"] = round(time.perf_counter() - t, 1)

    stats["final_checks"] = validate_totals(session, manifest)
    _log_checks(stats["final_checks"], log)
    if any(not c["passed"] for c in stats["final_checks"]):
        raise LoadValidationError("Graph totals differ from the manifest after cleanup")


# ------------------------------------------------------------------ main

def neo4j_config():
    from pipeline.common.settings import load_env_file

    load_env_file()
    missing = [k for k in ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD") if not os.environ.get(k)]
    if missing:
        raise RuntimeError(f"Set these values in .env: {', '.join(missing)}")
    return (os.environ["NEO4J_URI"], os.environ["NEO4J_USERNAME"], os.environ["NEO4J_PASSWORD"],
            os.environ.get("NEO4J_DATABASE") or "neo4j")


def main():
    from pipeline.common.run_context import get_logger, new_run_id, utc_now_iso
    from pipeline.common.settings import REPO_ROOT

    parser = argparse.ArgumentParser(description="Load a validated Gold extract into Neo4j")
    parser.add_argument("--extract", type=Path, help="extract folder (default: newest validated)")
    parser.add_argument("--check-only", action="store_true", help="verify manifest and files only")
    args = parser.parse_args()

    load_id = new_run_id("graph_load")
    log = get_logger(load_id, REPO_ROOT / "data" / "local" / "logs")
    graph_root = REPO_ROOT / "data" / "local" / "graph"
    extract_dir = args.extract or latest_validated_extract(graph_root)
    manifest = verify_manifest(extract_dir)          # raises before touching Neo4j
    log.info(f"Extract {manifest['run_id']}: manifest validated, files match hashes and row counts")
    if args.check_only:
        return 0

    stats = {"load_id": load_id, "extract_run_id": manifest["run_id"], "started_utc": utc_now_iso(),
             "status": "failed", "cleanup_ran": False, "timings_seconds": {}, "error": None}
    started = time.perf_counter()
    uri, user, password, database = neo4j_config()

    from neo4j import GraphDatabase

    driver = GraphDatabase.driver(uri, auth=(user, password))
    try:
        driver.verify_connectivity()
        with driver.session(database=database) as session:
            load_validate_cleanup(session, extract_dir, manifest, load_id, log, stats)
        stats["status"] = "success"
    except Exception as exc:                          # recorded, then re-raised
        stats["error"] = f"{type(exc).__name__}: {exc}"
        log.error(stats["error"] + ("" if stats["cleanup_ran"] else " (no cleanup was run)"))
        raise
    finally:
        driver.close()
        stats["finished_utc"] = utc_now_iso()
        stats["timings_seconds"]["total"] = round(time.perf_counter() - started, 1)
        out = extract_dir / f"load_{load_id}.json"
        out.write_text(json.dumps(stats, indent=2, default=str))
        log.info(f"Load stats: {out} status={stats['status']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
