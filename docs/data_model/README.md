# Data model

This page preserves the **Silver v1.1 design from 2026-11-03** and is not the current physical schema. The implemented Silver model has seven tables defined in `pipeline/silver/tables.py`; it differs from the original entity and operations tables below. Gold v0.2 is implemented in `sql/ddl/gold.sql` and `sql/gold/build_gold.sql`. See [the implementation review](../reviews/silver_gold_v0.2_review.md) and [graph model](graph.md).

## Conventions

- Target: MySQL 8.0.18+, InnoDB, utf8mb4. Session `time_zone = '+00:00'`.
- All timestamps are `DATETIME(6)` in UTC and end in `_utc`.
- A foreign key column has the **same name** as the primary key it references (`game_id` everywhere, `team_code` everywhere).
- Silver uses natural source keys where the source provides a stable one. Gold will use surrogate integer keys (O-2).
- Polymarket IDs (token, condition, wallet, tx hash) are stored as `VARCHAR`, never numbers.
- Every data table carries `run_id` VARCHAR(64) NOT NULL (FK to `pipeline_run`) and `loaded_at_utc` DATETIME(6) NOT NULL, even where the column lists below omit them. Loaders set both on every insert and update.
- `NULL` means unknown or not yet true. Missing data is never filled with zeros.

## Entities and grain

| # | Table | One row = | Primary key | Source |
|---|---|---|---|---|
| 1 | `team` | one NFL franchise code | `team_code` | Seed file `config/seeds/teams.csv` |
| 2 | `team_alias` | one name a source uses for a team | `alias_id` | Built from `config/seeds/teams.csv` + `team_aliases_extra.csv`; add new labels there |
| 3 | `game` | one NFL game | `game_id` (NFLverse ID, e.g. `2025_01_DAL_PHI`) | NFLverse schedules |
| 4 | `pm_event` | one Polymarket event listing | `event_id` | Gamma `/events` |
| 5 | `market` | one Polymarket market (moneyline only in MVP) | `market_id` | Gamma (embedded in event) |
| 6 | `outcome_token` | one outcome side of a market | `token_id` | Gamma `clobTokenIds` + `outcomes` |
| 7 | `price_observation` | one price value for one token, from one source, for one time window | (`token_id`, `price_source`, `observed_at_utc`, `window_seconds`) | Data API v2 / CLOB |
| 8 | `wallet` | one Polymarket proxy wallet | `proxy_wallet` | Trades |
| 9 | `trade` | one trade fill as reported by the source | `trade_id` (surrogate) | Data API v2 `/trades` |
| ops | `pipeline_run` | one execution of one pipeline step | `run_id` | Pipeline |
| ops | `rejection_log` | one record rejected by one rule in one run | `rejection_id` | Pipeline |

## Relationships

| Parent | Child | Cardinality | Note |
|---|---|---|---|
| team | game | 1 to many, twice | `home_team_code`, `away_team_code` (role-playing) |
| team | team_alias | 1 to many | |
| team | outcome_token | 1 to many | Team backed by the token. NULL until the alias maps. |
| game | pm_event | 1 to 0..many | `pm_event.game_id` nullable; unmatched listings kept and flagged |
| pm_event | market | 1 to many | MVP keeps moneyline only |
| market | outcome_token | 1 to 2 | `UNIQUE(market_id, outcome_index)` |
| outcome_token | price_observation | 1 to many | |
| outcome_token | trade | 1 to many | |
| wallet | trade | 1 to many | |
| pipeline_run | every data table, rejection_log | 1 to many | Lineage |

## Columns

### team
| Column | Type | Null | Note |
|---|---|---|---|
| team_code | VARCHAR(3) | N | PK. NFLverse code (KC, LA, LV) |
| team_name | VARCHAR(50) | N | "Kansas City Chiefs" |
| nickname | VARCHAR(30) | N | "Chiefs" |
| conference | CHAR(3) | N | AFC / NFC |
| division | VARCHAR(10) | N | "AFC West" |

### team_alias
| Column | Type | Null | Note |
|---|---|---|---|
| alias_id | INT AUTO_INCREMENT | N | PK |
| source | VARCHAR(30) | N | `polymarket_gamma` |
| alias_raw | VARCHAR(100) | N | Exactly as supplied ("Seattle", "Seahawks") |
| alias_normalized | VARCHAR(100) | N | Lowercase, trimmed, single spaces |
| team_code | VARCHAR(3) | N | FK team |
| | | | `UNIQUE(source, alias_normalized)` |

### game
| Column | Type | Null | Note |
|---|---|---|---|
| game_id | VARCHAR(20) | N | PK. NFLverse `game_id` |
| season | SMALLINT | N | NFL season (Feb 2026 Super Bowl is season 2025) |
| game_type | VARCHAR(3) | N | REG, WC, DIV, CON, SB |
| week | TINYINT | N | NFLverse week (1 to 22) |
| game_date_local | DATE | N | NFLverse `gameday` (US Eastern). Used for joining to Polymarket slugs |
| kickoff_utc | DATETIME(6) | N | `gameday` + `gametime` converted from America/New_York. **Canonical kickoff** |
| home_team_code | VARCHAR(3) | N | FK team |
| away_team_code | VARCHAR(3) | N | FK team. `CHECK(home <> away)` |
| home_score | SMALLINT | Y | NULL until played. Both or neither (CHECK) |
| away_score | SMALLINT | Y | |
| overtime | BOOLEAN | Y | |
| home_moneyline | SMALLINT | Y | Sportsbook American odds from NFLverse (e.g. -150) |
| away_moneyline | SMALLINT | Y | |

### pm_event
| Column | Type | Null | Note |
|---|---|---|---|
| event_id | VARCHAR(20) | N | PK. Gamma event `id` |
| game_id | VARCHAR(20) | Y | FK game. NULL until matched |
| match_status | VARCHAR(20) | N | `matched`, `unmatched`, `ambiguous` |
| slug | VARCHAR(255) | N | `nfl-dal-phi-2025-09-04`. UNIQUE |
| title | VARCHAR(255) | N | |
| source_start_utc | DATETIME(6) | Y | Gamma `startTime` (reference only) |
| volume_usd | DECIMAL(18,2) | Y | Gamma event `volume` at extraction time |
| is_closed | BOOLEAN | N | |
| source_updated_at_utc | DATETIME(6) | Y | Gamma `updatedAt` |

### market
| Column | Type | Null | Note |
|---|---|---|---|
| market_id | VARCHAR(20) | N | PK. Gamma market `id` |
| event_id | VARCHAR(20) | N | FK pm_event |
| condition_id | VARCHAR(66) | N | UNIQUE. Join key for trades and positions |
| market_type | VARCHAR(30) | N | Gamma `sportsMarketType` (`moneyline`) |
| question | VARCHAR(500) | N | |
| slug | VARCHAR(255) | N | |
| source_kickoff_utc | DATETIME(6) | Y | Gamma `gameStartTime`. Checked against `game.kickoff_utc` |
| is_closed | BOOLEAN | N | |
| closed_at_utc | DATETIME(6) | Y | Gamma `closedTime` (equals settlement time, EDA 01 G3) |
| trading_opened_at_utc | DATETIME(6) | Y | Gamma `acceptingOrdersTimestamp` |
| resolution_status | VARCHAR(30) | Y | Gamma `umaResolutionStatus` |
| volume_shares | DECIMAL(20,6) | Y | Gamma `volumeNum` at extraction time. **Shares, not dollars** (EDA 02 C5) |

### outcome_token
| Column | Type | Null | Note |
|---|---|---|---|
| token_id | VARCHAR(80) | N | PK. CLOB token ID, 77 digits, stored as text |
| market_id | VARCHAR(20) | N | FK market |
| outcome_index | TINYINT | N | Position in Gamma arrays (0 or 1). `UNIQUE(market_id, outcome_index)` |
| outcome_label | VARCHAR(100) | N | As supplied ("Cowboys") |
| team_code | VARCHAR(3) | Y | FK team, via team_alias. NULL if unmapped |
| settlement_price | DECIMAL(7,6) | Y | Final `outcomePrices` value, only once resolved |
| is_winner | BOOLEAN | Y | Set only when the market is closed **and** `resolution_status` confirms settlement. NULL otherwise, including ties or 50/50 settlements |

### price_observation
| Column | Type | Null | Note |
|---|---|---|---|
| token_id | VARCHAR(80) | N | PK part. FK outcome_token |
| price_source | VARCHAR(30) | N | PK part. `data_api_v2_prices` or `clob_prices_history` |
| observed_at_utc | DATETIME(6) | N | PK part. Start of the window (or the instant, if window is 0) |
| window_seconds | INT | N | PK part. Width of time the price summarizes. 0 = instantaneous tick |
| price | DECIMAL(7,6) | N | Value in [0, 1]. `CHECK(price BETWEEN 0 AND 1)` |

Price meaning: the value the source reports for that token over that window, interpreted as implied probability. Which statistic it is (last trade, midpoint, close) is confirmed per source in the feasibility check and written here. Checkpoint rules: a window is usable for checkpoint T only if `observed_at_utc + window_seconds <= T`, and zero-width ticks are excluded.

### wallet
| Column | Type | Null | Note |
|---|---|---|---|
| proxy_wallet | VARCHAR(42) | N | PK. `0x` address, lowercased |
| pseudonym | VARCHAR(100) | Y | Public display pseudonym |
| first_seen_utc | DATETIME(6) | N | Earliest trade we have |

Not stored: `name`, `bio`, `profile_image` (personal, not needed for analysis). Recorded in the data catalog as a PII decision.

### trade
| Column | Type | Null | Note |
|---|---|---|---|
| trade_id | BIGINT AUTO_INCREMENT | N | PK |
| transaction_hash | VARCHAR(66) | Y | Source identifier, kept as supplied |
| token_id | VARCHAR(80) | N | FK outcome_token |
| proxy_wallet | VARCHAR(42) | N | FK wallet |
| side | VARCHAR(4) | N | BUY / SELL, **from the perspective of `proxy_wallet` for `token_id`**. Pulled with `taker_only=true`, so `proxy_wallet` is the taker. Confirm in feasibility |
| size_shares | DECIMAL(20,6) | N | `CHECK(size_shares > 0)` |
| price | DECIMAL(7,6) | N | `CHECK(price BETWEEN 0 AND 1)` |
| traded_at_utc | DATETIME(6) | N | |
| dedup_key | CHAR(64) | N | UNIQUE. SHA-256 of the fields that define a distinct fill. Exact field list set after the trade check |

Not stored: `condition_id`, `outcome`, `outcome_index`, `title`, `slug` (all determined by `token_id`; storing them breaks 3NF). The loader checks they agree with `outcome_token` and rejects rows that do not.

### pipeline_run
| Column | Type | Null | Note |
|---|---|---|---|
| run_id | VARCHAR(64) | N | PK. Readable ID from `new_run_id()`, e.g. `silver_teams_games_20261104T120000Z_a1b2c3` (D-024) |
| step | VARCHAR(50) | N | e.g. `ingest.gamma`, `silver.market` |
| started_at_utc | DATETIME(6) | N | |
| finished_at_utc | DATETIME(6) | Y | |
| status | VARCHAR(10) | N | running, success, failed |
| params_json | JSON | Y | Season, date range, etc. |
| rows_read / rows_loaded / rows_rejected | INT | Y | |
| git_commit | VARCHAR(40) | Y | Code version that ran |

### rejection_log
| Column | Type | Null | Note |
|---|---|---|---|
| rejection_id | BIGINT AUTO_INCREMENT | N | PK |
| run_id | VARCHAR(64) | N | FK pipeline_run |
| target_table | VARCHAR(50) | N | |
| source_key | VARCHAR(255) | Y | ID of the rejected record, if it has one |
| rule_code | VARCHAR(50) | N | e.g. `price_out_of_range`, `token_unmapped`, `duplicate` |
| detail | VARCHAR(500) | Y | |
| raw_record | JSON | Y | The record as it arrived |
| rejected_at_utc | DATETIME(6) | N | |

## Open items

Resolved by EDA: 1 (use `closedTime`), 2 (price observed within the window; checkpoints use trades, D-017), 3 (taker fills, composite key, D-020), 5 (ties settle 0.5). Still open: 4.

### Original list

1. Which Gamma field is the settlement timestamp (`closedTime`, `umaEndDate`, or other). Check against several resolved markets.
2. What statistic each price source reports per window.
3. Trade dedup fields and whether `side` is always the taker's view.
4. Whether NFLverse moneylines are opening or closing lines. Document before using in analysis.
5. How ties are settled on Polymarket NFL moneylines (check any tied 2025 game).

## Gold (implemented)

The current star schema and build logic are in `sql/ddl/gold.sql` and `sql/gold/build_gold.sql`. Run and validation instructions: [Gold README](../../pipeline/gold/README.md).
