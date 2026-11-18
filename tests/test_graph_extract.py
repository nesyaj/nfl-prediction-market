"""Offline tests for the Neo4j projection extract (no database)."""

import copy
import re
from datetime import datetime
from decimal import Decimal as D

from pipeline.graph.extract import (
    FLOW_PROPS,
    TRADED_PROPS,
    build_games,
    build_markets,
    build_weeks,
    settlement,
    traded_sql,
    validate,
    week_id,
)

KICKOFF = datetime(2026, 10, 11, 17, 0)


def traded_row(**overrides):
    """One wallet x market: 1 pregame home BUY (10 sh @ 0.4) and 1 post-kickoff away SELL (5 sh @ 0.8)."""
    row = {p: D(0) for p in FLOW_PROPS}
    row.update({
        "proxy_wallet": "0xaaa", "condition_id": "0xc1", "game_id": "2026_05_NYG_WAS",
        "market_count": 1, "trades": 2, "notional_usd": D("8.0"), "tokens_traded": 2,
        "first_trade_utc": datetime(2026, 10, 11, 12, 0), "last_trade_utc": datetime(2026, 10, 11, 18, 0),
        "pre_trades": 1, "pre_notional_usd": D("4.0"),
        "pre_first_trade_utc": datetime(2026, 10, 11, 12, 0), "pre_last_trade_utc": datetime(2026, 10, 11, 12, 0),
        "post_trades": 1, "post_notional_usd": D("4.0"),
        "post_first_trade_utc": datetime(2026, 10, 11, 18, 0), "post_last_trade_utc": datetime(2026, 10, 11, 18, 0),
        "pre_home_buy_shares": D(10), "pre_home_buy_notional_usd": D("4.0"),
        "post_away_sell_shares": D(5), "post_away_sell_notional_usd": D("4.0"),
    })
    row.update(overrides)
    return row


def dataset():
    games = build_games([{
        "game_id": "2026_05_NYG_WAS", "season": 2026, "week": 5, "game_type": "REG",
        "kickoff_utc": KICKOFF, "home_score": 20, "away_score": 20,
        "home_team_code": "WAS", "away_team_code": "NYG", "winner_team_code": None,
    }])
    markets = build_markets([{
        "condition_id": "0xc1", "market_id": "m1", "market_ids": 1, "event_slug": "nfl-nyg-was-2026-10-11",
        "question": "Giants vs. Commanders", "game_id": "2026_05_NYG_WAS", "tokens": 2, "home_tokens": 1,
        "home_token_id": "111", "away_token_id": "222",
        "home_settlement_price": D("0.500000"), "away_settlement_price": D("0.500000"),
        "home_team_code": "WAS", "away_team_code": "NYG",
    }])
    data = {
        "traded": [traded_row()],
        "traders": [{"proxy_wallet": "0xaaa", "first_seen_utc": datetime(2024, 9, 1)}],
        "games": games,
        "markets": markets,
        "teams": [{"team_code": "WAS"}, {"team_code": "NYG"}],
        "weeks": build_weeks(games),
    }
    agg = [{"proxy_wallet": "0xaaa", "game_id": "2026_05_NYG_WAS", "trades": 2,
            "volume_usd": D("8.000000"), "tokens_traded": 2,
            "first_trade_utc": datetime(2026, 10, 11, 12, 0), "last_trade_utc": datetime(2026, 10, 11, 18, 0)}]
    totals = {"trades": 2, "notional_usd": D("8.000000"), "wallets": 1, "games": 1}
    return data, agg, totals


def failed_checks(data, agg, totals):
    checks, _ = validate(data, agg, totals)
    return {c["check"] for c in checks if not c["passed"]}


def test_29_unique_traded_properties_all_in_sql():
    assert len(TRADED_PROPS) == 29
    assert len(set(TRADED_PROPS)) == 29
    aliases = set(re.findall(r"AS (\w+)", traded_sql()))
    assert set(TRADED_PROPS) <= aliases


def test_sql_groups_by_market_not_only_game():
    assert "GROUP BY w.proxy_wallet, o.condition_id, g.game_id" in traded_sql()


def test_settlement_states():
    assert settlement(D("1.000000"), D("0.000000"), "WAS", "NYG") == ("resolved", "WAS")
    assert settlement(D("0"), D("1"), "WAS", "NYG") == ("resolved", "NYG")
    assert settlement(D("0.5"), D("0.5"), "WAS", "NYG") == ("tie", None)
    assert settlement(None, D("1"), "WAS", "NYG") == ("unresolved", None)
    assert settlement(D("0.7"), D("0.3"), "WAS", "NYG") == ("invalid", None)


def test_week_id_and_tie_flag():
    assert week_id(2026, 5) == "2026_W05"
    data, _, _ = dataset()
    assert data["games"][0]["is_tie"] is True


def test_clean_dataset_passes_every_check():
    assert failed_checks(*dataset()) == set()


def test_market_collapse_is_caught():
    data, agg, totals = dataset()
    data["traded"].append(traded_row(condition_id="0xc2"))   # same wallet + game, second market
    failed = failed_checks(data, agg, totals)
    assert "TRADED unique per wallet x game (no market collapse)" in failed


def test_notional_mismatch_vs_agg_is_caught():
    data, agg, totals = dataset()
    agg[0]["volume_usd"] = D("8.000001")
    assert "per-row notional_usd = agg_wallet_game.volume_usd" in failed_checks(data, agg, totals)


def test_window_split_and_kickoff_are_checked():
    data, agg, totals = dataset()
    data["traded"][0]["pre_last_trade_utc"] = KICKOFF          # a "pregame" trade at kickoff
    assert "pre trades before kickoff, post at or after" in failed_checks(data, agg, totals)
    data, agg, totals = dataset()
    data["traded"][0]["pre_trades"] = 2
    assert "pre + post = totals (trades, notional)" in failed_checks(data, agg, totals)


def test_flow_and_tokens_traded_are_checked():
    data, agg, totals = dataset()
    data["traded"][0]["post_away_sell_notional_usd"] = D("3.9")
    assert "home/away buy/sell notional sums to notional_usd" in failed_checks(data, agg, totals)
    data, agg, totals = dataset()
    data["traded"][0]["post_away_sell_shares"] = D(0)
    assert "tokens_traded matches outcomes with shares" in failed_checks(data, agg, totals)


def test_missing_nodes_and_bad_settlement_are_caught():
    data, agg, totals = dataset()
    data["traders"] = []
    assert "TRADED wallet exists as Trader" in failed_checks(data, agg, totals)
    data, agg, totals = dataset()
    bad = copy.deepcopy(data["markets"][0])
    data["markets"] = build_markets([{**bad, "home_settlement_price": D("0.7"),
                                      "away_settlement_price": D("0.3")}])
    assert "settlement prices are 1/0, 0/1, 0.5/0.5, or NULL" in failed_checks(data, agg, totals)


def test_tie_must_agree_with_score():
    data, agg, totals = dataset()
    data["games"][0]["is_tie"] = False
    assert "Market winner/tie agrees with Game score (D-025)" in failed_checks(data, agg, totals)


def test_fact_totals_are_reconciled():
    data, agg, totals = dataset()
    totals["trades"] = 3
    assert "sum(trades) = fact_trade rows" in failed_checks(data, agg, totals)
