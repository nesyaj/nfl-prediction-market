-- Q1 wallet_activity: one row per wallet. Counts (support columns), sums by side and window,
-- price-band and timing sums, largest fill. Ratios, means, and spreads are formed in derive.py
-- (exact DECIMAL sums here; floating-point steps in one deterministic place).
-- Parameters: fav_cut, longshot_cut, near_cert_cut, early_minutes (plus Q0 scope).
SELECT st.proxy_wallet,
       MIN(st.first_seen_utc)                                                     AS first_seen_utc,
       MIN(st.traded_at_utc)                                                      AS first_trade_utc,
       MAX(st.traded_at_utc)                                                      AS last_trade_utc,
       COUNT(*)                                                                   AS n_trades,
       COUNT(DISTINCT st.game_id)                                                 AS n_games,
       COUNT(DISTINCT CASE WHEN st.is_pregame = 1 THEN st.game_id END)            AS n_games_pre,
       SUM(CASE WHEN st.side = 'BUY'  THEN 1 ELSE 0 END)                          AS n_buy,
       SUM(CASE WHEN st.side = 'SELL' THEN 1 ELSE 0 END)                          AS n_sell,
       SUM(CASE WHEN st.is_pregame = 1 THEN 1 ELSE 0 END)                         AS n_pre,
       SUM(CASE WHEN st.is_pregame = 0 THEN 1 ELSE 0 END)                         AS n_post,
       SUM(CASE WHEN st.is_pregame = 1 AND st.side = 'BUY'  THEN 1 ELSE 0 END)    AS n_pre_buy,
       SUM(CASE WHEN st.is_pregame = 1 AND st.side = 'SELL' THEN 1 ELSE 0 END)    AS n_pre_sell,
       SUM(CASE WHEN st.is_pregame = 0 AND st.side = 'BUY'  THEN 1 ELSE 0 END)    AS n_post_buy,
       SUM(CASE WHEN st.is_pregame = 0 AND st.side = 'SELL' THEN 1 ELSE 0 END)    AS n_post_sell,
       SUM(st.notional_usd)                                                       AS total_notional_usd,
       SUM(CASE WHEN st.side = 'BUY'  THEN st.notional_usd ELSE 0 END)            AS buy_notional_usd,
       SUM(CASE WHEN st.side = 'SELL' THEN st.notional_usd ELSE 0 END)            AS sell_notional_usd,
       SUM(CASE WHEN st.is_pregame = 1 THEN st.notional_usd ELSE 0 END)           AS pre_notional_usd,
       SUM(CASE WHEN st.is_pregame = 1 AND st.side = 'BUY'  THEN st.notional_usd ELSE 0 END) AS pre_buy_notional_usd,
       SUM(CASE WHEN st.is_pregame = 1 AND st.side = 'SELL' THEN st.notional_usd ELSE 0 END) AS pre_sell_notional_usd,
       SUM(CASE WHEN st.is_pregame = 0 AND st.side = 'BUY'  THEN st.notional_usd ELSE 0 END) AS post_buy_notional_usd,
       SUM(CASE WHEN st.is_pregame = 0 AND st.side = 'SELL' THEN st.notional_usd ELSE 0 END) AS post_sell_notional_usd,
       SUM(CASE WHEN st.is_pregame = 1 AND st.side = 'BUY'  THEN st.size_shares  ELSE 0 END) AS pre_buy_shares,
       SUM(CASE WHEN st.is_pregame = 1 AND st.side = 'SELL' THEN st.size_shares  ELSE 0 END) AS pre_sell_shares,
       SUM(CASE WHEN st.is_pregame = 1 AND st.offset_key = 0 THEN st.notional_usd ELSE 0 END) AS pre_final_hour_notional_usd,
       SUM(CASE WHEN st.is_pregame = 1 AND st.minutes_before_kickoff >= %(early_minutes)s
                THEN st.notional_usd ELSE 0 END)                                  AS pre_early_notional_usd,
       SUM(CASE WHEN st.is_pregame = 0 AND st.side = 'BUY'  AND st.price >= %(near_cert_cut)s
                THEN st.notional_usd ELSE 0 END)                                  AS post_buy_near_cert_notional_usd,
       SUM(CASE WHEN st.is_pregame = 0 AND st.side = 'SELL' AND st.price >= %(near_cert_cut)s
                THEN st.notional_usd ELSE 0 END)                                  AS post_sell_near_cert_notional_usd,
       SUM(CASE WHEN st.is_pregame = 1 AND st.side = 'BUY'  AND st.price <  %(longshot_cut)s
                THEN st.notional_usd ELSE 0 END)                                  AS pre_buy_longshot_notional_usd,
       SUM(CASE WHEN st.is_pregame = 1 AND st.side = 'BUY'  AND st.price >= %(fav_cut)s
                THEN st.notional_usd ELSE 0 END)                                  AS pre_buy_fav_notional_usd,
       SUM(CASE WHEN st.side = 'BUY'  AND st.is_home_team = 1 THEN st.notional_usd ELSE 0 END) AS buy_home_notional_usd,
       SUM(CASE WHEN st.side = 'SELL' AND st.is_home_team = 1 THEN st.notional_usd ELSE 0 END) AS sell_home_notional_usd,
       SUM(CASE WHEN st.is_pregame = 1 AND st.side = 'BUY'  AND st.is_winner = 1
                THEN st.notional_usd ELSE 0 END)                                  AS pre_buy_winner_notional_usd,
       SUM(CASE WHEN st.is_pregame = 1 AND st.side = 'SELL' AND st.is_winner = 1
                THEN st.notional_usd ELSE 0 END)                                  AS pre_sell_winner_notional_usd,
       MAX(st.notional_usd)                                                       AS max_trade_notional_usd
FROM scope_trades st
GROUP BY st.proxy_wallet
