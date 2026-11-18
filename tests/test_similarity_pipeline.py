"""Phase C C1 pipeline: Q10 SQL on a hand-built gold fixture, the VC3 reconciliation logic, and a
regression run on the full local data (skips without local bronze and a validated graph extract).
"""

from datetime import datetime, timedelta

import pandas as pd
import pytest

pytest.importorskip("duckdb")
pytest.importorskip("sqlglot")
pytest.importorskip("scipy")

from pipeline.features import sources as feature_sources  # noqa: E402
from pipeline.similarity import params, reconcile, sources  # noqa: E402

SCOPE = {"season": 2026, "game_type": "REG", "week_min": 1, "week_max": 2}
SIM = dict(params.SIM, min_degree=2, min_shared=1, k=1)
K = {1: datetime(2026, 9, 13, 17, 0), 2: datetime(2026, 9, 14, 0, 20),
     3: datetime(2026, 9, 20, 17, 0), 4: datetime(2026, 9, 27, 17, 0)}


def fixture_tables():
    """Games G1, G2 (week 1), G3 (week 2) in scope; G4 (week 3) out of scope."""
    teams = pd.DataFrame({"team_key": range(1, 9), "team_code": [f"T{i}" for i in range(1, 9)]})
    games = pd.DataFrame({"game_key": [1, 2, 3, 4], "game_id": ["G1", "G2", "G3", "G4"],
                          "season": [2026] * 4, "game_type": ["REG"] * 4, "week": [1, 1, 2, 3],
                          "kickoff_utc": [K[1], K[2], K[3], K[4]],
                          "home_team_key": [1, 3, 5, 7], "away_team_key": [2, 4, 6, 8]})
    outcomes = pd.DataFrame({"outcome_key": range(1, 9), "token_id": [f"t{i}" for i in range(1, 9)],
                             "game_key": [1, 1, 2, 2, 3, 3, 4, 4], "team_key": range(1, 9),
                             "opponent_team_key": [2, 1, 4, 3, 6, 5, 8, 7], "is_home_team": [1, 0] * 4,
                             "is_winner": [1, 0] * 4, "settlement_price": ["1", "0"] * 4})
    wallets = pd.DataFrame({"wallet_key": [1, 2, 3, 4], "proxy_wallet": ["w1", "w2", "w3", "w4"],
                            "first_seen_utc": [datetime(2026, 9, 1)] * 4})
    # (wallet, outcome, game, minutes before kickoff): negative = after kickoff
    raw = [(1, 1, 1, 30), (1, 2, 1, -10),          # w1 G1: 2 trades, 1 pregame
           (1, 3, 2, -5),                          # w1 G2: post only
           (1, 5, 3, 90), (1, 5, 3, 80),           # w1 G3: 2 pregame
           (2, 1, 1, -1),                          # w2 G1: post only
           (3, 4, 2, 15), (3, 6, 3, 0),            # w3 G2 pregame; G3 exactly at kickoff = post
           (4, 7, 4, 60)]                          # w4 G4: out of scope
    rows = []
    for i, (wk, ok, gk, m) in enumerate(raw, start=1):
        kick = K[gk]
        rows.append({"trade_key": i, "outcome_key": ok, "game_key": gk, "wallet_key": wk, "side": "BUY",
                     "size_shares": "10", "price": "0.500000", "notional_usd": "5.000000",
                     "traded_at_utc": kick - timedelta(minutes=m), "minutes_before_kickoff": m,
                     "is_pregame": int(m > 0), "offset_key": (m // 60) if m > 0 else None})
    fact = pd.DataFrame(rows)
    fact["offset_key"] = fact["offset_key"].astype("Int64")
    return {"dim_team": teams, "dim_game": games, "dim_outcome": outcomes, "dim_wallet": wallets,
            "fact_trade": fact}


EXPECTED_WM = [("w1", "G1", 1, 2, 1), ("w1", "G2", 1, 1, 0), ("w1", "G3", 2, 2, 2),
               ("w2", "G1", 1, 1, 0), ("w3", "G2", 1, 1, 1), ("w3", "G3", 2, 1, 0)]


@pytest.fixture(scope="module")
def fixture_run():
    con = feature_sources.load_duckdb(fixture_tables())
    try:
        return sources.run_duckdb(con, SCOPE)
    finally:
        con.close()


def test_q10_wallet_market_on_fixture(fixture_run):
    wm, ref = fixture_run
    assert list(wm.columns) == sources.WALLET_MARKET_COLUMNS
    assert [tuple(r) for r in wm.itertuples(index=False)] == EXPECTED_WM
    assert all(str(t) == "int64" for t in wm.dtypes[["week", "trades", "pre_trades"]])
    assert ref["wallet_games"] == 6 and ref["wallets"] == 3 and ref["games"] == 3
    assert ref["trades"] == 8 and ref["pregame_trades"] == 4


def test_q10_is_appended_to_the_phase_b_scope_cte():
    sql = sources.compose_wallet_market()
    assert sql.count("WITH scope_trades AS") == 1 and "GROUP BY st.proxy_wallet, st.game_id" in sql


def references(wm):
    """Consistent references for the fixture: graph TRADED rows, Phase B degrees, profile pair counts."""
    traded = wm[["proxy_wallet", "game_id", "trades", "pre_trades"]].copy()
    features = pd.DataFrame({"proxy_wallet": ["w1", "w2", "w3"], "n_games": [3, 1, 2], "n_games_pre": [2, 0, 1]})
    # all cohort (2+ markets): w1 {G1,G2,G3}, w3 {G2,G3} -> 1 pair sharing 2; pre cohort: w1 only -> 0 pairs
    profile = {"all_games>=3": {"pairs_sharing>=1": 1, "pairs_sharing>=2": 1, "pairs_sharing>=3": 0},
               "pregame_games>=3": {"pairs_sharing>=1": 0, "pairs_sharing>=2": 0, "pairs_sharing>=3": 0}}
    return traded, int((wm.pre_trades > 0).sum()), features, profile


def run(wm, ref, traded, pre_rows, features, profile, sim=SIM):
    # the profile check applies only at the default scope and min_degree 3, so pretend this scope is the
    # default and patch min_degree back to 3 for the profile rule while the cohort uses 2
    checks, stats = reconcile.run_checks(wm, ref, params.SCOPE, sim, 2, traded, pre_rows, features, None)
    if profile is not None:
        pairs = {w: {int(t): c for t, c in v.items()} for w, v in stats["pair_counts"].items()}
        reconcile.profile_checks(pairs, profile, checks)
    return checks, stats


def test_reconciliation_passes_on_consistent_references(fixture_run):
    wm, ref = fixture_run
    checks, stats = run(wm, ref, *references(wm))
    skipped = [c["check"] for c in checks if c["passed"] is None]
    assert skipped == ["VC3 Phase A profile pair counts"]          # replaced by the explicit call above
    assert all(c["passed"] for c in checks if c["passed"] is not None), [c for c in checks if c["passed"] is False]
    assert stats["incidence_rows"] == {"all": 6, "pre": 3}
    assert stats["cohorts"]["all"]["wallets"] == 2 and stats["cohorts"]["pre"]["wallets"] == 1


def failed(checks):
    return [c["check"] for c in checks if c["passed"] is False]


def test_reconciliation_detects_graph_differences(fixture_run):
    wm, ref = fixture_run
    traded, pre_rows, features, profile = references(wm)
    tampered = traded.copy()
    tampered.loc[0, "pre_trades"] = 2
    assert failed(run(wm, ref, tampered, pre_rows, features, profile)[0]) == [
        "VC3 wallet x market trades / pre_trades differences (vs graph TRADED)"]
    assert "VC3 wallet x market rows missing on one side (vs graph TRADED)" in failed(
        run(wm, ref, traded.iloc[1:], pre_rows, features, profile)[0])


def test_reconciliation_detects_phase_b_and_gold_differences(fixture_run):
    wm, ref = fixture_run
    traded, pre_rows, features, profile = references(wm)
    bad = features.copy()
    bad.loc[2, "n_games_pre"] = 0                                    # w3 has 1 pregame market, not 0
    assert failed(run(wm, ref, traded, pre_rows, bad, profile)[0]) == [
        "VC3 per-wallet degree differences (pre vs Phase B n_games_pre)"]
    assert failed(run(wm, dict(ref, pregame_trades=5), traded, pre_rows, features, profile)[0]) == [
        "VC3 pregame trades = gold pregame trades"]
    wrong = {**profile, "all_games>=3": {**profile["all_games>=3"], "pairs_sharing>=2": 0}}
    assert failed(run(wm, ref, traded, pre_rows, features, wrong)[0]) == [
        "VC3 pairs sharing 2+ markets (all) = Phase A gold profile"]


def test_missing_references_make_the_run_incomplete(fixture_run):
    wm, ref = fixture_run
    checks, _ = reconcile.run_checks(wm, ref, params.SCOPE, SIM, 2)
    assert reconcile.status_of(checks) == "incomplete"
    assert reconcile.status_of([{"passed": True}, {"passed": False}, {"passed": None}]) == "failed"
    assert reconcile.status_of([{"passed": True}]) == "validated"


def test_non_default_scope_skips_scope_bound_references(fixture_run):
    wm, ref = fixture_run
    traded, pre_rows, features, profile = references(wm)
    checks, _ = reconcile.run_checks(wm, ref, SCOPE, params.SIM, 2, traded, pre_rows, features, profile)
    skipped = {c["check"] for c in checks if c["passed"] is None}
    assert skipped == {"VC3 graph extract TRADED comparison", "VC3 Phase A profile pair counts"}


# ------------------------------------------------------------------ full local data (regression)

def _have_local_data():
    from pipeline.features import local_source as ls

    try:
        ls.latest_validated_extract()
    except RuntimeError:
        return False
    return any(ls.REPO.glob("data/bronze/Bronze/polymarket_data/trades/season=2026/*"))


@pytest.mark.skipif(not _have_local_data(), reason="needs local bronze and a validated graph extract")
def test_full_local_reconciliation_and_repeatability():
    wm, ref, _ = sources.run_local(params.SCOPE)
    extract_id, traded, pre_rows = reconcile.load_graph_extract()
    _, features = reconcile.find_features_run("local", params.SCOPE)
    if features is None:
        pytest.skip("no validated local Phase B run")
    profile = reconcile.json.loads(reconcile.PROFILE_FILE.read_text())["similarity_feasibility"]
    checks, stats = reconcile.run_checks(wm, ref, params.SCOPE, params.SIM, params.BLOCK_ROWS,
                                         traded, pre_rows, features, profile)
    assert reconcile.status_of(checks) == "validated", failed(checks)
    assert stats["cohorts"]["all"]["wallets"] == 7367 and stats["cohorts"]["pre"]["wallets"] == 3869
    assert stats["incidence_rows"] == {"all": 100442, "pre": 47627}
    # VC8 for the incidence: a second extraction gives the same content hash
    wm2, _, _ = sources.run_local(params.SCOPE)
    from pipeline.similarity import incidence

    assert incidence.content_sha256(wm) == incidence.content_sha256(wm2)
