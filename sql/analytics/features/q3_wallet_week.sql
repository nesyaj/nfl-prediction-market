-- Q3 wallet_week: one row per wallet x active week. Feeds retention (R1 to R9) and coverage (A7).
SELECT st.proxy_wallet,
       st.week,
       COUNT(*)                     AS trades,
       COUNT(DISTINCT st.game_id)   AS games,
       SUM(st.notional_usd)         AS notional_usd
FROM scope_trades st
GROUP BY st.proxy_wallet, st.week
