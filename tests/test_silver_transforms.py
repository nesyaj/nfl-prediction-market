"""Offline tests for the pandas Bronze-to-Silver transformations."""

from datetime import datetime

from pipeline.silver.transforms import (
    build_game_frame,
    build_market_frames,
    build_price_frame,
    build_trade_frames,
    build_team_frame,
)


RUN_ID = "silver_test"
LOADED_AT = datetime(2026, 11, 11, 12, 0)


def nflverse_bytes():
    return (
        "game_id,season,game_type,week,gameday,gametime,away_team,home_team,"
        "away_score,home_score,overtime,away_moneyline,home_moneyline\n"
        "2025_01_DAL_PHI,2025,REG,1,2025-09-04,20:20,DAL,PHI,20,24,0,130,-150\n"
    ).encode()


def gamma_event():
    return {
        "id": "100",
        "slug": "nfl-dal-phi-2025-09-04",
        "title": "Cowboys vs. Eagles",
        "startTime": "2025-09-05T00:20:00Z",
        "teams": [
            {"abbreviation": "DAL", "ordering": "away"},
            {"abbreviation": "PHI", "ordering": "home"},
        ],
        "markets": [
            {
                "id": "200",
                "slug": "nfl-dal-phi-2025-09-04",
                "conditionId": "0xabc",
                "question": "Cowboys vs. Eagles",
                "sportsMarketType": "moneyline",
                "gameStartTime": "2025-09-05T00:20:00Z",
                "closed": True,
                "outcomes": '["Cowboys", "Eagles"]',
                "clobTokenIds": '["111", "222"]',
                "outcomePrices": '["0", "1"]',
                "volumeNum": 1000,
            }
        ],
    }


def test_build_dimension_frames():
    teams = build_team_frame(RUN_ID, LOADED_AT)
    games = build_game_frame(nflverse_bytes(), [2025], RUN_ID, LOADED_AT)
    markets, tokens = build_market_frames([gamma_event()], games, RUN_ID, LOADED_AT)

    assert len(teams) == 32
    assert games.iloc[0]["kickoff_utc"] == datetime(2025, 9, 5, 0, 20)
    assert markets.iloc[0]["game_id"] == "2025_01_DAL_PHI"
    assert tokens["token_id"].tolist() == ["111", "222"]
    assert tokens.loc[tokens["token_id"] == "222", "is_winner"].iloc[0]


def test_build_price_frame_keeps_token_as_string():
    envelope = {
        "params": {"token_id": "111", "bucket_seconds": 10800},
        "response": {
            "data": [{"timestamp": 1757031600, "price": 0.6, "resolution_seconds": 10800}]
        },
    }
    frame = build_price_frame(envelope, "history_long", RUN_ID, LOADED_AT)
    assert frame.iloc[0]["token_id"] == "111"
    assert frame.iloc[0]["window_seconds"] == 10800


def test_build_wallet_and_trade_frames():
    envelope = {
        "response": {
            "data": [
                {
                    "proxy_wallet": "0x123",
                    "pseudonym": "Example",
                    "side": "BUY",
                    "token_id": "111",
                    "size": 2.5,
                    "price": 0.6,
                    "timestamp": 1757031600,
                    "transaction_hash": "0xabc",
                }
            ]
        }
    }
    wallets, trades = build_trade_frames(envelope, RUN_ID, LOADED_AT)
    assert wallets.iloc[0]["proxy_wallet"] == "0x123"
    assert trades.iloc[0]["token_id"] == "111"
    assert len(trades.iloc[0]["dedup_key"]) == 64
