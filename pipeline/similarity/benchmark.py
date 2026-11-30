"""C5: SQL (MySQL gold) vs Cypher (Neo4j) benchmark for single-wallet similarity queries.

    python -m pipeline.similarity.benchmark                       # defaults: 5 wallets x 4 strata, 3 warm-ups, 30 runs
    python -m pipeline.similarity.benchmark --runs 10 --per-stratum 2 --queries wallet_summary neighbours
    python -m pipeline.similarity.benchmark --rds-class db.t4g.micro --aura-region us-east-1   # context notes

Protocol (docs/analytics/similarity.md section 6):
  * Same semantics: before timing, every (query, window, wallet) must return identical normalized
    results from both engines; a mismatch fails the run and is reported.
  * Wallets: degree strata (minimum, median, 90th percentile, maximum) per window, seeded.
  * 3 warm-ups, then N timed runs per query and wallet, alternating which engine goes first.
  * Client wall time (execute + fetch all rows) from this machine; median and p95.
  * Server-side evidence once per query and window: MySQL EXPLAIN ANALYZE and Neo4j PROFILE (db hits).
  * 'all' is like-for-like (agg_wallet_game vs TRADED). 'pre' is a different storage grain (SQL must
    aggregate fact_trade; no gold schema change, D-028) and is reported separately.
  * Engine-split evidence: Python bulk pass time vs median per-wallet query time x cohort size.
Hardware is not equivalent (RDS instance vs AuraDB Free) and network distance differs; both are recorded.

Writes data/local/similarity/benchmark_<timestamp>_<id>.json and .md. Read-only on both engines.
"""

import argparse
import json
import platform
import random
import statistics
import time
from pathlib import Path

import numpy as np

from pipeline.similarity import incidence, metrics, params, queries
from pipeline.similarity.crosscheck import Neo4jRunner

REPO = Path(__file__).resolve().parents[2]
OUT_ROOT = REPO / "data" / "local" / "similarity"
STRATA = {"min": 0.0, "median": 0.5, "p90": 0.9, "max": 1.0}


def choose_wallets(df, window, per_stratum=5, seed=params.NULLS["seed"]):
    """{stratum: [wallets]}: cohort wallets whose degree is closest to each degree quantile."""
    c = df[df[f"in_sim_cohort_{window}"] == 1].sort_values("proxy_wallet")
    deg = c[f"sim_degree_{window}"].to_numpy()
    rnd = random.Random(f"{seed}|benchmark|{window}")
    out = {}
    for name, q in STRATA.items():
        target = float(np.quantile(deg, q))
        dist = np.abs(deg - target)
        pool = c.proxy_wallet[dist == dist.min()].tolist()
        out[name] = sorted(rnd.sample(pool, min(per_stratum, len(pool))))
    return out


def summarize(times):
    t = sorted(times)
    return {"n": len(t), "median_ms": 1000 * statistics.median(t), "p95_ms": 1000 * t[min(len(t) - 1, int(0.95 * len(t)))],
            "mean_ms": 1000 * statistics.fmean(t), "min_ms": 1000 * t[0], "max_ms": 1000 * t[-1]}


class MySQLRunner:
    """run(name, params) on gold in a READ ONLY session; returns list of dicts."""

    def __init__(self):
        from pipeline.silver.rds_load import create_rds_engine

        self.engine = create_rds_engine()
        self.raw = self.engine.raw_connection()
        cur = self.raw.cursor()
        cur.execute("SET SESSION TRANSACTION READ ONLY")
        cur.execute("SET time_zone = '+00:00'")
        cur.close()

    def __call__(self, name, p):
        return self.execute(queries.sql(name, p["window"]), p)

    def execute(self, text, p):
        cur = self.raw.cursor()
        try:
            cur.execute(text, p)
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]
        finally:
            cur.close()
            self.raw.rollback()

    def explain(self, name, p):
        rows = self.execute("EXPLAIN ANALYZE " + queries.sql(name, p["window"]), p)
        return "\n".join(str(list(r.values())[0]) for r in rows)

    def server_info(self):
        r = self.execute("SELECT VERSION() AS version, @@version_comment AS comment, "
                         "@@innodb_buffer_pool_size AS buffer_pool_bytes", {})
        return r[0]

    def close(self):
        self.raw.close()
        self.engine.dispose()


def _db_hits(profile):
    if not profile:
        return None
    return int(profile.get("dbHits", 0) or 0) + sum(_db_hits(c) or 0 for c in profile.get("children", []))


def neo4j_profile(runner, name, p):
    text = "PROFILE " + queries.cypher(name)
    with runner.driver.session(database=runner.database) as s:
        result = s.run(text, p)
        rows = len(list(result))
        summary = result.consume()
    prof = summary.profile
    return {"db_hits": _db_hits(prof), "rows": rows,
            "result_available_after_ms": summary.result_available_after,
            "result_consumed_after_ms": summary.result_consumed_after,
            "root_operator": prof.get("operatorType") if prof else None}


def equivalent(sql_run, cy_run, name, p):
    a, b = queries.normalize(sql_run(name, p)), queries.normalize(cy_run(name, p))
    ok, detail = queries.compare(name, a, b)
    return ok, detail, len(a)


def time_pair(sql_run, cy_run, name, p, warmups, runs):
    for _ in range(warmups):
        sql_run(name, p)
        cy_run(name, p)
    out = {"sql": [], "cypher": []}
    for i in range(runs):
        order = (("sql", sql_run), ("cypher", cy_run)) if i % 2 == 0 else (("cypher", cy_run), ("sql", sql_run))
        for engine, fn in order:
            t = time.perf_counter()
            fn(name, p)
            out[engine].append(time.perf_counter() - t)
    return out


def run_benchmark(sql_run, cy_run, df, scope, sim, query_names, per_stratum, warmups, runs, log=None):
    results, mismatches, timings = [], [], {}
    for window in params.WINDOWS:
        wallets = choose_wallets(df, window, per_stratum)
        for stratum, ids in wallets.items():
            for wallet in ids:
                p = queries.parameters(window, wallet, scope, sim)
                nb = queries.normalize(sql_run("neighbours", p))
                other = nb[0]["neighbour"] if nb else wallet
                for name in query_names:
                    pq = queries.parameters(window, wallet, scope, sim, other=other)
                    ok, detail, n_rows = equivalent(sql_run, cy_run, name, pq)
                    if not ok:
                        mismatches.append({"query": name, "window": window, "wallet": wallet, "detail": detail})
                    t = time_pair(sql_run, cy_run, name, pq, warmups, runs)
                    degree = int(df.set_index("proxy_wallet").loc[wallet, f"sim_degree_{window}"])
                    results.append({"query": name, "window": window, "stratum": stratum, "wallet": wallet,
                                    "degree": degree, "rows": n_rows, "equivalent": ok,
                                    "sql": summarize(t["sql"]), "cypher": summarize(t["cypher"])})
                    for engine in ("sql", "cypher"):
                        timings.setdefault((name, window, engine), []).extend(t[engine])
                if log:
                    log.info(f"{window} {stratum} {wallet[:10]} done")
    overall = [{"query": n, "window": w, "engine": e, **summarize(v)} for (n, w, e), v in sorted(timings.items())]
    return results, overall, mismatches


def python_bulk(wm, sim, repeats=3):
    out = {}
    for window in params.WINDOWS:
        best = []
        for _ in range(repeats):
            t = time.perf_counter()
            inc = incidence.build_incidence(wm, window, sim["min_degree"])
            metrics.wallet_summaries(inc, sim["k"], sim["tau"], sim["min_shared"])
            best.append(time.perf_counter() - t)
        out[window] = {"cohort": int(inc.n), "seconds_median": statistics.median(best)}
    return out


def markdown(report):
    lines = [f"# Similarity benchmark {report['run_id']}", "",
             f"Status: **{report['status']}**. Equivalence mismatches: {len(report['mismatches'])}. "
             f"Runs per wallet and query: {report['parameters']['runs']} (after {report['parameters']['warmups']} warm-ups).",
             "", "| Query | Window | Engine | n | Median ms | p95 ms |", "|---|---|---|---|---|---|"]
    for r in report["overall"]:
        lines.append(f"| {r['query']} | {r['window']} | {r['engine']} | {r['n']} | {r['median_ms']:.1f} | {r['p95_ms']:.1f} |")
    lines += ["", "`pre` SQL aggregates `fact_trade` (different storage grain from TRADED); `all` is like-for-like.",
              "", "| Window | Cohort | Python bulk s | SQL per-wallet x cohort s | Cypher per-wallet x cohort s |",
              "|---|---|---|---|---|"]
    for w, v in report["engine_split"].items():
        lines.append(f"| {w} | {v['cohort']} | {v['python_bulk_seconds']:.2f} | {v['sql_extrapolated_seconds']:.0f} | "
                     f"{v['cypher_extrapolated_seconds']:.0f} |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    from neo4j import GraphDatabase

    from pipeline.common.run_context import get_logger, new_run_id, utc_now_iso
    from pipeline.graph.load_neo4j import neo4j_config
    from pipeline.similarity import dataset
    from pipeline.similarity.sources import run_gold

    parser = argparse.ArgumentParser(description="C5: SQL vs Cypher similarity benchmark")
    parser.add_argument("--run", help="similarity run_id (default: newest gold run, validated or provisional)")
    parser.add_argument("--queries", nargs="+", default=list(queries.QUERIES), choices=list(queries.QUERIES))
    parser.add_argument("--per-stratum", type=int, default=5)
    parser.add_argument("--warmups", type=int, default=3)
    parser.add_argument("--runs", type=int, default=30)
    parser.add_argument("--rds-class", default=None, help="context note, e.g. db.t4g.micro")
    parser.add_argument("--aura-region", default=None, help="context note")
    parser.add_argument("--client-location", default=None, help="context note")
    args = parser.parse_args(argv)
    run_id = new_run_id("similarity_benchmark")
    log = get_logger(run_id, REPO / "data" / "local" / "logs")
    ds = dataset.load_similarity(args.run, source=None if args.run else "gold", allow_provisional=True)
    scope, sim = ds.manifest["parameters"]["scope"], ds.manifest["parameters"]["similarity"]
    started = utc_now_iso()

    sql_run = MySQLRunner()
    uri, user, password, database = neo4j_config()
    try:
        with GraphDatabase.driver(uri, auth=(user, password)) as driver:
            driver.verify_connectivity()
            cy_run = Neo4jRunner(driver, database)
            context = {"mysql": sql_run.server_info(), "neo4j": cy_run.server_info(),
                       "client": {"platform": platform.platform(), "python": platform.python_version()},
                       "notes": {"rds_class": args.rds_class, "aura_region": args.aura_region,
                                 "client_location": args.client_location}}
            results, overall, mismatches = run_benchmark(sql_run, cy_run, ds.df, scope, sim, args.queries,
                                                         args.per_stratum, args.warmups, args.runs, log)
            server = []
            for window in params.WINDOWS:
                wallet = choose_wallets(ds.df, window, 1)["median"][0]
                p = queries.parameters(window, wallet, scope, sim)
                nb = queries.normalize(sql_run("neighbours", p))
                pq = queries.parameters(window, wallet, scope, sim, other=nb[0]["neighbour"] if nb else wallet)
                for name in args.queries:
                    server.append({"query": name, "window": window, "wallet": wallet,
                                   "mysql_explain_analyze": sql_run.explain(name, pq),
                                   "neo4j_profile": neo4j_profile(cy_run, name, pq)})
        t = time.perf_counter()
        wm, _, _ = run_gold(scope)
        log.info(f"gold incidence read in {time.perf_counter() - t:.1f} s")
        bulk = python_bulk(wm, sim)
    finally:
        sql_run.close()
    split = {}
    for window, v in bulk.items():
        per = {e: statistics.median([r[e]["median_ms"] for r in results if r["window"] == window
                                     and r["query"] == "wallet_summary"] or [float("nan")]) / 1000
               for e in ("sql", "cypher")}
        split[window] = {"cohort": v["cohort"], "python_bulk_seconds": v["seconds_median"],
                         "sql_extrapolated_seconds": per["sql"] * v["cohort"],
                         "cypher_extrapolated_seconds": per["cypher"] * v["cohort"]}
    status = "validated" if not mismatches else "failed"
    report = {"run_id": run_id, "status": status, "similarity_run": ds.run_id,
              "similarity_run_status": ds.manifest["status"], "started_utc": started, "finished_utc": utc_now_iso(),
              "parameters": {"queries": args.queries, "per_stratum": args.per_stratum, "warmups": args.warmups,
                             "runs": args.runs, "scope": scope, "similarity": sim},
              "context": context, "mismatches": mismatches, "overall": overall, "per_wallet": results,
              "server_side": server, "engine_split": split}
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    stem = OUT_ROOT / f"benchmark_{run_id.removeprefix('similarity_benchmark_')}"
    stem.with_suffix(".json").write_text(json.dumps(report, indent=2, default=str))
    stem.with_suffix(".md").write_text(markdown(report))
    log.info(f"status={status}; {len(mismatches)} mismatches; report {stem}.json")
    return 0 if status == "validated" else 1


if __name__ == "__main__":
    raise SystemExit(main())
