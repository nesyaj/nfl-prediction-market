// C2 pair detail: two wallets side by side in every market they share in the window.
// Parameters: $wallet, $other, $window ('pre' or 'all').
// Shares are taker BUY / SELL shares per token in the window ('pre': pregame only; 'all': pre + post).
// They are traded flow, not holdings. n_m = all wallets active in the market in the window (crowding).
MATCH (a:Trader {proxy_wallet: $wallet})-[ra:TRADED]->(m:Market)<-[rb:TRADED]-(b:Trader {proxy_wallet: $other})
WHERE $window = 'all' OR (ra.pre_trades > 0 AND rb.pre_trades > 0)
MATCH (m)-[:FOR_GAME]->(g:Game)
MATCH (g)-[:HOME]->(ht:Team)
MATCH (g)-[:AWAY]->(at:Team)
WITH g, ht, at, ra, rb,
     COUNT { (m)<-[r:TRADED]-() WHERE $window = 'all' OR r.pre_trades > 0 } AS n_m,
     CASE WHEN $window = 'pre' THEN 0.0 ELSE 1.0 END AS post
RETURN g.game_id AS game_id, g.week AS week, ht.team_code AS home_team, at.team_code AS away_team, n_m,
       ra.trades AS a_trades, ra.pre_trades AS a_pre_trades,
       rb.trades AS b_trades, rb.pre_trades AS b_pre_trades,
       ra.pre_home_buy_shares + post * ra.post_home_buy_shares AS a_home_buy_shares,
       ra.pre_home_sell_shares + post * ra.post_home_sell_shares AS a_home_sell_shares,
       ra.pre_away_buy_shares + post * ra.post_away_buy_shares AS a_away_buy_shares,
       ra.pre_away_sell_shares + post * ra.post_away_sell_shares AS a_away_sell_shares,
       rb.pre_home_buy_shares + post * rb.post_home_buy_shares AS b_home_buy_shares,
       rb.pre_home_sell_shares + post * rb.post_home_sell_shares AS b_home_sell_shares,
       rb.pre_away_buy_shares + post * rb.post_away_buy_shares AS b_away_buy_shares,
       rb.pre_away_sell_shares + post * rb.post_away_sell_shares AS b_away_sell_shares,
       ra.first_trade_utc AS a_first_trade_utc, rb.first_trade_utc AS b_first_trade_utc
ORDER BY week, game_id
