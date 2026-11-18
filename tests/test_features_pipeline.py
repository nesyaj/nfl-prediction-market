"""End-to-end test of the feature SQL + derivation on a hand-built gold fixture (V3 hand trace).

Runs the real SQL files (rendered for DuckDB) on 7 trades whose features were computed by hand.
Skips if duckdb or sqlglot is not installed (requirements-analysis.txt).
"""

import math
from datetime import datetime, timedelta

import pandas as pd
import pytest

pytest.importorskip("duckdb")
pytest.importorskip("sqlglot")

from pipeline.features import derive, params, sources, validate  # noqa: E402
from pipeline.features.local_source import close_checkpoint  # noqa: E402

SCOPE = {"season": 2026, "game_type": "REG", "week_min": 1, "week_max": 2}
K1 = datetime(2026, 9, 13, 17, 0)        # Sunday 13:00 ET -> SUN_EARLY
K2 = datetime(2026, 9, 22, 0, 15)        # Sunday 20:15 ET -> SNF


def fixture_tables():
    teams = pd.DataFrame({"team_key": [1, 2, 3, 4], "team_code": ["AAA", "BBB", "CCC", "DDD"]})
    games = pd.DataFrame({"game_key": [1, 2], "game_id": ["G1", "G2"], "season": [2026, 2026],
                          "game_type": ["REG", "REG"], "week": [1, 2], "kickoff_utc": [K1, K2],
                          "home_team_key": [1, 3], "away_team_key": [2, 4]})
    outcomes = pd.DataFrame({"outcome_key": [1, 2, 3, 4], "token_id": ["t1", "t2", "t3", "t4"],
                             "game_key": [1, 1, 2, 2], "team_key": [1, 2, 3, 4], "opponent_team_key": [2, 1, 4, 3],
                             "is_home_team": [1, 0, 1, 0], "is_winner": [1, 0, 0, 1],
                             "settlement_price": ["1", "0", "0", "1"]})
    wallets = pd.DataFrame({"wallet_key": [1, 2, 3], "proxy_wallet": ["w1", "w2", "w3"],
                            "first_seen_utc": [datetime(2025, 1, 1), K1 - timedelta(minutes=30), K2 + timedelta(minutes=100)]})
    # (wallet_key, outcome_key, game_key, side, size, price, kickoff, minutes before kickoff)
    raw = [
        (1, 1, 1, "BUY", "10", "0.600000", K1, 120),
        (1, 1, 1, "BUY", "10", "0.700000", K1, 115),
        (1, 1, 1, "SELL", "5", "0.960000", K1, -60),
        (1, 4, 2, "BUY", "20", "0.300000", K2, 2000),
        (2, 2, 1, "BUY", "100", "0.400000", K1, 30),
        (2, 2, 1, "BUY", "50", "0.400000", K1, 30),
        (3, 3, 2, "BUY", "10", "0.980000", K2, -100),
    ]
    rows = []
    for i, (wk, ok, gk, side, size, price, kick, m) in enumerate(raw, start=1):
        pre = m > 0
        rows.append({"trade_key": i, "outcome_key": ok, "game_key": gk, "wallet_key": wk, "side": side,
                     "size_shares": size, "price": price, "notional_usd": str(float(size) * float(price)),
                     "traded_at_utc": kick - timedelta(minutes=m), "minutes_before_kickoff": m,
                     "is_pregame": int(pre), "offset_key": (m // 60) if pre else None})
    fact = pd.DataFrame(rows)
    fact["offset_key"] = fact["offset_key"].astype("Int64")
    return {"dim_team": teams, "dim_game": games, "dim_outcome": outcomes, "dim_wallet": wallets,
            "fact_trade": fact, "fact_checkpoint_price": close_checkpoint(fact, outcomes)}


@pytest.fixture(scope="module")
def result():
    con = sources.load_duckdb(fixture_tables())
    try:
        frames = sources.run_duckdb(con, params.sql_params(SCOPE))
    finally:
        con.close()
    df = derive.derive_features(frames, SCOPE).set_index("proxy_wallet")
    return frames, df


def approx(x):
    return pytest.approx(x, rel=1e-12, abs=1e-12)


def test_close_checkpoint_uses_last_pregame_trade_and_complement():
    cp = fixture_tables()["fact_checkpoint_price"].set_index("outcome_key").implied_prob.map(float)
    # G1: last pregame trades are w2's two fills at the same second on t2 at 0.40
    assert cp[2] == approx(0.40) and cp[1] == approx(0.60)
    # G2: last pregame trade is w1's t4 BUY at 0.30
    assert cp[4] == approx(0.30) and cp[3] == approx(0.70)


def test_reference_totals(result):
    ref = result[0]["reference_totals"].iloc[0]
    assert ref.trades == 7 and ref.wallets == 3 and ref.games == 2 and ref.wallet_games == 4
    assert ref.pregame_trades == 5 and ref.sell_trades == 1
    assert ref.notional_usd == "93.600000"     # 6 + 7 + 4.8 + 6 + 40 + 20 + 9.8


def test_w1_activity_and_style(result):
    w = result[1].loc["w1"]
    assert (w.n_trades, w.n_games, w.n_pre, w.n_post, w.n_buy, w.n_sell) == (4, 2, 3, 1, 3, 1)
    assert w.buy_notional_usd == approx(19.0) and w.sell_notional_usd == approx(4.8)
    assert w.pregame_trade_share == approx(0.75)
    assert w.pregame_notional_share == approx(19 / 23.8)
    assert w.final_hour_share == approx(0.0)
    assert w.early_share == approx(6 / 19)
    assert w.near_cert_sell_share == approx(1.0) and math.isnan(w.near_cert_buy_share)
    assert w.pre_buy_vwap == approx(19 / 40) and math.isnan(w.pre_sell_vwap)
    assert w.longshot_buy_share == approx(6 / 19) and w.favourite_buy_share == approx(7 / 19)
    assert w.median_trade_notional == approx(6.0)
    assert w.median_mins_before_kickoff == approx(120)
    assert w.trade_size_cv == approx(math.sqrt(0.6075) / 5.95)
    assert w.max_trade_share == approx(7 / 23.8)
    assert w.n_gaps == 2 and w.median_intertrade_secs == approx(5400) and w.burst_share == approx(0.0)
    assert w.two_sided_game_share == approx(0.0) and w.round_trip_game_share == approx(0.5)
    assert w.token_flow_balance == approx(35 / 45)


def test_w1_specialization(result):
    w = result[1].loc["w1"]
    assert w.home_buy_share == approx(13 / 19) and w.home_sell_share == approx(1.0)
    assert w.team_buy_hhi == approx((13 / 19) ** 2 + (6 / 19) ** 2) and w.team_sell_hhi == approx(1.0)
    p = [13 / 19, 6 / 19]
    assert w.n_teams_available == 4
    assert w.team_buy_entropy_norm == approx(-sum(x * math.log(x) for x in p) / math.log(4))
    assert w.top_buy_team_share == approx(13 / 19) and w.top_buy_team_code == "AAA"
    assert w.max_game_share == approx(17.8 / 23.8)
    assert w.slot_entropy_norm == approx(-(0.75 * math.log(0.75) + 0.25 * math.log(0.25)) / math.log(2))
    assert w.primetime_share == approx(0.25)
    assert w.niche_selection_all == approx(1.0)       # both markets have 2 wallets: percent_rank 0
    assert w.niche_selection_pre == approx(0.5)       # G1 most crowded pregame (0), G2 least (1)


def test_w1_retention_and_descriptive(result):
    w = result[1].loc["w1"]
    assert (w.first_week, w.last_week, w.weeks_active, w.eligible_weeks) == (1, 2, 2, 2)
    assert w.active_week_ratio == approx(1.0) and w.return_rate == approx(1.0) and w.mean_gap_weeks == approx(1.0)
    assert w.longest_streak_weeks == 2 and math.isnan(w.activity_trend)   # needs 4 eligible weeks
    assert w.weeks_since_last == 0 and w.is_censored == 1
    assert w.game_coverage_rate == approx(1.0)
    assert w.seen_in_prior_seasons == 1
    assert w.winner_token_buy_share == approx(1.0) and math.isnan(w.winner_token_sell_share)
    assert w.n_close_drift_buys == 3 and w.close_drift_prob == approx(-0.7 / 19)
    assert w.in_cohort == 0


def test_w2_same_second_fills_and_w3_post_only(result):
    df = result[1]
    w2, w3 = df.loc["w2"], df.loc["w3"]
    assert w2.n_gaps == 1 and w2.median_intertrade_secs == approx(0) and w2.burst_share == approx(1.0)
    assert w2.final_hour_share == approx(1.0) and w2.seen_in_prior_seasons == 0
    assert math.isnan(w2.max_game_share) and math.isnan(w2.slot_entropy_norm)   # one game
    assert w3.n_pre == 0 and math.isnan(w3.median_mins_before_kickoff) and math.isnan(w3.niche_selection_pre)
    assert w3.near_cert_buy_share == approx(1.0) and w3.has_pre == 0 and w3.has_gaps == 0
    assert math.isnan(w3.trade_size_cv)                                           # one trade
    assert w3.n_close_drift_buys == 0 and math.isnan(w3.close_drift_prob)


def test_fixture_passes_validation(result):
    frames, df = result
    ref = frames["reference_totals"].iloc[0].to_dict()
    checks = validate.validate(df.reset_index(), ref, SCOPE, params.COHORT, params.COHORT_SENSITIVITY)
    assert [c for c in checks if not c["passed"]] == []
