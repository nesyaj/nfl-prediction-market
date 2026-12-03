-- Analytical SQL: four business questions, MySQL 8.0.18+.
-- Run this whole file in MySQL Workbench against the existing Gold build.
-- Read-only analysis; settings below affect this connection only.
USE gold;
SET @season = 2025;

-- Q1. When home teams are priced at p%, do they win p% of the time?
-- Grain: one probability bin at 1h before kickoff. One home outcome per game
-- avoids counting both complementary sides. Exclude ties, unplayed games,
-- unresolved outcomes, missing prices, and prices older than 60 minutes.
WITH eligible AS (
    SELECT c.implied_prob, o.is_winner,
           LEAST(9, FLOOR(c.implied_prob * 10)) AS probability_bin
    FROM fact_checkpoint_price c
    JOIN dim_outcome o ON o.outcome_key = c.outcome_key
    JOIN dim_game g ON g.game_key = c.game_key
    WHERE g.season = @season AND o.is_home_team = 1
      AND g.home_score IS NOT NULL AND g.away_score IS NOT NULL
      AND g.home_score <> g.away_score AND o.is_winner IS NOT NULL
      AND o.settlement_price IN (0, 1)
      AND c.checkpoint_label = '1h' AND c.implied_prob BETWEEN 0 AND 1
      AND c.price_age_minutes BETWEEN 0 AND 60
)
SELECT probability_bin * 10 AS bin_start_pct, COUNT(*) AS games,
       AVG(implied_prob) AS mean_probability, AVG(is_winner) AS win_rate,
       AVG(is_winner) - AVG(implied_prob) AS calibration_gap
FROM eligible
GROUP BY probability_bin ORDER BY probability_bin;

-- Q2. Do prices become more accurate from 24h to 1h before kickoff?
-- Grain: one checkpoint. Identical game cohort at both checkpoints, using
-- home outcomes and the same resolved/non-tied filters as Q1. Lower Brier
-- score is better forecast accuracy; this alone does not establish calibration.
WITH eligible AS (
    SELECT c.game_key, c.checkpoint_label, c.implied_prob, o.is_winner
    FROM fact_checkpoint_price c
    JOIN dim_outcome o ON o.outcome_key = c.outcome_key
    JOIN dim_game g ON g.game_key = c.game_key
    WHERE g.season = @season AND o.is_home_team = 1
      AND g.home_score IS NOT NULL AND g.away_score IS NOT NULL
      AND g.home_score <> g.away_score AND o.is_winner IS NOT NULL
      AND o.settlement_price IN (0, 1)
      AND c.checkpoint_label IN ('24h', '1h')
      AND c.implied_prob BETWEEN 0 AND 1
      AND c.price_age_minutes BETWEEN 0 AND 60
), paired AS (
    SELECT game_key FROM eligible GROUP BY game_key HAVING COUNT(*) = 2
)
SELECT e.checkpoint_label, COUNT(*) AS games,
       AVG(POWER(e.implied_prob - e.is_winner, 2)) AS mean_brier_score,
       AVG(e.implied_prob) AS mean_probability, AVG(e.is_winner) AS win_rate
FROM eligible e JOIN paired p ON p.game_key = e.game_key
GROUP BY e.checkpoint_label
ORDER BY FIELD(e.checkpoint_label, '24h', '1h');

-- Q3. Which games attract the most trading volume, trades, and unique wallets?
-- Grain: one game; all available trades, pregame and after kickoff together.
-- agg_wallet_game has exactly one row per wallet/game across BOTH tokens.
-- COUNT(*) here counts wallets once, unlike summing token-level wallet counts.
SELECT g.game_id, g.week, SUM(a.volume_usd) AS volume_usd,
       SUM(a.trades) AS trades, COUNT(*) AS unique_wallets
FROM agg_wallet_game a JOIN dim_game g ON g.game_key = a.game_key
WHERE g.season = @season
GROUP BY g.game_key, g.game_id, g.week
ORDER BY volume_usd DESC, g.game_id;

-- Q4. Which wallets repeatedly trade the same games as a selected wallet?
-- Default: the season's broadest-participation wallet, ties by wallet_key.
-- Replace @wallet_key with a chosen dim_wallet.wallet_key to explore another.
-- Grain: one other wallet; at least three shared games, either side/direction,
-- all trade times. Co-participation does not establish coordination or identity.
SET @wallet_key = (
    SELECT a.wallet_key FROM agg_wallet_game a
    JOIN dim_game g ON g.game_key = a.game_key
    WHERE g.season = @season
    GROUP BY a.wallet_key ORDER BY COUNT(*) DESC, a.wallet_key LIMIT 1
);
SELECT w.proxy_wallet, COUNT(*) AS shared_games
FROM agg_wallet_game mine
JOIN agg_wallet_game other ON other.game_key = mine.game_key
JOIN dim_game g ON g.game_key = mine.game_key
JOIN dim_wallet w ON w.wallet_key = other.wallet_key
WHERE mine.wallet_key = @wallet_key AND other.wallet_key <> @wallet_key
  AND g.season = @season
GROUP BY w.wallet_key, w.proxy_wallet
HAVING COUNT(*) >= 3
ORDER BY shared_games DESC, w.proxy_wallet;
