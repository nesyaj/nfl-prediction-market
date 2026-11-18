-- Q5 market_context: one row per game (market) with at least one in-scope trade.
-- Crowding for niche selection (S9) in both windows, kickoff for slots (S7, S8), week for coverage (A7),
-- home and away teams for the teams available to a wallet (S3).
SELECT st.game_id,
       MIN(st.week)                                                               AS week,
       MIN(st.kickoff_utc)                                                        AS kickoff_utc,
       ht.team_code                                                               AS home_team_code,
       awt.team_code                                                              AS away_team_code,
       COUNT(DISTINCT st.proxy_wallet)                                            AS wallets_all,
       COUNT(DISTINCT CASE WHEN st.is_pregame = 1 THEN st.proxy_wallet END)       AS wallets_pre,
       COUNT(*)                                                                   AS trades
FROM scope_trades st
JOIN gold.dim_game g   ON g.game_id    = st.game_id
JOIN gold.dim_team ht  ON ht.team_key  = g.home_team_key
JOIN gold.dim_team awt ON awt.team_key = g.away_team_key
GROUP BY st.game_id, ht.team_code, awt.team_code
