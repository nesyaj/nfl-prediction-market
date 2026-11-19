"""C4 and C5 offline tests: SQL query semantics, cross-check and benchmark logic, read-only query files.

The SQL equivalents run in DuckDB on a synthetic gold fixture and must reproduce the Python metrics.
The Cypher files cannot run here (no Neo4j); they are checked statically (parameters, read-only) and
validated live by `python -m pipeline.similarity.crosscheck` (pending, see docs/analytics/similarity.md).
"""

import random
import re
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("duckdb")
pytest.importorskip("sqlglot")
pytest.importorskip("scipy")

from pipeline.features import sources as feature_sources  # noqa: E402
from pipeline.similarity import benchmark, crosscheck, extract, incidence, metrics, params, queries  # noqa: E402
from pipeline.similarity import sources as sim_sources  # noqa: E402

SCOPE = dict(params.SCOPE)
SIM = dict(params.SIM)


def synthetic_gold(seed=3, n_wallets=90, weeks=3, games_per_week=5):
    rng = random.Random(seed)
    n_games = weeks * games_per_week
    teams = pd.DataFrame({"team_key": range(1, 2 * n_games + 1), "team_code": [f"T{i:02d}" for i in range(1, 2 * n_games + 1)]})
    kick = {g: datetime(2026, 9, 10) + timedelta(days=7 * (g // games_per_week), hours=g % games_per_week)
            for g in range(n_games)}
    games = pd.DataFrame({"game_key": [g + 1 for g in range(n_games)], "game_id": [f"G{g:02d}" for g in range(n_games)],
                          "season": 2026, "game_type": "REG", "week": [g // games_per_week + 1 for g in range(n_games)],
                          "kickoff_utc": [kick[g] for g in range(n_games)],
                          "home_team_key": [2 * g + 1 for g in range(n_games)],
                          "away_team_key": [2 * g + 2 for g in range(n_games)]})
    outcomes = pd.DataFrame({"outcome_key": range(1, 2 * n_games + 1), "token_id": [f"t{i}" for i in range(2 * n_games)],
                             "game_key": [g // 2 + 1 for g in range(2 * n_games)], "team_key": range(1, 2 * n_games + 1),
                             "opponent_team_key": [i + 2 if i % 2 == 0 else i for i in range(2 * n_games)],
                             "is_home_team": [1, 0] * n_games, "is_winner": [1, 0] * n_games,
                             "settlement_price": ["1", "0"] * n_games})
    wallets = pd.DataFrame({"wallet_key": range(1, n_wallets + 1), "proxy_wallet": [f"0x{w:040x}" for w in range(n_wallets)],
                            "first_seen_utc": datetime(2026, 9, 1)})
    rows, tk = [], 1
    for w in range(n_wallets):
        d = min(n_games, max(1, int(rng.paretovariate(1.1)) + 1))
        for g in rng.sample(range(n_games), d):
            for _ in range(rng.randint(1, 3)):
                m = rng.choice([-30, -5, 10, 90, 600])
                side = rng.choice(["BUY", "BUY", "SELL"])
                ok = 2 * g + rng.randint(1, 2)
                size = round(rng.uniform(1, 50), 6)
                rows.append({"trade_key": tk, "outcome_key": ok, "game_key": g + 1, "wallet_key": w + 1, "side": side,
                             "size_shares": f"{size:.6f}", "price": "0.500000", "notional_usd": f"{size / 2:.6f}",
                             "traded_at_utc": kick[g] - timedelta(minutes=m), "minutes_before_kickoff": m,
                             "is_pregame": int(m > 0), "offset_key": (m // 60) if m > 0 else None})
                tk += 1
    fact = pd.DataFrame(rows)
    fact["offset_key"] = fact["offset_key"].astype("Int64")
    agg = fact.groupby(["wallet_key", "game_key"]).size().rename("trades").reset_index()
    return {"dim_team": teams, "dim_game": games, "dim_outcome": outcomes, "dim_wallet": wallets,
            "fact_trade": fact, "agg_wallet_game": agg}


@pytest.fixture(scope="module")
def env():
    tables = synthetic_gold()
    con = feature_sources.load_duckdb(tables)
    wm, ref = sim_sources.run_duckdb(con, SCOPE)
    incs = {w: incidence.build_incidence(wm, w, SIM["min_degree"]) for w in params.WINDOWS}
    summ = {w: metrics.wallet_summaries(incs[w], SIM["k"], SIM["tau"], SIM["min_shared"]) for w in params.WINDOWS}

    def run_query(name, p):
        return con.execute(queries.sql_duckdb(name, p["window"], p)).df().to_dict("records")

    run_query.supports = ()
    yield {"tables": tables, "con": con, "wm": wm, "ref": ref, "incs": incs, "summ": summ, "run": run_query}
    con.close()


def test_sql_wallet_summary_equals_python_for_every_cohort_wallet(env):
    for w in params.WINDOWS:
        assert env["incs"][w].n > SIM["k"]
        for wallet, py in env["summ"][w].iterrows():
            rows = queries.normalize(env["run"]("wallet_summary", queries.parameters(w, wallet, SCOPE, SIM)))
            got = rows[0] if rows else {c: 0 for c in metrics.SUMMARY_COLUMNS} | {"degree": int(py.degree)}
            for c in metrics.SUMMARY_COLUMNS:
                assert abs(float(got[c]) - float(py[c])) <= 1e-12, (w, wallet, c, got[c], py[c])


def python_neighbours(inc, wallet, k):
    i = list(inc.wallets).index(wallet)
    S = (inc.X @ inc.X[i].T).toarray().ravel()
    rows = []
    for j, s in enumerate(S):
        if j != i and s > 0:
            rows.append((-(s / (inc.degree[i] + inc.degree[j] - s)), -int(s), inc.wallets[j], int(inc.degree[j])))
    rows.sort()
    return [{"neighbour": r[2], "shared": -r[1], "d_o": r[3], "jaccard": -r[0]} for r in rows[:k]]


def test_sql_neighbours_and_markets_match_python(env):
    for w in params.WINDOWS:
        inc = env["incs"][w]
        for wallet in inc.wallets[:25]:
            p = queries.parameters(w, wallet, SCOPE, SIM)
            got = queries.normalize(env["run"]("neighbours", p))
            ok, detail = queries.compare("neighbours", got, python_neighbours(inc, wallet, SIM["k"]))
            assert ok, (w, wallet, detail)
            mk = queries.normalize(env["run"]("neighbour_markets", p))
            nb = {r["neighbour"] for r in got}
            pos = {x: i for i, x in enumerate(inc.wallets)}
            expected = {}
            for o in nb:
                for m in inc.X[pos[o]].indices:
                    expected[inc.markets[m]] = expected.get(inc.markets[m], 0) + 1
            assert {r["game_id"]: r["neighbours"] for r in mk} == expected
            mine = set(inc.markets[inc.X[pos[wallet]].indices])
            assert all(r["wallet_traded"] == int(r["game_id"] in mine) for r in mk)


def test_sql_pair_detail_matches_trade_rows(env):
    t = env["tables"]
    fact = t["fact_trade"].merge(t["dim_outcome"][["outcome_key", "is_home_team"]], on="outcome_key")
    fact = fact.merge(t["dim_wallet"], on="wallet_key").merge(t["dim_game"][["game_key", "game_id"]], on="game_key")
    fact["size"] = fact.size_shares.astype(float)
    for w in params.WINDOWS:
        inc = env["incs"][w]
        wallet = inc.wallets[int(np.argmax(inc.degree))]
        other = python_neighbours(inc, wallet, 1)[0]["neighbour"]
        rows = queries.normalize(env["run"]("pair_detail", queries.parameters(w, wallet, SCOPE, SIM, other=other)))
        shared = set(inc.markets[inc.X[list(inc.wallets).index(wallet)].indices]) & \
            set(inc.markets[inc.X[list(inc.wallets).index(other)].indices])
        assert {r["game_id"] for r in rows} == shared
        for r in rows:
            for who, wal in (("a", wallet), ("b", other)):
                f = fact[(fact.proxy_wallet == wal) & (fact.game_id == r["game_id"])]
                assert r[f"{who}_trades"] == len(f) and r[f"{who}_pre_trades"] == f.is_pregame.sum()
                fw = f if w == "all" else f[f.is_pregame == 1]
                exp = fw[(fw.is_home_team == 1) & (fw.side == "BUY")]["size"].sum()
                assert r[f"{who}_home_buy_shares"] == pytest.approx(exp, abs=1e-6)
                exp = fw[(fw.is_home_team == 0) & (fw.side == "SELL")]["size"].sum()
                assert r[f"{who}_away_sell_shares"] == pytest.approx(exp, abs=1e-6)


def test_wallet_outside_cohort_returns_no_rows(env):
    deg = incidence.degrees(env["wm"], "pre")
    low = deg[deg < SIM["min_degree"]].index[0]
    assert env["run"]("wallet_summary", queries.parameters("pre", low, SCOPE, SIM)) == []
    assert env["run"]("neighbours", queries.parameters("pre", low, SCOPE, SIM)) == []


@pytest.fixture(scope="module")
def dataset_df(env):
    cfg = {**params.NULLS, "draws": 10, "pilot_draws": 2}
    df, summary, checks, _, _ = extract.build(env["wm"], env["ref"], SCOPE, SIM, cfg, 64, 1, None, None,
                                              (None, None, None, None), pilot=False)
    return df, summary


def test_crosscheck_logic_passes_on_an_equivalent_engine(env, dataset_df):
    df, summary = dataset_df
    checks, timings, sampled = crosscheck.run_crosscheck(env["run"], df, {}, summary, SCOPE, SIM, per_band=3)
    assert checks and all(c["passed"] for c in checks), [c for c in checks if not c["passed"]][:3]
    assert set(sampled) == {"pre", "all"} and all(sampled.values())


def test_crosscheck_detects_a_wrong_engine(env, dataset_df):
    df, summary = dataset_df

    def wrong(name, p):
        rows = env["run"](name, p)
        if name == "wallet_summary" and rows:
            rows[0]["n_identical"] = int(rows[0]["n_identical"]) + 1
        return rows

    wrong.supports = ()
    checks, _, _ = crosscheck.run_crosscheck(wrong, df, {}, summary, SCOPE, SIM, per_band=2)
    assert any(not c["passed"] and c["check"].startswith("C1v") for c in checks)


def test_crosscheck_sample_is_degree_stratified_and_deterministic(dataset_df):
    df, _ = dataset_df
    a = crosscheck.sample_wallets(df, "all", 2)
    assert a == crosscheck.sample_wallets(df, "all", 2) and len(a) == len(set(a))


def test_benchmark_logic_records_equivalence_and_timings(env, dataset_df):
    df, _ = dataset_df
    results, overall, mismatches = benchmark.run_benchmark(env["run"], env["run"], df, SCOPE, SIM,
                                                           list(queries.QUERIES), 1, 1, 2)
    assert not mismatches and results and all(r["equivalent"] for r in results)
    assert {o["engine"] for o in overall} == {"sql", "cypher"} and all(o["n"] >= 2 for o in overall)

    def off(name, p):
        rows = env["run"](name, p)
        return rows[1:] if name == "neighbours" else rows

    _, _, mismatches = benchmark.run_benchmark(env["run"], off, df, SCOPE, SIM, ["neighbours"], 1, 0, 1)
    assert mismatches


def test_benchmark_wallet_strata():
    df = pd.DataFrame({"proxy_wallet": [f"w{i}" for i in range(10)], "in_sim_cohort_all": 1,
                       "sim_degree_all": [3, 3, 4, 5, 6, 7, 8, 9, 20, 40]})
    s = benchmark.choose_wallets(df, "all", 2)
    assert set(s) == {"min", "median", "p90", "max"} and s["max"] == ["w9"] and set(s["min"]) == {"w0", "w1"}


# ------------------------------------------------------------------ static checks of the query files

WRITE_CYPHER = re.compile(r"\b(CREATE|MERGE|SET|DELETE|REMOVE|DETACH|DROP|LOAD\s+CSV)\b", re.I)
WRITE_SQL = re.compile(r"\b(INSERT|UPDATE|DELETE|CREATE|DROP|ALTER|TRUNCATE|REPLACE|GRANT)\b", re.I)
ALLOWED = {"wallet", "other", "window", "min_degree", "min_shared", "tau", "k"}


def _code(text):
    return "\n".join(line.split("//")[0] for line in text.splitlines())


@pytest.mark.parametrize("name", list(queries.QUERIES) + list(queries.EXTRA_CYPHER))
def test_cypher_files_are_read_only_and_parameterized(name):
    text = _code(queries.cypher(name))
    assert not WRITE_CYPHER.search(text), name
    used = set(re.findall(r"\$(\w+)", text))
    assert used and used <= ALLOWED, used - ALLOWED
    assert text.count("(") == text.count(")") and text.count("{") == text.count("}") and text.count("[") == text.count("]")


@pytest.mark.parametrize("name", list(queries.QUERIES))
@pytest.mark.parametrize("window", ["pre", "all"])
def test_sql_files_are_read_only(name, window):
    text = "\n".join(line.split("--")[0] for line in queries.sql(name, window).splitlines())
    assert not WRITE_SQL.search(text)
    assert text.lstrip().startswith("WITH wm AS")


def test_compare_and_normalize():
    from decimal import Decimal

    a = queries.normalize([{"x": Decimal("1.5"), "flag": True, "t_utc": "2026"}])
    assert a == [{"x": 1.5, "flag": 1}]
    assert queries.compare("pair_detail", a, [{"x": 1.5000001, "flag": 1}])[0]
    assert not queries.compare("neighbours", [{"x": 1.0}], [{"x": 1.1}])[0]
    assert not queries.compare("neighbours", [{"x": 1}], [])[0]


def test_string_sort_keys_are_byte_ordered_like_neo4j():
    """Regression for the benchmark mismatches of 2026-11-19: MySQL's default collation sorts '_' before
    letters, Neo4j and Python sort by code point. Every string ORDER BY key must be CAST(... AS BINARY)."""
    for name in queries.QUERIES:
        for window in ("pre", "all"):
            text = "\n".join(line.split("--")[0] for line in queries.sql(name, window).splitlines())
            for clause in re.findall(r"ORDER BY ([^\n]+)", text):
                for key in ("game_id", "proxy_wallet"):
                    if key in clause:
                        assert f"CAST(g.{key} AS BINARY)" in clause or f"CAST(w.{key} AS BINARY)" in clause, clause


def test_game_ids_with_underscore_vs_letter_sort_by_code_point():
    """Game ids like 2026_03_LA_DEN and 2026_03_LAC_BUF in the same week must come back in code-point order
    (LAC before LA_), the order Neo4j uses."""
    tables = synthetic_gold(seed=5, n_wallets=40, weeks=1, games_per_week=4)
    ids = {"G00": "2026_01_LA_DEN", "G01": "2026_01_LAC_BUF", "G02": "2026_01_ATL_NO", "G03": "2026_01_LV_KC"}
    tables["dim_game"]["game_id"] = tables["dim_game"]["game_id"].map(ids)
    # two wallets that trade every game, so both detail and neighbour queries return all four markets
    extra = []
    tk = int(tables["fact_trade"].trade_key.max()) + 1
    for w in (1, 2):
        for g in range(4):
            row = tables["fact_trade"].iloc[0].to_dict()
            row.update(trade_key=tk, wallet_key=w, game_key=g + 1, outcome_key=2 * g + 1)
            extra.append(row)
            tk += 1
    extra = pd.DataFrame(extra).astype(tables["fact_trade"].dtypes.to_dict())
    tables["fact_trade"] = pd.concat([tables["fact_trade"], extra], ignore_index=True)
    tables["agg_wallet_game"] = tables["fact_trade"].groupby(["wallet_key", "game_key"]).size().rename("trades").reset_index()
    con = feature_sources.load_duckdb(tables)
    try:
        w1, w2 = tables["dim_wallet"].proxy_wallet.iloc[0], tables["dim_wallet"].proxy_wallet.iloc[1]
        p = queries.parameters("all", w1, SCOPE, SIM, other=w2)
        detail = [r["game_id"] for r in con.execute(queries.sql_duckdb("pair_detail", "all", p)).df().to_dict("records")]
        assert detail == sorted(ids.values()) and detail.index("2026_01_LAC_BUF") < detail.index("2026_01_LA_DEN")
        mk = con.execute(queries.sql_duckdb("neighbour_markets", "all", p)).df()
        for _, grp in mk.groupby("neighbours", sort=False):
            assert list(grp.game_id) == sorted(grp.game_id)
    finally:
        con.close()
