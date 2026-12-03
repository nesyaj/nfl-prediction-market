-- S3 pair detail: SQL equivalent of Cypher C2 (two wallets in each shared market in the window).
-- String sort keys use CAST(... AS BINARY): byte (code point) order, the same as Neo4j and Python.
-- The gold columns use a case- and accent-insensitive collation that sorts '_' before letters, so
-- '2026_03_LA_DEN' would sort before '2026_03_LAC_BUF' in MySQL but after it in Neo4j.
-- Appended to S0 only (no pairs CTE). Shares are taker BUY / SELL shares per token in the window.
, a AS (
    SELECT wallet_key FROM gold.dim_wallet WHERE proxy_wallet = %(wallet)s
),
b AS (
    SELECT wallet_key FROM gold.dim_wallet WHERE proxy_wallet = %(other)s
),
shared_m AS (
    SELECT wa.game_key
    FROM wm wa
    JOIN wm wb ON wb.game_key = wa.game_key
    WHERE wa.wallet_key = (SELECT wallet_key FROM a)
      AND wb.wallet_key = (SELECT wallet_key FROM b)
),
msize AS (
    SELECT wm.game_key, COUNT(*) AS n_m
    FROM wm
    WHERE wm.game_key IN (SELECT game_key FROM shared_m)
    GROUP BY wm.game_key
),
flows AS (
    SELECT ft.wallet_key, ft.game_key,
           COUNT(*)                                                         AS trades,
           SUM(CASE WHEN ft.is_pregame = 1 THEN 1 ELSE 0 END)               AS pre_trades,
           SUM(CASE WHEN o.is_home_team = 1 AND ft.side = 'BUY'
                     AND (%(window)s = 'all' OR ft.is_pregame = 1) THEN ft.size_shares ELSE 0 END) AS home_buy_shares,
           SUM(CASE WHEN o.is_home_team = 1 AND ft.side = 'SELL'
                     AND (%(window)s = 'all' OR ft.is_pregame = 1) THEN ft.size_shares ELSE 0 END) AS home_sell_shares,
           SUM(CASE WHEN o.is_home_team = 0 AND ft.side = 'BUY'
                     AND (%(window)s = 'all' OR ft.is_pregame = 1) THEN ft.size_shares ELSE 0 END) AS away_buy_shares,
           SUM(CASE WHEN o.is_home_team = 0 AND ft.side = 'SELL'
                     AND (%(window)s = 'all' OR ft.is_pregame = 1) THEN ft.size_shares ELSE 0 END) AS away_sell_shares
    FROM gold.fact_trade ft
    JOIN gold.dim_outcome o ON o.outcome_key = ft.outcome_key
    WHERE ft.wallet_key IN (SELECT wallet_key FROM a UNION ALL SELECT wallet_key FROM b)
      AND ft.game_key IN (SELECT game_key FROM shared_m)
    GROUP BY ft.wallet_key, ft.game_key
)
SELECT g.game_id, g.week, ht.team_code AS home_team, awt.team_code AS away_team, ms.n_m,
       fa.trades AS a_trades, fa.pre_trades AS a_pre_trades,
       fb.trades AS b_trades, fb.pre_trades AS b_pre_trades,
       fa.home_buy_shares AS a_home_buy_shares, fa.home_sell_shares AS a_home_sell_shares,
       fa.away_buy_shares AS a_away_buy_shares, fa.away_sell_shares AS a_away_sell_shares,
       fb.home_buy_shares AS b_home_buy_shares, fb.home_sell_shares AS b_home_sell_shares,
       fb.away_buy_shares AS b_away_buy_shares, fb.away_sell_shares AS b_away_sell_shares
FROM shared_m s
JOIN gold.dim_game g    ON g.game_key = s.game_key
JOIN gold.dim_team ht   ON ht.team_key = g.home_team_key
JOIN gold.dim_team awt  ON awt.team_key = g.away_team_key
JOIN msize ms           ON ms.game_key = s.game_key
JOIN flows fa           ON fa.game_key = s.game_key AND fa.wallet_key = (SELECT wallet_key FROM a)
JOIN flows fb           ON fb.game_key = s.game_key AND fb.wallet_key = (SELECT wallet_key FROM b)
ORDER BY g.week, CAST(g.game_id AS BINARY)
