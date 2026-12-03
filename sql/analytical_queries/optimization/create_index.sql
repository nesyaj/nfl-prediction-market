-- Add a covering index for Q3 game activity totals.
-- The runner checks for this exact index before executing this statement.
-- Existing indexes and rows are retained. Requires INDEX privilege on gold.fact_trade.
CREATE INDEX ix_fact_trade_game_wallet_notional
    ON gold.fact_trade (game_key, wallet_key, notional_usd)
