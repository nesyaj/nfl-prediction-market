-- =====================================================================
-- GOLD LAYER: star schema (MySQL 8.0+, InnoDB)
-- Status: DRAFT v0.1 for team review (not yet locked)
-- Built FROM silver (docs/data_model/README.md). Never loaded from bronze.
-- Conventions: surrogate integer keys in gold (D-013); all timestamps are
-- DATETIME(6) in UTC ending in _utc; Polymarket IDs stored as text.
-- Run order: dimensions first, then facts (facts reference dimensions).
-- =====================================================================

-- ------------------------- DIMENSIONS -------------------------------

-- Grain: one NFL team. Role-playing dimension (D-005): used as home team,
-- away team, and the team backed by an outcome token.
CREATE TABLE IF NOT EXISTS dim_team (
    team_key      INT          NOT NULL AUTO_INCREMENT,
    team_code     VARCHAR(3)   NOT NULL,          -- silver team.team_code (KC, PHI)
    team_name     VARCHAR(50)  NOT NULL,
    nickname      VARCHAR(30)  NOT NULL,
    conference    CHAR(3)      NOT NULL,          -- AFC / NFC
    division      VARCHAR(10)  NOT NULL,
    PRIMARY KEY (team_key),
    UNIQUE KEY uq_dim_team_code (team_code)
) ENGINE = InnoDB;

-- Grain: one calendar day.
CREATE TABLE IF NOT EXISTS dim_date (
    date_key      INT          NOT NULL,          -- YYYYMMDD, e.g. 20250904
    full_date     DATE         NOT NULL,
    day_of_week   VARCHAR(9)   NOT NULL,
    month_num     TINYINT      NOT NULL,
    year_num      SMALLINT     NOT NULL,
    PRIMARY KEY (date_key),
    UNIQUE KEY uq_dim_date_full (full_date)
) ENGINE = InnoDB;

-- Grain: one NFL game (NFLverse is the source of truth, D-004).
CREATE TABLE IF NOT EXISTS dim_game (
    game_key        INT          NOT NULL AUTO_INCREMENT,
    game_id         VARCHAR(20)  NOT NULL,        -- NFLverse id, e.g. 2025_01_DAL_PHI
    season          SMALLINT     NOT NULL,
    game_type       VARCHAR(3)   NOT NULL,        -- REG, WC, DIV, CON, SB
    week            TINYINT      NOT NULL,
    game_date_key   INT          NOT NULL,        -- US Eastern game date
    kickoff_utc     DATETIME(6)  NOT NULL,        -- canonical kickoff (D-014)
    home_team_key   INT          NOT NULL,
    away_team_key   INT          NOT NULL,
    home_score      SMALLINT     NULL,
    away_score      SMALLINT     NULL,
    overtime        BOOLEAN      NULL,
    home_moneyline  SMALLINT     NULL,            -- sportsbook odds (D-016)
    away_moneyline  SMALLINT     NULL,
    PRIMARY KEY (game_key),
    UNIQUE KEY uq_dim_game_id (game_id),
    CONSTRAINT ck_dim_game_teams CHECK (home_team_key <> away_team_key),
    CONSTRAINT fk_dim_game_date FOREIGN KEY (game_date_key) REFERENCES dim_date (date_key),
    CONSTRAINT fk_dim_game_home FOREIGN KEY (home_team_key) REFERENCES dim_team (team_key),
    CONSTRAINT fk_dim_game_away FOREIGN KEY (away_team_key) REFERENCES dim_team (team_key)
) ENGINE = InnoDB;

-- Grain: one outcome token (one team's side of one moneyline market).
-- Market and event fields are denormalized in, so queries need fewer joins.
CREATE TABLE IF NOT EXISTS dim_outcome (
    outcome_key       INT           NOT NULL AUTO_INCREMENT,
    token_id          VARCHAR(80)   NOT NULL,     -- CLOB token id, stored as text
    market_id         VARCHAR(20)   NOT NULL,
    condition_id      VARCHAR(66)   NOT NULL,
    event_id          VARCHAR(20)   NOT NULL,
    question          VARCHAR(500)  NOT NULL,
    outcome_index     TINYINT       NOT NULL,     -- 0 or 1
    outcome_label     VARCHAR(100)  NOT NULL,     -- e.g. "Cowboys"
    team_key          INT           NULL,         -- team backed; NULL if unmapped
    game_key          INT           NULL,         -- NULL if event not matched to a game
    is_home_team      BOOLEAN       NULL,
    is_winner         BOOLEAN       NULL,         -- NULL until settled; NULL for ties
    settlement_price  DECIMAL(7,6)  NULL,
    PRIMARY KEY (outcome_key),
    UNIQUE KEY uq_dim_outcome_token (token_id),
    UNIQUE KEY uq_dim_outcome_market_idx (market_id, outcome_index),
    CONSTRAINT fk_dim_outcome_team FOREIGN KEY (team_key) REFERENCES dim_team (team_key),
    CONSTRAINT fk_dim_outcome_game FOREIGN KEY (game_key) REFERENCES dim_game (game_key)
) ENGINE = InnoDB;

-- Grain: one Polymarket proxy wallet. No personal fields (PII decision).
CREATE TABLE IF NOT EXISTS dim_wallet (
    wallet_key      INT          NOT NULL AUTO_INCREMENT,
    proxy_wallet    VARCHAR(42)  NOT NULL,        -- 0x address, lowercased
    first_seen_utc  DATETIME(6)  NOT NULL,
    PRIMARY KEY (wallet_key),
    UNIQUE KEY uq_dim_wallet_address (proxy_wallet)
) ENGINE = InnoDB;

-- Grain: one whole hour before kickoff (0 = final hour before kickoff).
-- Lets queries slice by time before kickoff (D-002).
CREATE TABLE IF NOT EXISTS dim_kickoff_offset (
    offset_key      SMALLINT     NOT NULL,        -- whole hours before kickoff, 0..168
    bucket_label    VARCHAR(20)  NOT NULL,        -- e.g. '0-1h', '1-3h', '3-6h', '6-12h', '12-24h', '24-48h', '48h+'
    is_checkpoint   BOOLEAN      NOT NULL,        -- TRUE at 1, 3, 6, 12, 24 hours (D-017)
    PRIMARY KEY (offset_key),
    CONSTRAINT ck_dim_offset_range CHECK (offset_key BETWEEN 0 AND 168)
) ENGINE = InnoDB;

-- ---------------------------- FACTS ---------------------------------

-- Grain: one trade fill (taker fills only, D-020).
CREATE TABLE IF NOT EXISTS fact_trade (
    trade_key               BIGINT         NOT NULL AUTO_INCREMENT,
    outcome_key             INT            NOT NULL,
    game_key                INT            NOT NULL,
    wallet_key              INT            NOT NULL,
    date_key                INT            NOT NULL,   -- UTC date of the trade
    offset_key              SMALLINT       NULL,       -- NULL if after kickoff or > 168h before
    traded_at_utc           DATETIME(6)    NOT NULL,
    side                    VARCHAR(4)     NOT NULL,   -- BUY / SELL
    size_shares             DECIMAL(20,6)  NOT NULL,
    price                   DECIMAL(7,6)   NOT NULL,
    notional_usd            DECIMAL(20,6)  NOT NULL,   -- size_shares * price
    minutes_before_kickoff  INT            NULL,       -- negative = after kickoff
    transaction_hash        VARCHAR(66)    NULL,
    PRIMARY KEY (trade_key),
    CONSTRAINT ck_fact_trade_price CHECK (price BETWEEN 0 AND 1),
    CONSTRAINT ck_fact_trade_size CHECK (size_shares > 0),
    CONSTRAINT fk_fact_trade_outcome FOREIGN KEY (outcome_key) REFERENCES dim_outcome (outcome_key),
    CONSTRAINT fk_fact_trade_game    FOREIGN KEY (game_key)    REFERENCES dim_game (game_key),
    CONSTRAINT fk_fact_trade_wallet  FOREIGN KEY (wallet_key)  REFERENCES dim_wallet (wallet_key),
    CONSTRAINT fk_fact_trade_date    FOREIGN KEY (date_key)    REFERENCES dim_date (date_key),
    CONSTRAINT fk_fact_trade_offset  FOREIGN KEY (offset_key)  REFERENCES dim_kickoff_offset (offset_key)
) ENGINE = InnoDB;

-- Grain: one price value for one token, from one source, for one time window
-- (mirrors silver price_observation).
CREATE TABLE IF NOT EXISTS fact_price (
    outcome_key      INT           NOT NULL,
    price_source     VARCHAR(30)   NOT NULL,      -- data_api_v2_prices / clob_prices_history
    observed_at_utc  DATETIME(6)   NOT NULL,
    window_seconds   INT           NOT NULL,
    game_key         INT           NOT NULL,
    date_key         INT           NOT NULL,
    offset_key       SMALLINT      NULL,
    price            DECIMAL(7,6)  NOT NULL,
    PRIMARY KEY (outcome_key, price_source, observed_at_utc, window_seconds),
    CONSTRAINT ck_fact_price_range CHECK (price BETWEEN 0 AND 1),
    CONSTRAINT fk_fact_price_outcome FOREIGN KEY (outcome_key) REFERENCES dim_outcome (outcome_key),
    CONSTRAINT fk_fact_price_game    FOREIGN KEY (game_key)    REFERENCES dim_game (game_key),
    CONSTRAINT fk_fact_price_date    FOREIGN KEY (date_key)    REFERENCES dim_date (date_key),
    CONSTRAINT fk_fact_price_offset  FOREIGN KEY (offset_key)  REFERENCES dim_kickoff_offset (offset_key)
) ENGINE = InnoDB;

-- Grain: one team's outcome in one game (2 rows per matched game).
-- Checkpoint prices = last pregame trade at or before each checkpoint (D-017).
CREATE TABLE IF NOT EXISTS fact_outcome_result (
    outcome_key     INT            NOT NULL,
    game_key        INT            NOT NULL,
    team_key        INT            NULL,
    is_winner       BOOLEAN        NULL,
    price_24h       DECIMAL(7,6)   NULL,
    price_12h       DECIMAL(7,6)   NULL,
    price_6h        DECIMAL(7,6)   NULL,
    price_3h        DECIMAL(7,6)   NULL,
    price_1h        DECIMAL(7,6)   NULL,
    price_15m       DECIMAL(7,6)   NULL,
    price_close     DECIMAL(7,6)   NULL,
    brier_24h       DECIMAL(9,8)   NULL,          -- (price_24h - is_winner)^2
    brier_1h        DECIMAL(9,8)   NULL,          -- (price_1h - is_winner)^2
    trades_count    INT            NULL,
    volume_usd      DECIMAL(20,6)  NULL,
    unique_wallets  INT            NULL,
    PRIMARY KEY (outcome_key),
    CONSTRAINT fk_fact_result_outcome FOREIGN KEY (outcome_key) REFERENCES dim_outcome (outcome_key),
    CONSTRAINT fk_fact_result_game    FOREIGN KEY (game_key)    REFERENCES dim_game (game_key),
    CONSTRAINT fk_fact_result_team    FOREIGN KEY (team_key)    REFERENCES dim_team (team_key)
) ENGINE = InnoDB;
