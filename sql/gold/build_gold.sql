-- =====================================================================
-- Build GOLD from SILVER (MySQL 8.0+)                           v0.2 draft
--
-- Full rebuild: empties every Gold table, then refills it from Silver with
-- INSERT ... SELECT. Safe to rerun at any time; Silver is never changed.
-- Run after sql/ddl/gold.sql has created the tables.
-- Reads Silver from `silver` and writes to the `gold` schema.
-- Order matters: dimensions first, then facts, then summaries.
-- =====================================================================

USE gold;

-- 0. Empty Gold (children first is not needed while checks are off) -------
SET FOREIGN_KEY_CHECKS = 0;
TRUNCATE TABLE agg_wallet_game;
TRUNCATE TABLE fact_outcome_result;
TRUNCATE TABLE fact_checkpoint_price;
TRUNCATE TABLE fact_price;
TRUNCATE TABLE fact_trade;
TRUNCATE TABLE dim_outcome;
TRUNCATE TABLE dim_wallet;
TRUNCATE TABLE dim_game;
TRUNCATE TABLE dim_kickoff_offset;
TRUNCATE TABLE dim_date;
TRUNCATE TABLE dim_team;
SET FOREIGN_KEY_CHECKS = 1;

-- 1. dim_team: one row per franchise, straight from silver team -----------
INSERT INTO dim_team (team_code, team_name, nickname, conference, division)
SELECT team_code, team_name, nickname, conference, division
FROM silver.team
ORDER BY team_code;

-- 2. dim_date: every day from the earliest to the latest date in Silver ---
-- Digits 0-9 crossed four times give up to 10,000 consecutive days.
INSERT INTO dim_date (date_key, full_date, year_num, month_num, month_name,
                      day_of_month, day_of_week, is_weekend)
SELECT CAST(DATE_FORMAT(d.full_date, '%Y%m%d') AS UNSIGNED),
       d.full_date,
       YEAR(d.full_date),
       MONTH(d.full_date),
       MONTHNAME(d.full_date),
       DAYOFMONTH(d.full_date),
       DAYNAME(d.full_date),
       DAYOFWEEK(d.full_date) IN (1, 7)
FROM (
    SELECT DATE_ADD(b.first_day, INTERVAL (th.n * 1000 + h.n * 100 + t.n * 10 + o.n) DAY) AS full_date,
           b.last_day
    FROM (
        SELECT LEAST(g.first_day,
                     COALESCE(tr.first_day, g.first_day),
                     COALESCE(p.first_day, g.first_day)) AS first_day,
               GREATEST(g.last_day,
                        COALESCE(tr.last_day, g.last_day),
                        COALESCE(p.last_day, g.last_day)) AS last_day
        FROM (SELECT MIN(game_date_local) AS first_day, MAX(game_date_local) AS last_day FROM silver.game) AS g
        CROSS JOIN (SELECT DATE(MIN(traded_at_utc)) AS first_day, DATE(MAX(traded_at_utc)) AS last_day FROM silver.trade) AS tr
        CROSS JOIN (SELECT DATE(MIN(observed_at_utc)) AS first_day, DATE(MAX(observed_at_utc)) AS last_day FROM silver.price_observation) AS p
    ) AS b
    CROSS JOIN (SELECT 0 AS n UNION ALL SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4
                UNION ALL SELECT 5 UNION ALL SELECT 6 UNION ALL SELECT 7 UNION ALL SELECT 8 UNION ALL SELECT 9) AS o
    CROSS JOIN (SELECT 0 AS n UNION ALL SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4
                UNION ALL SELECT 5 UNION ALL SELECT 6 UNION ALL SELECT 7 UNION ALL SELECT 8 UNION ALL SELECT 9) AS t
    CROSS JOIN (SELECT 0 AS n UNION ALL SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4
                UNION ALL SELECT 5 UNION ALL SELECT 6 UNION ALL SELECT 7 UNION ALL SELECT 8 UNION ALL SELECT 9) AS h
    CROSS JOIN (SELECT 0 AS n UNION ALL SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4
                UNION ALL SELECT 5 UNION ALL SELECT 6 UNION ALL SELECT 7 UNION ALL SELECT 8 UNION ALL SELECT 9) AS th
) AS d
WHERE d.full_date <= d.last_day;

-- 3. dim_kickoff_offset: hours 0 to 168 before kickoff, with buckets ------
INSERT INTO dim_kickoff_offset (offset_key, bucket_label, bucket_order)
SELECT x.hours,
       CASE WHEN x.hours < 1  THEN '0-1h'
            WHEN x.hours < 3  THEN '1-3h'
            WHEN x.hours < 6  THEN '3-6h'
            WHEN x.hours < 12 THEN '6-12h'
            WHEN x.hours < 24 THEN '12-24h'
            WHEN x.hours < 48 THEN '24-48h'
            ELSE '48h+' END,
       CASE WHEN x.hours < 1  THEN 1
            WHEN x.hours < 3  THEN 2
            WHEN x.hours < 6  THEN 3
            WHEN x.hours < 12 THEN 4
            WHEN x.hours < 24 THEN 5
            WHEN x.hours < 48 THEN 6
            ELSE 7 END
FROM (
    SELECT h.n * 100 + t.n * 10 + o.n AS hours
    FROM (SELECT 0 AS n UNION ALL SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4
          UNION ALL SELECT 5 UNION ALL SELECT 6 UNION ALL SELECT 7 UNION ALL SELECT 8 UNION ALL SELECT 9) AS o
    CROSS JOIN (SELECT 0 AS n UNION ALL SELECT 1 UNION ALL SELECT 2 UNION ALL SELECT 3 UNION ALL SELECT 4
                UNION ALL SELECT 5 UNION ALL SELECT 6 UNION ALL SELECT 7 UNION ALL SELECT 8 UNION ALL SELECT 9) AS t
    CROSS JOIN (SELECT 0 AS n UNION ALL SELECT 1) AS h
) AS x
WHERE x.hours <= 168;

-- 4. dim_game: NFLverse games with team keys and the winner ---------------
INSERT INTO dim_game (game_id, season, game_type, is_playoff, week, game_date_key,
                      kickoff_utc, home_team_key, away_team_key, winner_team_key,
                      home_score, away_score, overtime, home_moneyline, away_moneyline)
SELECT g.game_id,
       g.season,
       g.game_type,
       g.game_type <> 'REG',
       g.week,
       CAST(DATE_FORMAT(g.game_date_local, '%Y%m%d') AS UNSIGNED),
       g.kickoff_utc,
       ht.team_key,
       awt.team_key,
       CASE WHEN g.home_score > g.away_score THEN ht.team_key
            WHEN g.away_score > g.home_score THEN awt.team_key
            ELSE NULL END,
       g.home_score,
       g.away_score,
       g.overtime,
       g.home_moneyline,
       g.away_moneyline
FROM silver.game AS g
JOIN dim_team AS ht ON ht.team_code = g.home_team_code
JOIN dim_team AS awt ON awt.team_code = g.away_team_code
ORDER BY g.kickoff_utc, g.game_id;

-- 5. dim_outcome: each token with its market, game, team and opponent -----
INSERT INTO dim_outcome (token_id, market_id, condition_id, event_id, event_slug, question,
                         outcome_index, outcome_label, game_key, team_key, opponent_team_key,
                         is_home_team, is_winner, settlement_price, market_volume_shares)
SELECT ot.token_id,
       m.market_id,
       m.condition_id,
       m.event_id,
       m.event_slug,
       m.question,
       ot.outcome_index,
       ot.outcome_label,
       dg.game_key,
       t.team_key,
       CASE WHEN ot.team_code = g.home_team_code THEN dg.away_team_key ELSE dg.home_team_key END,
       ot.team_code = g.home_team_code,
       ot.is_winner,
       ot.settlement_price,
       m.volume_shares
FROM silver.outcome_token AS ot
JOIN silver.market   AS m  ON m.market_id = ot.market_id
JOIN silver.game     AS g  ON g.game_id = m.game_id
JOIN dim_game AS dg ON dg.game_id = m.game_id
JOIN dim_team AS t  ON t.team_code = ot.team_code
ORDER BY dg.game_key, ot.outcome_index;

-- 6. dim_wallet: one row per wallet address (no personal fields) ----------
INSERT INTO dim_wallet (proxy_wallet, first_seen_utc)
SELECT proxy_wallet, first_seen_utc
FROM silver.wallet
ORDER BY first_seen_utc, proxy_wallet;

-- 7. fact_trade: every Silver trade with its keys and time before kickoff -
INSERT INTO fact_trade (silver_trade_id, outcome_key, game_key, team_key, wallet_key,
                        trade_date_key, offset_key, traded_at_utc, minutes_before_kickoff,
                        is_pregame, side, size_shares, price, notional_usd)
SELECT t.trade_id,
       o.outcome_key,
       o.game_key,
       o.team_key,
       w.wallet_key,
       CAST(DATE_FORMAT(t.traded_at_utc, '%Y%m%d') AS UNSIGNED),
       CASE WHEN t.traded_at_utc < g.kickoff_utc
             AND TIMESTAMPDIFF(MINUTE, t.traded_at_utc, g.kickoff_utc) < 169 * 60
            THEN FLOOR(TIMESTAMPDIFF(MINUTE, t.traded_at_utc, g.kickoff_utc) / 60)
            ELSE NULL END,
       t.traded_at_utc,
       TIMESTAMPDIFF(MINUTE, t.traded_at_utc, g.kickoff_utc),
       t.traded_at_utc < g.kickoff_utc,
       t.side,
       t.size_shares,
       t.price,
       t.size_shares * t.price
FROM silver.trade AS t
JOIN dim_outcome AS o ON o.token_id = t.token_id
JOIN dim_game    AS g ON g.game_key = o.game_key
JOIN dim_wallet  AS w ON w.proxy_wallet = t.proxy_wallet;

-- 8. fact_price: every Silver price observation with its keys -------------
INSERT INTO fact_price (outcome_key, price_source, observed_at_utc, window_seconds, game_key,
                        team_key, price_date_key, offset_key, minutes_before_kickoff, price)
SELECT o.outcome_key,
       p.price_source,
       p.observed_at_utc,
       p.window_seconds,
       o.game_key,
       o.team_key,
       CAST(DATE_FORMAT(p.observed_at_utc, '%Y%m%d') AS UNSIGNED),
       CASE WHEN p.observed_at_utc < g.kickoff_utc
             AND TIMESTAMPDIFF(MINUTE, p.observed_at_utc, g.kickoff_utc) < 169 * 60
            THEN FLOOR(TIMESTAMPDIFF(MINUTE, p.observed_at_utc, g.kickoff_utc) / 60)
            ELSE NULL END,
       TIMESTAMPDIFF(MINUTE, p.observed_at_utc, g.kickoff_utc),
       p.price
FROM silver.price_observation AS p
JOIN dim_outcome AS o ON o.token_id = p.token_id
JOIN dim_game    AS g ON g.game_key = o.game_key;

-- 9. fact_checkpoint_price (D-017) ----------------------------------------
-- 9a. For each market and checkpoint: the time of the last pregame trade
--     at or before the checkpoint, on either token.
DROP TEMPORARY TABLE IF EXISTS tmp_market_checkpoint;
CREATE TEMPORARY TABLE tmp_market_checkpoint (
    market_id               VARCHAR(20)  NOT NULL,
    checkpoint_label        VARCHAR(5)   NOT NULL,
    minutes_before_kickoff  INT          NOT NULL,
    checkpoint_utc          DATETIME(6)  NOT NULL,
    last_trade_utc          DATETIME(6)  NULL,
    PRIMARY KEY (market_id, checkpoint_label)
);

INSERT INTO tmp_market_checkpoint
SELECT mc.market_id,
       mc.checkpoint_label,
       mc.minutes_before_kickoff,
       mc.checkpoint_utc,
       MAX(ft.traded_at_utc)
FROM (
    SELECT mk.market_id,
           cp.checkpoint_label,
           cp.minutes_before_kickoff,
           DATE_SUB(mk.kickoff_utc, INTERVAL cp.minutes_before_kickoff MINUTE) AS checkpoint_utc
    FROM (
        SELECT DISTINCT o.market_id, g.kickoff_utc
        FROM dim_outcome AS o
        JOIN dim_game AS g ON g.game_key = o.game_key
    ) AS mk
    CROSS JOIN (
        SELECT '24h' AS checkpoint_label, 1440 AS minutes_before_kickoff
        UNION ALL SELECT '12h', 720
        UNION ALL SELECT '6h', 360
        UNION ALL SELECT '3h', 180
        UNION ALL SELECT '1h', 60
        UNION ALL SELECT '15m', 15
        UNION ALL SELECT 'close', 0
    ) AS cp
) AS mc
LEFT JOIN dim_outcome AS o2 ON o2.market_id = mc.market_id
LEFT JOIN fact_trade  AS ft ON ft.outcome_key = o2.outcome_key
                           AND ft.is_pregame = TRUE
                           AND ft.traded_at_utc <= mc.checkpoint_utc
GROUP BY mc.market_id, mc.checkpoint_label, mc.minutes_before_kickoff, mc.checkpoint_utc;

-- 9b. Which trade that was (if several share the timestamp, the latest loaded).
DROP TEMPORARY TABLE IF EXISTS tmp_checkpoint_trade;
CREATE TEMPORARY TABLE tmp_checkpoint_trade (
    market_id         VARCHAR(20)  NOT NULL,
    checkpoint_label  VARCHAR(5)   NOT NULL,
    trade_key         BIGINT       NOT NULL,
    PRIMARY KEY (market_id, checkpoint_label)
);

INSERT INTO tmp_checkpoint_trade
SELECT mc.market_id, mc.checkpoint_label, MAX(ft.trade_key)
FROM tmp_market_checkpoint AS mc
JOIN dim_outcome AS o  ON o.market_id = mc.market_id
JOIN fact_trade  AS ft ON ft.outcome_key = o.outcome_key
                      AND ft.is_pregame = TRUE
                      AND ft.traded_at_utc = mc.last_trade_utc
GROUP BY mc.market_id, mc.checkpoint_label;

-- 9c. One row per token per checkpoint. A trade on the other token of the
--     same market counts as 1 - price (the two sides sum to 1).
INSERT INTO fact_checkpoint_price (outcome_key, checkpoint_label, minutes_before_kickoff, game_key,
                                   team_key, checkpoint_utc, implied_prob, source_trade_utc,
                                   price_age_minutes, is_stale, is_winner, brier_score)
SELECT x.outcome_key,
       x.checkpoint_label,
       x.minutes_before_kickoff,
       x.game_key,
       x.team_key,
       x.checkpoint_utc,
       x.implied_prob,
       x.source_trade_utc,
       x.price_age_minutes,
       x.price_age_minutes > 60,
       x.is_winner,
       CASE WHEN x.implied_prob IS NOT NULL AND x.is_winner IS NOT NULL
            THEN ROUND(POW(x.implied_prob - x.is_winner, 2), 8) END
FROM (
    SELECT o.outcome_key,
           mc.checkpoint_label,
           mc.minutes_before_kickoff,
           o.game_key,
           o.team_key,
           mc.checkpoint_utc,
           CASE WHEN ft.trade_key IS NULL THEN NULL
                WHEN ft.outcome_key = o.outcome_key THEN ft.price
                ELSE 1 - ft.price END AS implied_prob,
           ft.traded_at_utc AS source_trade_utc,
           TIMESTAMPDIFF(MINUTE, ft.traded_at_utc, mc.checkpoint_utc) AS price_age_minutes,
           o.is_winner
    FROM dim_outcome AS o
    JOIN tmp_market_checkpoint AS mc ON mc.market_id = o.market_id
    LEFT JOIN tmp_checkpoint_trade AS ct ON ct.market_id = mc.market_id
                                        AND ct.checkpoint_label = mc.checkpoint_label
    LEFT JOIN fact_trade AS ft ON ft.trade_key = ct.trade_key
) AS x;

DROP TEMPORARY TABLE IF EXISTS tmp_checkpoint_trade;
DROP TEMPORARY TABLE IF EXISTS tmp_market_checkpoint;

-- 10. fact_outcome_result: result and activity per team per game ----------
INSERT INTO fact_outcome_result (outcome_key, game_key, team_key, is_winner, settlement_price,
                                 trades_total, trades_pregame, volume_usd_total, volume_usd_pregame,
                                 unique_wallets_pregame, first_trade_utc, last_pregame_trade_utc)
SELECT o.outcome_key,
       o.game_key,
       o.team_key,
       o.is_winner,
       o.settlement_price,
       COALESCE(a.trades_total, 0),
       COALESCE(a.trades_pregame, 0),
       COALESCE(a.volume_usd_total, 0),
       COALESCE(a.volume_usd_pregame, 0),
       COALESCE(a.unique_wallets_pregame, 0),
       a.first_trade_utc,
       a.last_pregame_trade_utc
FROM dim_outcome AS o
LEFT JOIN (
    SELECT outcome_key,
           COUNT(*)                                                      AS trades_total,
           SUM(is_pregame)                                               AS trades_pregame,
           SUM(notional_usd)                                             AS volume_usd_total,
           SUM(CASE WHEN is_pregame THEN notional_usd ELSE 0 END)        AS volume_usd_pregame,
           COUNT(DISTINCT CASE WHEN is_pregame THEN wallet_key END)      AS unique_wallets_pregame,
           MIN(traded_at_utc)                                            AS first_trade_utc,
           MAX(CASE WHEN is_pregame THEN traded_at_utc END)              AS last_pregame_trade_utc
    FROM fact_trade
    GROUP BY outcome_key
) AS a ON a.outcome_key = o.outcome_key;

-- 11. agg_wallet_game: one row per wallet per game (Neo4j source) ---------
INSERT INTO agg_wallet_game (wallet_key, game_key, trades, volume_usd, tokens_traded,
                             first_trade_utc, last_trade_utc)
SELECT wallet_key,
       game_key,
       COUNT(*),
       SUM(notional_usd),
       COUNT(DISTINCT outcome_key),
       MIN(traded_at_utc),
       MAX(traded_at_utc)
FROM fact_trade
GROUP BY wallet_key, game_key;
