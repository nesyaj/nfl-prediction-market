"""C4 cross-engine validation: Neo4j Cypher vs the Python similarity dataset (VC4).

    python -m pipeline.similarity.crosscheck                     # newest validated (or provisional) gold run
    python -m pipeline.similarity.crosscheck --run <run_id> --per-band 6

For 30 degree-stratified wallets in each window (6 per degree band: 3, 4-5, 6-10, 11-20, 21+):
    C1v   all seven metrics equal the parquet (counts exact, Jaccard values within 1e-12)
    C1    top-k list is ordered, its first value equals max_jaccard, its padded mean equals topk_jaccard
    C2s   pair summary for the wallet and its first neighbour agrees with C1 (shared, Jaccard)
    C2    one detail row per shared market
    C3    neighbour counts add up to the neighbours' degrees from C1; flagged markets <= wallet degree
plus a scope check: TRADED relationships (all, with pregame trades) equal the similarity incidence.

Writes data/local/similarity/crosscheck_<timestamp>_<id>.json; status "validated" only if all pass.
Read-only: every Cypher query runs in a READ transaction. Observed similarity columns do not depend on
the null-model criteria, so a run whose status is "provisional" (amended null criteria pending
approval) may be cross-checked; the report records the run status.
"""

import argparse
import json
import random
import time
from pathlib import Path

from pipeline.similarity import params, queries, simulate

REPO = Path(__file__).resolve().parents[2]
OUT_ROOT = REPO / "data" / "local" / "similarity"
METRICS = ("degree", "max_jaccard", "topk_jaccard", "n_share_any", "coparticipants", "n_neighbours", "n_identical")
FLOAT_METRICS = ("max_jaccard", "topk_jaccard")
TOL = 1e-12
TRADED_COUNTS = ("MATCH ()-[r:TRADED]->() "
                 "RETURN count(r) AS traded, sum(CASE WHEN r.pre_trades > 0 THEN 1 ELSE 0 END) AS traded_pre")


def sample_wallets(df, window, per_band=6, seed=params.NULLS["seed"]):
    """Degree-stratified, seeded, deterministic sample of cohort wallets."""
    c = df[df[f"in_sim_cohort_{window}"] == 1].sort_values("proxy_wallet")
    rnd = random.Random(f"{seed}|crosscheck|{window}")
    out = []
    for band, mask in simulate.band_masks(c[f"sim_degree_{window}"].to_numpy()).items():
        ids = c.proxy_wallet[mask].tolist()
        out += sorted(rnd.sample(ids, min(per_band, len(ids))))
    return out


def expected_metrics(df, window, wallet):
    row = df.set_index("proxy_wallet").loc[wallet]
    out = {"degree": int(row[f"sim_degree_{window}"])}
    for m in METRICS[1:]:
        out[m] = row[f"sim_{m}_{window}"]
    return {k: (float(v) if k in FLOAT_METRICS else int(v)) for k, v in out.items()}


def _check(results, name, passed, detail=""):
    results.append({"check": name, "passed": bool(passed), "detail": detail})


def check_wallet(run_query, df, window, wallet, scope, sim):
    """All query checks for one wallet. Returns (checks, timings)."""
    res, timings = [], {}
    exp = expected_metrics(df, window, wallet)
    p = queries.parameters(window, wallet, scope, sim)

    t = time.perf_counter()
    rows = queries.normalize(run_query("wallet_summary", p))
    timings["wallet_summary"] = time.perf_counter() - t
    got = rows[0] if rows else {"degree": exp["degree"], **{m: 0 for m in METRICS[1:]}}
    bad = [m for m in METRICS
           if (abs(float(got[m]) - exp[m]) > TOL if m in FLOAT_METRICS else int(got[m]) != exp[m])]
    _check(res, f"C1v all metrics ({window}) {wallet}", not bad and len(rows) <= 1,
           "" if not bad else {m: (got[m], exp[m]) for m in bad})

    t = time.perf_counter()
    nb = queries.normalize(run_query("neighbours", p))
    timings["neighbours"] = time.perf_counter() - t
    js = [r["jaccard"] for r in nb]
    ordered = all(a >= b for a, b in zip(js, js[1:])) and len(nb) <= sim["k"]
    first_ok = abs((js[0] if js else 0.0) - exp["max_jaccard"]) <= TOL
    mean_ok = abs(sum(js) / sim["k"] - exp["topk_jaccard"]) <= TOL
    _check(res, f"C1 ordered, first = max, padded mean = top-k ({window}) {wallet}", ordered and first_ok and mean_ok,
           "" if ordered and first_ok and mean_ok else {"jaccards": js, "expected": exp})

    if nb:
        other = nb[0]["neighbour"]
        p2 = queries.parameters(window, wallet, scope, sim, other=other)
        if "pair_summary" in getattr(run_query, "supports", ("pair_summary",)):
            ps = queries.normalize(run_query("pair_summary", p2))
            ok = len(ps) == 1 and ps[0]["shared"] == nb[0]["shared"] and abs(ps[0]["jaccard"] - nb[0]["jaccard"]) <= TOL \
                and ps[0]["d_a"] == exp["degree"] and ps[0]["d_b"] == nb[0]["d_o"]
            _check(res, f"C2s pair summary agrees with C1 ({window}) {wallet}", ok, "" if ok else {"c2s": ps, "c1": nb[0]})
        t = time.perf_counter()
        detail = run_query("pair_detail", p2)
        timings["pair_detail"] = time.perf_counter() - t
        _check(res, f"C2 one row per shared market ({window}) {wallet}", len(detail) == nb[0]["shared"],
               f"{len(detail)} rows vs {nb[0]['shared']} shared")

    t = time.perf_counter()
    mk = queries.normalize(run_query("neighbour_markets", p))
    timings["neighbour_markets"] = time.perf_counter() - t
    total = sum(r["neighbours"] for r in mk)
    flagged = sum(int(r["wallet_traded"]) for r in mk)
    ok = total == sum(r["d_o"] for r in nb) and flagged <= exp["degree"]
    _check(res, f"C3 neighbour counts = neighbours' degrees ({window}) {wallet}", ok,
           "" if ok else {"sum_neighbours": total, "sum_d_o": sum(r["d_o"] for r in nb), "flagged": flagged})
    return res, timings


def run_crosscheck(run_query, ds_df, manifest, summary, scope, sim, per_band=6, seed=params.NULLS["seed"]):
    checks, timings, sampled = [], [], {}
    if "traded_counts" in getattr(run_query, "supports", ("traded_counts",)):
        tc = run_query("traded_counts", {})[0]
        inc_rows = summary["incidence"]["incidence_rows"]
        _check(checks, "scope: TRADED rows = similarity incidence (all)", int(tc["traded"]) == inc_rows["all"],
               f"{tc['traded']} vs {inc_rows['all']}")
        _check(checks, "scope: TRADED rows with pregame trades = incidence (pre)",
               int(tc["traded_pre"]) == inc_rows["pre"], f"{tc['traded_pre']} vs {inc_rows['pre']}")
    for window in params.WINDOWS:
        sampled[window] = sample_wallets(ds_df, window, per_band, seed)
        for wallet in sampled[window]:
            res, tm = check_wallet(run_query, ds_df, window, wallet, scope, sim)
            checks += res
            timings.append({"window": window, "wallet": wallet, **tm})
    return checks, timings, sampled


class Neo4jRunner:
    """run_query(name, params) against Neo4j in READ transactions."""

    supports = ("traded_counts", "pair_summary")

    def __init__(self, driver, database):
        self.driver, self.database = driver, database

    def _text(self, name):
        if name == "traded_counts":
            return TRADED_COUNTS
        if name == "pair_summary":
            return queries.cypher("c2s_pair_summary")
        return queries.cypher(name)

    def __call__(self, name, p):
        text = self._text(name)

        def work(tx):
            return [r.data() for r in tx.run(text, p)]

        with self.driver.session(database=self.database) as s:
            return s.execute_read(work)

    def server_info(self):
        with self.driver.session(database=self.database) as s:
            return s.execute_read(lambda tx: [r.data() for r in tx.run(
                "CALL dbms.components() YIELD name, versions, edition RETURN name, versions, edition")])


def main(argv=None):
    from neo4j import GraphDatabase

    from pipeline.common.run_context import get_logger, new_run_id, utc_now_iso
    from pipeline.graph.load_neo4j import neo4j_config
    from pipeline.similarity import dataset

    parser = argparse.ArgumentParser(description="C4: Python vs Cypher similarity cross-check")
    parser.add_argument("--run", help="similarity run_id (default: newest gold run, validated or provisional)")
    parser.add_argument("--per-band", type=int, default=6)
    args = parser.parse_args(argv)
    run_id = new_run_id("similarity_crosscheck")
    log = get_logger(run_id, REPO / "data" / "local" / "logs")
    ds = dataset.load_similarity(args.run, source=None if args.run else "gold", allow_provisional=True)
    scope = ds.manifest["parameters"]["scope"]
    sim = ds.manifest["parameters"]["similarity"]
    uri, user, password, database = neo4j_config()
    started = utc_now_iso()
    with GraphDatabase.driver(uri, auth=(user, password)) as driver:
        driver.verify_connectivity()
        runner = Neo4jRunner(driver, database)
        info = runner.server_info()
        checks, timings, sampled = run_crosscheck(runner, ds.df, ds.manifest, ds.summary, scope, sim, args.per_band)
    failed = [c for c in checks if not c["passed"]]
    for c in failed:
        log.error(f"FAIL {c['check']}: {c['detail']}")
    status = "validated" if not failed else "failed"
    report = {"run_id": run_id, "status": status, "similarity_run": ds.run_id,
              "similarity_run_status": ds.manifest["status"], "neo4j": info, "started_utc": started,
              "finished_utc": utc_now_iso(), "parameters": {"scope": scope, "similarity": sim, "per_band": args.per_band},
              "sampled_wallets": sampled, "checks": checks, "failed_checks": len(failed), "timings_seconds": timings}
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    path = OUT_ROOT / f"crosscheck_{run_id.removeprefix('similarity_crosscheck_')}.json"
    path.write_text(json.dumps(report, indent=2, default=str))
    log.info(f"{len(checks) - len(failed)}/{len(checks)} checks passed; status={status}; report {path}")
    return 0 if status == "validated" else 1


if __name__ == "__main__":
    raise SystemExit(main())
