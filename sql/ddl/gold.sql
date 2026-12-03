-- =====================================================================
-- GOLD LAYER: star schema (MySQL 8.0+, InnoDB)                 v0.2 draft
--
-- Built ONLY from the seven Silver tables in pipeline/silver/tables.py:
--   team, game, market, outcome_token, price_observation, wallet, trade
-- Lives in its own schema, `gold`, next to the Silver schema
-- (`silver`) on the same RDS server.
--
-- Conventions
--   * Surrogate integer keys in Gold, source keys kept as columns (D-013).
--   * All timestamps are DATETIME(6) in UTC and end in _utc.
--   * Polymarket IDs (token, condition, wallet) are text, never numbers.
--   * Gold is fully rebuilt from Silver by sql/gold/build_gold.sql, so it
--     can always be dropped and recreated.
--   * Grain ("one row = ...") is written above every table.
-- Run order: dimensions first, then facts (facts point at dimensions).
-- =====================================================================

CREATE DATABASE IF NOT EXISTS gold;
USE gold;

-- ------------------------------ DIMENSIONS ------------------------------

-- Grain: one NFL franchise.
-- Role-playing dimension (D-005): the same row is used as home team,
-- away team, game winner, and the team an outcome token backs.
CREATE TABLE IF NOT EXISTS dim_team (
    team_key      SMALLINT     NOT NULL AUTO_INCREMENT,
    team_code     VARCHAR(3)   NOT NULL,           -- silver team.team_code (KC, LA, LV)
    team_name     VARCHAR(50)  NOT NULL,           -- "Kansas City Chiefs"
    nickname      VARCHAR(30)  NOT NULL,           -- "Chiefs"
    conference    VARCHAR(3)   NOT NULL,           -- AFC / NFC
    division      VARCHAR(10)  NOT NULL,           -- "AFC West"
    PRIMARY KEY (team_key),
    UNIQUE KEY uq_dim_team_code (team_code)
) ENGINE = InnoDB;

-- Grain: one calendar day (covers every game date, trade date and price date).
CREATE TABLE IF NOT EXISTS dim_date (
    date_key      INT          NOT NULL,           -- YYYYMMDD, e.g. 20250904
    full_date     DATE         NOT NULL,
    year_num      SMALLINT     NOT NULL,
    month_num     TINYINT      NOT NULL,
    month_name    VARCHAR(9)   NOT NULL,
    day_of_month  TINYINT      NOT NULL,
    day_of_week   VARCHAR(9)   NOT NULL,           -- "Sunday"
    is_weekend    BOOLEAN      NOT NULL,
    PRIMARY KEY (date_key),
    UNIQUE KEY uq_dim_date_full_date (full_date)
) ENGINE = InnoDB;

-- Grain: one NFL game (NFLverse is the source of truth, D-004).
CREATE TABLE IF NOT EXISTS dim_game (
    game_key         INT          NOT NULL AUTO_INCREMENT,
    game_id          VARCHAR(20)  NOT NULL,        -- NFLverse id, e.g. 2025_01_DAL_PHI
    season           SMALLINT     NOT NULL,
    game_type        VARCHAR(3)   NOT NULL,        -- REG, WC, DIV, CON, SB
    is_playoff       BOOLEAN      NOT NULL,
    week             SMALLINT     NOT NULL,
    game_date_key    INT          NOT NULL,        -- US Eastern game date (game_date_local)
    kickoff_utc      DATETIME(6)  NOT NULL,        -- canonical kickoff (D-014)
    home_team_key    SMALLINT     NOT NULL,
    away_team_key    SMALLINT     NOT NULL,
    winner_team_key  SMALLINT     NULL,            -- NULL until played, and for ties
    home_score       SMALLINT     NULL,
    away_score       SMALLINT     NULL,
    overtime         BOOLEAN      NULL,
    home_moneyline   SMALLINT     NULL,            -- sportsbook American odds (D-016)
    away_moneyline   SMALLINT     NULL,
    PRIMARY KEY (game_key),
    UNIQUE KEY uq_dim_game_game_id (game_id),
    KEY ix_dim_game_season_week (season, week),
    CONSTRAINT fk_dim_game_date   FOREIGN KEY (game_date_key)   REFERENCES dim_date (date_key),
    CONSTRAINT fk_dim_game_home   FOREIGN KEY (home_team_key)   REFERENCES dim_team (team_key),
    CONSTRAINT fk_dim_game_away   FOREIGN KEY (away_team_key)   REFERENCES dim_team (team_key),
    CONSTRAINT fk_dim_game_winner FOREIGN KEY (winner_team_key) REFERENCES dim_team (team_key)
) ENGINE = InnoDB;

-- Grain: one outcome token = one team's side of one moneyline market.
-- Market and event fields are copied in (denormalized) so dashboard
-- queries need one join instead of three.
CREATE TABLE IF NOT EXISTS dim_outcome (
    outcome_key         INT            NOT NULL AUTO_INCREMENT,
    token_id            VARCHAR(80)    NOT NULL,   -- CLOB token id, text
    market_id           VARCHAR(20)    NOT NULL,
    condition_id        VARCHAR(66)    NOT NULL,
    event_id            VARCHAR(20)    NOT NULL,
    event_slug          VARCHAR(255)   NOT NULL,
    question            VARCHAR(500)   NOT NULL,
    outcome_index       SMALLINT       NOT NULL,   -- 0 or 1
    outcome_label       VARCHAR(100)   NOT NULL,   -- "Cowboys"
    game_key            INT            NOT NULL,
    team_key            SMALLINT       NOT NULL,   -- team this token backs
    opponent_team_key   SMALLINT       NOT NULL,
    is_home_team        BOOLEAN        NOT NULL,
    is_winner           BOOLEAN        NULL,       -- NULL until settled; FALSE for both teams in a tie
    settlement_price    DECIMAL(7,6)   NULL,
    market_volume_shares DECIMAL(20,6) NULL,
    PRIMARY KEY (outcome_key),
    UNIQUE KEY uq_dim_outcome_token_id (token_id),
    UNIQUE KEY uq_dim_outcome_market_index (market_id, outcome_index),
    KEY ix_dim_outcome_game (game_key),
    CONSTRAINT fk_dim_outcome_game     FOREIGN KEY (game_key)          REFERENCES dim_game (game_key),
    CONSTRAINT fk_dim_outcome_team     FOREIGN KEY (team_key)          REFERENCES dim_team (team_key),
    CONSTRAINT fk_dim_outcome_opponent FOREIGN KEY (opponent_team_key) REFERENCES dim_team (team_key)
) ENGINE = InnoDB;

-- Grain: one Polymarket proxy wallet.
-- Pseudonym is left in Silver; Gold keeps only the address (PII decision).
CREATE TABLE IF NOT EXISTS dim_wallet (
    wallet_key      INT          NOT NULL AUTO_INCREMENT,
    proxy_wallet    VARCHAR(42)  NOT NULL,
    first_seen_utc  DATETIME(6)  NOT NULL,
    PRIMARY KEY (wallet_key),
    UNIQUE KEY uq_dim_wallet_proxy_wallet (proxy_wallet)
) ENGINE = InnoDB;

-- Grain: one whole hour before kickoff, 0 to 168 (7 days).
-- offset_key 0 = the final hour before kickoff. Lets the dashboard slice
-- trades and prices by time before kickoff (D-002).
CREATE TABLE IF NOT EXISTS dim_kickoff_offset (
    offset_key      SMALLINT     NOT NULL,          -- whole hours before kickoff
    bucket_label    VARCHAR(10)  NOT NULL,          -- 0-1h, 1-3h, 3-6h, 6-12h, 12-24h, 24-48h, 48h+
    bucket_order    TINYINT      NOT NULL,          -- sorts the buckets, 1 = closest to kickoff
    PRIMARY KEY (offset_key)
) ENGINE = InnoDB;

-- -------------------------------- FACTS ---------------------------------

-- Grain: one trade fill (taker fills only, D-020). Answers Q3 and feeds Q4.
CREATE TABLE IF NOT EXISTS fact_trade (
    trade_key               BIGINT         NOT NULL AUTO_INCREMENT,
    silver_trade_id         BIGINT         NOT NULL,   -- trade.trade_id, for tracing
    outcome_key             INT            NOT NULL,
    game_key                INT            NOT NULL,
    team_key                SMALLINT       NOT NULL,   -- team the traded token backs
    wallet_key              INT            NOT NULL,
    trade_date_key          INT            NOT NULL,   -- UTC date of the trade
    offset_key              SMALLINT       NULL,       -- NULL if after kickoff or > 168h before
    traded_at_utc           DATETIME(6)    NOT NULL,
    minutes_before_kickoff  INT            NOT NULL,   -- negative = after kickoff
    is_pregame              BOOLEAN        NOT NULL,
    side                    VARCHAR(4)     NOT NULL,   -- BUY / SELL (taker's view)
    size_shares             DECIMAL(20,6)  NOT NULL,
    price                   DECIMAL(7,6)   NOT NULL,
    notional_usd            DECIMAL(20,6)  NOT NULL,   -- size_shares * price
    PRIMARY KEY (trade_key),
    UNIQUE KEY uq_fact_trade_silver_id (silver_trade_id),
    KEY ix_fact_trade_game_offset (game_key, offset_key),
    KEY ix_fact_trade_wallet (wallet_key),
    KEY ix_fact_trade_game_wallet_notional (game_key, wallet_key, notional_usd),
    KEY ix_fact_trade_outcome_time (outcome_key, traded_at_utc),
    CONSTRAINT fk_fact_trade_outcome FOREIGN KEY (outcome_key)    REFERENCES dim_outcome (outcome_key),
    CONSTRAINT fk_fact_trade_game    FOREIGN KEY (game_key)       REFERENCES dim_game (game_key),
    CONSTRAINT fk_fact_trade_team    FOREIGN KEY (team_key)       REFERENCES dim_team (team_key),
    CONSTRAINT fk_fact_trade_wallet  FOREIGN KEY (wallet_key)     REFERENCES dim_wallet (wallet_key),
    CONSTRAINT fk_fact_trade_date    FOREIGN KEY (trade_date_key) REFERENCES dim_date (date_key),
    CONSTRAINT fk_fact_trade_offset  FOREIGN KEY (offset_key)     REFERENCES dim_kickoff_offset (offset_key)
) ENGINE = InnoDB;

-- Grain: one price value for one token, from one source, for one time window
-- (same grain as silver price_observation). Answers Q2 (price path charts).
CREATE TABLE IF NOT EXISTS fact_price (
    outcome_key             INT            NOT NULL,
    price_source            VARCHAR(30)    NOT NULL,   -- history_long / history_fine
    observed_at_utc         DATETIME(6)    NOT NULL,
    window_seconds          INT            NOT NULL,
    game_key                INT            NOT NULL,
    team_key                SMALLINT       NOT NULL,
    price_date_key          INT            NOT NULL,
    offset_key              SMALLINT       NULL,
    minutes_before_kickoff  INT            NOT NULL,
    price                   DECIMAL(7,6)   NOT NULL,
    PRIMARY KEY (outcome_key, price_source, observed_at_utc, window_seconds),
    KEY ix_fact_price_game_offset (game_key, offset_key),
    CONSTRAINT fk_fact_price_outcome FOREIGN KEY (outcome_key)    REFERENCES dim_outcome (outcome_key),
    CONSTRAINT fk_fact_price_game    FOREIGN KEY (game_key)       REFERENCES dim_game (game_key),
    CONSTRAINT fk_fact_price_team    FOREIGN KEY (team_key)       REFERENCES dim_team (team_key),
    CONSTRAINT fk_fact_price_date    FOREIGN KEY (price_date_key) REFERENCES dim_date (date_key),
    CONSTRAINT fk_fact_price_offset  FOREIGN KEY (offset_key)     REFERENCES dim_kickoff_offset (offset_key)
) ENGINE = InnoDB;

-- Grain: one outcome token at one checkpoint before kickoff.
-- Checkpoints: 24h, 12h, 6h, 3h, 1h, 15m, close (= kickoff) (D-017).
-- Price = the last pregame trade in the market at or before the checkpoint,
-- on either token; a trade on the other token counts as 1 - price.
-- Answers Q1 (calibration) and Q2 (information arrival).
CREATE TABLE IF NOT EXISTS fact_checkpoint_price (
    outcome_key             INT            NOT NULL,
    checkpoint_label        VARCHAR(5)     NOT NULL,   -- 24h, 12h, 6h, 3h, 1h, 15m, close
    minutes_before_kickoff  INT            NOT NULL,   -- 1440, 720, 360, 180, 60, 15, 0
    game_key                INT            NOT NULL,
    team_key                SMALLINT       NOT NULL,
    checkpoint_utc          DATETIME(6)    NOT NULL,
    implied_prob            DECIMAL(7,6)   NULL,       -- NULL if no trade before the checkpoint
    source_trade_utc        DATETIME(6)    NULL,
    price_age_minutes       INT            NULL,       -- how old that trade is at the checkpoint
    is_stale                BOOLEAN        NULL,       -- TRUE if older than 60 minutes
    is_winner               BOOLEAN        NULL,
    brier_score             DECIMAL(9,8)   NULL,       -- (implied_prob - is_winner)^2
    PRIMARY KEY (outcome_key, checkpoint_label),
    KEY ix_fact_checkpoint_game (game_key),
    CONSTRAINT fk_fact_checkpoint_outcome FOREIGN KEY (outcome_key) REFERENCES dim_outcome (outcome_key),
    CONSTRAINT fk_fact_checkpoint_game    FOREIGN KEY (game_key)    REFERENCES dim_game (game_key),
    CONSTRAINT fk_fact_checkpoint_team    FOREIGN KEY (team_key)    REFERENCES dim_team (team_key)
) ENGINE = InnoDB;

-- Grain: one outcome token (one team in one game): its result and activity.
-- Answers Q1 (who won) and Q3 (volume, trades, wallets per game and team).
CREATE TABLE IF NOT EXISTS fact_outcome_result (
    outcome_key             INT            NOT NULL,
    game_key                INT            NOT NULL,
    team_key                SMALLINT       NOT NULL,
    is_winner               BOOLEAN        NULL,
    settlement_price        DECIMAL(7,6)   NULL,
    trades_total            INT            NOT NULL,
    trades_pregame          INT            NOT NULL,
    volume_usd_total        DECIMAL(20,6)  NOT NULL,
    volume_usd_pregame      DECIMAL(20,6)  NOT NULL,
    unique_wallets_pregame  INT            NOT NULL,
    first_trade_utc         DATETIME(6)    NULL,
    last_pregame_trade_utc  DATETIME(6)    NULL,
    PRIMARY KEY (outcome_key),
    KEY ix_fact_result_game (game_key),
    CONSTRAINT fk_fact_result_outcome FOREIGN KEY (outcome_key) REFERENCES dim_outcome (outcome_key),
    CONSTRAINT fk_fact_result_game    FOREIGN KEY (game_key)    REFERENCES dim_game (game_key),
    CONSTRAINT fk_fact_result_team    FOREIGN KEY (team_key)    REFERENCES dim_team (team_key)
) ENGINE = InnoDB;

-- Grain: one wallet in one game's moneyline market (both tokens together).
-- Summary for Q4 and the source for the Neo4j wallet graph.
CREATE TABLE IF NOT EXISTS agg_wallet_game (
    wallet_key        INT            NOT NULL,
    game_key          INT            NOT NULL,
    trades            INT            NOT NULL,
    volume_usd        DECIMAL(20,6)  NOT NULL,
    tokens_traded     TINYINT        NOT NULL,         -- 1 = one side, 2 = both sides
    first_trade_utc   DATETIME(6)    NOT NULL,
    last_trade_utc    DATETIME(6)    NOT NULL,
    PRIMARY KEY (wallet_key, game_key),
    KEY ix_agg_wallet_game_game (game_key),
    CONSTRAINT fk_agg_wallet_game_wallet FOREIGN KEY (wallet_key) REFERENCES dim_wallet (wallet_key),
    CONSTRAINT fk_agg_wallet_game_game   FOREIGN KEY (game_key)   REFERENCES dim_game (game_key)
) ENGINE = InnoDB;
