-- Q10 wallet_market: one row per wallet x market (game) with at least one in-scope trade.
-- Appended to the Phase B scope CTE (sql/analytics/features/q0_scope_trades.sql) by
-- pipeline/similarity/sources.py, so the scope filter stays defined in one place.
-- Feeds the participation incidence for Phase C similarity (D-028):
--   window 'all' = every row; window 'pre' = rows with pre_trades > 0.
-- Each 2026 game has exactly one moneyline market (graph check C3), so game_id identifies the market.
SELECT st.proxy_wallet,
       st.game_id,
       MIN(st.week)                                               AS week,
       COUNT(*)                                                   AS trades,
       SUM(CASE WHEN st.is_pregame = 1 THEN 1 ELSE 0 END)         AS pre_trades
FROM scope_trades st
GROUP BY st.proxy_wallet, st.game_id
