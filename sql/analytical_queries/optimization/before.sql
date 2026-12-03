-- Q3 index comparison: same raw-trade query; only index availability differs.
SELECT g.game_id, g.week, SUM(t.notional_usd) AS volume_usd,
       COUNT(*) AS trades, COUNT(DISTINCT t.wallet_key) AS unique_wallets
FROM gold.fact_trade t IGNORE INDEX (ix_fact_trade_game_wallet_notional)
JOIN gold.dim_game g ON g.game_key = t.game_key
WHERE g.season = :season
GROUP BY g.game_key, g.game_id, g.week
ORDER BY volume_usd DESC, g.game_id
