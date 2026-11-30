-- Q9 reference_totals: gold totals for the same scope and snapshot, used by validation V1.
SELECT (SELECT COUNT(*) FROM scope_trades)                                         AS trades,
       (SELECT SUM(notional_usd) FROM scope_trades)                                AS notional_usd,
       (SELECT SUM(CASE WHEN is_pregame = 1 THEN 1 ELSE 0 END) FROM scope_trades)  AS pregame_trades,
       (SELECT SUM(CASE WHEN side = 'SELL' THEN 1 ELSE 0 END) FROM scope_trades)   AS sell_trades,
       (SELECT COUNT(DISTINCT proxy_wallet) FROM scope_trades)                     AS wallets,
       (SELECT COUNT(DISTINCT game_id) FROM scope_trades)                          AS games,
       (SELECT COUNT(*) FROM (SELECT DISTINCT proxy_wallet, game_id FROM scope_trades) wg) AS wallet_games
