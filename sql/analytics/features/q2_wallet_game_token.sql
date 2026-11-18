-- Q2 wallet_game_token: one row per wallet x game x token (team side). BUY and SELL kept as
-- separate columns. Feeds team concentration (S1 to S5), game shares (S6), two-sided and
-- round-trip shares (Y11, Y12), and the within-token flow balance (Y13, descriptive).
SELECT st.proxy_wallet,
       st.game_id,
       st.is_home_team,
       st.team_code,
       COUNT(*)                                                                   AS trades,
       SUM(CASE WHEN st.is_pregame = 1 THEN 1 ELSE 0 END)                         AS pre_trades,
       SUM(CASE WHEN st.side = 'BUY'  THEN 1 ELSE 0 END)                          AS n_buy,
       SUM(CASE WHEN st.side = 'SELL' THEN 1 ELSE 0 END)                          AS n_sell,
       SUM(st.notional_usd)                                                       AS notional_usd,
       SUM(CASE WHEN st.side = 'BUY'  THEN st.notional_usd ELSE 0 END)            AS buy_notional_usd,
       SUM(CASE WHEN st.side = 'SELL' THEN st.notional_usd ELSE 0 END)            AS sell_notional_usd,
       SUM(CASE WHEN st.side = 'BUY'  THEN st.size_shares  ELSE 0 END)            AS buy_shares,
       SUM(CASE WHEN st.side = 'SELL' THEN st.size_shares  ELSE 0 END)            AS sell_shares
FROM scope_trades st
GROUP BY st.proxy_wallet, st.game_id, st.is_home_team, st.team_code
