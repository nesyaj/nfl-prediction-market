-- Q6 trade_rows: one row per trade with the values that need medians in Python (MySQL 8 has no
-- median), and the gap to the same wallet's previous trade in the same game (Y17, Y18).
-- Ties on traded_at_utc give a 0-second gap regardless of their order, so the result is deterministic.
SELECT st.proxy_wallet,
       st.game_id,
       st.notional_usd,
       st.minutes_before_kickoff,
       st.is_pregame,
       TIMESTAMPDIFF(SECOND,
                     LAG(st.traded_at_utc) OVER (PARTITION BY st.proxy_wallet, st.game_id
                                                 ORDER BY st.traded_at_utc),
                     st.traded_at_utc)                                            AS gap_seconds
FROM scope_trades st
