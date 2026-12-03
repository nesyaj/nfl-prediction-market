-- Optimization for Q3: reuse the existing pipeline-refreshed summary table.
-- One row per wallet/game, so COUNT(*) gives distinct wallets per game.
SELECT g.game_id, g.week, SUM(a.volume_usd) AS volume_usd,
       SUM(a.trades) AS trades, COUNT(*) AS unique_wallets
FROM gold.agg_wallet_game a JOIN gold.dim_game g ON g.game_key = a.game_key
WHERE g.season = :season
GROUP BY g.game_key, g.game_id, g.week
ORDER BY volume_usd DESC, g.game_id
