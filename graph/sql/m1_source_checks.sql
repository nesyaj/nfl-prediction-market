-- Milestone 1: read-only source checks for the Neo4j projection (2026 REG, gold schema).
-- Run in MySQL Workbench against RDS. Every statement is a SELECT; nothing is written.
-- Expected values come from local bronze (weeks 1 to 9, pulled 2026-11-11). If gold now
-- includes later weeks, counts will be higher; record the actual values in docs/data_model/graph.md.

SET SESSION TRANSACTION READ ONLY;
SET time_zone = '+00:00';
USE gold;

-- C1. Scope size. Expected: games 136, markets 136, trades 306068, wallets 20740, max_week 9
SELECT COUNT(DISTINCT g.game_id)       AS games,
       COUNT(DISTINCT o.market_id)     AS markets,
       COUNT(*)                        AS trades,
       COUNT(DISTINCT w.proxy_wallet)  AS wallets,
       MIN(g.week) AS min_week, MAX(g.week) AS max_week,
       SUM(ft.is_pregame)              AS pregame_trades,
       SUM(NOT ft.is_pregame)          AS post_kickoff_trades   -- expected 98663 / 207405
FROM fact_trade ft
JOIN dim_outcome o ON o.outcome_key = ft.outcome_key
JOIN dim_game    g ON g.game_key    = ft.game_key
JOIN dim_wallet  w ON w.wallet_key  = ft.wallet_key
WHERE g.season = 2026 AND g.game_type = 'REG';

-- C2. Gold fact_trade vs silver trade for 2026 REG. Expected: difference 0
SELECT (SELECT COUNT(*)
        FROM silver.trade t
        JOIN silver.outcome_token ot ON ot.token_id = t.token_id
        JOIN silver.market m        ON m.market_id = ot.market_id
        JOIN silver.game sg         ON sg.game_id  = m.game_id
        WHERE sg.season = 2026 AND sg.game_type = 'REG')
     - (SELECT COUNT(*) FROM fact_trade ft JOIN dim_game g ON g.game_key = ft.game_key
        WHERE g.season = 2026 AND g.game_type = 'REG') AS silver_minus_gold;

-- C3. Grouping by wallet + game must not collapse markets.
-- Expected: 0 rows (every game has exactly 1 market, 1 condition_id, 2 tokens).
SELECT g.game_id, COUNT(DISTINCT o.market_id) AS markets,
       COUNT(DISTINCT o.condition_id) AS conditions, COUNT(*) AS tokens
FROM dim_outcome o JOIN dim_game g ON g.game_key = o.game_key
WHERE g.season = 2026 AND g.game_type = 'REG'
GROUP BY g.game_id
HAVING markets <> 1 OR conditions <> 1 OR tokens <> 2;

-- C4. Each game's two tokens are one home and one away. Expected: 0 rows
SELECT g.game_id, SUM(o.is_home_team) AS home_tokens
FROM dim_outcome o JOIN dim_game g ON g.game_key = o.game_key
WHERE g.season = 2026 AND g.game_type = 'REG'
GROUP BY g.game_id HAVING home_tokens <> 1;

-- C5. Proposed graph extract (wallet x game x market) reconciled to agg_wallet_game.
-- Expected: rows_extract = rows_agg = matched (about 100442), all mismatch counts 0.
WITH ex AS (
    SELECT ft.wallet_key, ft.game_key,
           COUNT(DISTINCT o.market_id)    AS markets,
           COUNT(*)                       AS trades,
           SUM(ft.notional_usd)           AS volume_usd,
           COUNT(DISTINCT ft.outcome_key) AS tokens_traded,
           MIN(ft.traded_at_utc)          AS first_trade_utc,
           MAX(ft.traded_at_utc)          AS last_trade_utc
    FROM fact_trade ft
    JOIN dim_outcome o ON o.outcome_key = ft.outcome_key
    JOIN dim_game g    ON g.game_key    = ft.game_key
    WHERE g.season = 2026 AND g.game_type = 'REG'
    GROUP BY ft.wallet_key, ft.game_key
),
agg AS (
    SELECT a.* FROM agg_wallet_game a JOIN dim_game g ON g.game_key = a.game_key
    WHERE g.season = 2026 AND g.game_type = 'REG'
)
SELECT (SELECT COUNT(*) FROM ex)                         AS rows_extract,
       (SELECT COUNT(*) FROM agg)                             AS rows_agg,
       COUNT(*)                                               AS matched,
       SUM(e.markets <> 1)                                    AS multi_market_rows,
       SUM(e.trades <> a.trades)                              AS trade_mismatch,
       SUM(ABS(e.volume_usd - a.volume_usd) > 0.000001)       AS volume_mismatch,
       SUM(e.tokens_traded <> a.tokens_traded)                AS tokens_mismatch,
       SUM(e.first_trade_utc <> a.first_trade_utc
           OR e.last_trade_utc <> a.last_trade_utc)           AS time_mismatch
FROM ex e JOIN agg a ON a.wallet_key = e.wallet_key AND a.game_key = e.game_key;

-- C6. Totals reconcile (trades and volume). Expected: both differences 0
SELECT (SELECT SUM(a.trades) FROM agg_wallet_game a JOIN dim_game g ON g.game_key = a.game_key
        WHERE g.season = 2026 AND g.game_type = 'REG')
     - (SELECT COUNT(*) FROM fact_trade ft JOIN dim_game g ON g.game_key = ft.game_key
        WHERE g.season = 2026 AND g.game_type = 'REG') AS trade_diff,
       (SELECT SUM(a.volume_usd) FROM agg_wallet_game a JOIN dim_game g ON g.game_key = a.game_key
        WHERE g.season = 2026 AND g.game_type = 'REG')
     - (SELECT SUM(ft.notional_usd) FROM fact_trade ft JOIN dim_game g ON g.game_key = ft.game_key
        WHERE g.season = 2026 AND g.game_type = 'REG') AS volume_diff;

-- C7. Settlement states for games in scope. Expected: resolved 135, tie 1, unresolved 0;
-- tie_score_mismatch 0; tie game has winner_team_key NULL and is_winner FALSE for both tokens (D-025).
SELECT status, COUNT(*) AS games, SUM(tie_score_mismatch) AS tie_score_mismatch
FROM (
    SELECT g.game_id,
           CASE WHEN SUM(o.settlement_price = 0.5) = 2 THEN 'tie'
                WHEN SUM(o.settlement_price = 1) = 1 AND SUM(o.settlement_price = 0) = 1 THEN 'resolved'
                ELSE 'unresolved' END AS status,
           (SUM(o.settlement_price = 0.5) = 2) <> (MAX(g.home_score) = MAX(g.away_score)) AS tie_score_mismatch
    FROM dim_outcome o JOIN dim_game g ON g.game_key = o.game_key
    WHERE g.season = 2026 AND g.game_type = 'REG'
      AND EXISTS (SELECT 1 FROM fact_trade ft WHERE ft.game_key = g.game_key)
    GROUP BY g.game_id
) s GROUP BY status;

SELECT g.game_id, g.winner_team_key, o.outcome_label, o.settlement_price, o.is_winner
FROM dim_outcome o JOIN dim_game g ON g.game_key = o.game_key
WHERE g.season = 2026 AND o.settlement_price = 0.5;

-- C8. Graph size estimate. Expected: about 20740 traders, 100442 TRADED, 47627 with pregame activity
SELECT COUNT(DISTINCT a.wallet_key) AS trader_nodes, COUNT(*) AS traded_rels
FROM agg_wallet_game a JOIN dim_game g ON g.game_key = a.game_key
WHERE g.season = 2026 AND g.game_type = 'REG';

SELECT COUNT(*) AS traded_rels_with_pregame
FROM (SELECT DISTINCT ft.wallet_key, ft.game_key
      FROM fact_trade ft JOIN dim_game g ON g.game_key = ft.game_key
      WHERE g.season = 2026 AND g.game_type = 'REG' AND ft.is_pregame) x;

-- C9. Value domains used by the formulas. Expected: only BUY/SELL; no NULL notional
SELECT ft.side, COUNT(*) AS trades, SUM(ft.notional_usd IS NULL) AS null_notional
FROM fact_trade ft JOIN dim_game g ON g.game_key = ft.game_key
WHERE g.season = 2026 AND g.game_type = 'REG'
GROUP BY ft.side;
