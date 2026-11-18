# Graph model: wallet participation (Neo4j)

Status (2026-11-18): **Milestones 1 to 3 complete; repeatability confirmed.** M1 approved: schema, all 29 TRADED properties, query-time net shares and average prices, and `first_seen_utc` retained. M2 extract `graph_extract_20261118T050210Z_a7f362` validated (32 checks). M3 first load into AuraDB `graph_load_20261118T052655Z_de991e` succeeded: all post-load and total checks pass, 60.5 s. Repeatability test (`pipeline/graph/README.md`) passed 2026-11-18: `repeatability_20261118T065726Z`, all 6 checks, identical graph after reload, re-extract, and reload. Source checks: `graph/sql/m1_source_checks.sql`.

## 1. Purpose and scope

Business question: **which wallets repeatedly participate in the same NFL moneyline markets, and how does that participation change across weeks?**

| Rule | Decision |
|---|---|
| Season | 2026, `game_type = 'REG'` only (v1) |
| Source | `gold` schema only. MySQL stays authoritative; Neo4j is a rebuildable projection |
| Keys | Source IDs only (D-026): `proxy_wallet`, `condition_id`, `game_id`, `team_code`. Never `*_key` surrogates |
| Time windows | `pre` = `fact_trade.is_pregame` (traded before NFLverse kickoff). `post` = at or after kickoff. No postgame bucket |
| Ties | D-025: `is_winner` FALSE for both tokens; `winner_team_code` NULL. Tie is identified by settlement price 0.5 / 0.5 |
| Grain | Trades are aggregated in MySQL. No trade nodes or trade relationships |
| Meaning | Taker fills only. Shared markets do **not** mean two wallets traded with each other or coordinated. "Net traded shares" are not holdings |

## 2. Nodes

| Label | Key (unique) | Properties | Gold source |
|---|---|---|---|
| `Trader` | `proxy_wallet` | `first_seen_utc`, `load_id` | `dim_wallet` |
| `Market` | `condition_id` | `market_id`, `event_slug`, `question`, `home_token_id`, `away_token_id`, `home_settlement_price`, `away_settlement_price`, `settlement_status`, `winner_team_code`, `load_id` | `dim_outcome` (2 rows per market, pivoted by `is_home_team`) + `dim_game` |
| `Game` | `game_id` | `season`, `week`, `game_type`, `kickoff_utc`, `home_score`, `away_score`, `is_tie`, `winner_team_code`, `load_id` | `dim_game` + `dim_team` |
| `Week` | `week_id` (`"2026_W05"`) | `season`, `week`, `load_id` | `dim_game` |
| `Team` | `team_code` | `team_name`, `conference`, `division`, `load_id` | `dim_team` |

No pseudonym on `Trader` (gold drops it, PII decision).

**`Trader.first_seen_utc`** is the earliest trade by this wallet **observed in our dataset** (any season, 2024 to 2026, NFL moneyline markets only, taker fills only). It is **not** the wallet's creation date or its first Polymarket activity. A 2026 trader can show a 2024 value; that is expected and useful for returning-wallet analysis.

**Settlement (Market):**

| `settlement_status` | Rule (from `dim_outcome.settlement_price`) | `winner_team_code` |
|---|---|---|
| `resolved` | one token 1, the other 0 | team of the token at 1 |
| `tie` | both 0.5 | NULL |
| `unresolved` | anything else (NULL, open) | NULL |

Each settlement price is stored next to its own token ID (`home_token_id` / `home_settlement_price`), so no value is detached from its outcome token.

## 3. Relationships

| Pattern | Cardinality | Source |
|---|---|---|
| `(Trader)-[:TRADED]->(Market)` | exactly 1 per wallet x market with at least one trade | `fact_trade` aggregate (section 4) |
| `(Market)-[:FOR_GAME]->(Game)` | each Market 1 Game; each Game 1 Market in v1 (moneyline only) | `dim_outcome.game_key` |
| `(Game)-[:IN_WEEK]->(Week)` | each Game 1 Week; each Week 14 to 16 Games | `dim_game.season, week` |
| `(Game)-[:HOME]->(Team)` | each Game exactly 1 | `dim_game.home_team_key` |
| `(Game)-[:AWAY]->(Team)` | each Game exactly 1 | `dim_game.away_team_key` |

`Market` and `Game` are 1:1 today. Keeping both separates market facts (tokens, settlement) from NFL facts (week, teams, score), and lets spreads or totals become extra `Market` nodes later without changing `Game`.

## 4. TRADED properties and formulas

One row per (`proxy_wallet`, `condition_id`). Because each game has exactly one market (check C3), this is the same grain as `agg_wallet_game` (wallet x game), and the extract groups by both `game_id` and `market_id` so any collapse would show up in check C5.

Notation: `w` = window (`pre`, `post`); `o` = outcome (`home`, `away`, via `dim_outcome.is_home_team`). All sums are over `fact_trade` rows for that wallet and market.

**Totals (must match `agg_wallet_game` exactly):**

| Property | Formula | Matches |
|---|---|---|
| `trades` | `COUNT(*)` | `agg_wallet_game.trades` |
| `notional_usd` | `SUM(notional_usd)` (= `size_shares * price`) | `agg_wallet_game.volume_usd` |
| `tokens_traded` | `COUNT(DISTINCT outcome_key)` (1 or 2) | `agg_wallet_game.tokens_traded` |
| `first_trade_utc`, `last_trade_utc` | `MIN` / `MAX(traded_at_utc)` | same columns |

**Per window `w`:**

| Property | Formula |
|---|---|
| `{w}_trades` | `COUNT(*)` in window |
| `{w}_notional_usd` | `SUM(notional_usd)` in window |
| `{w}_first_trade_utc`, `{w}_last_trade_utc` | `MIN` / `MAX(traded_at_utc)` in window, NULL if none |

**Per window `w` and outcome `o`:**

| Property | Formula |
|---|---|
| `{w}_{o}_buy_shares` | `SUM(size_shares)` where `side = 'BUY'` |
| `{w}_{o}_sell_shares` | `SUM(size_shares)` where `side = 'SELL'` |
| `{w}_{o}_buy_notional_usd` | `SUM(notional_usd)` where `side = 'BUY'` |
| `{w}_{o}_sell_notional_usd` | `SUM(notional_usd)` where `side = 'SELL'` |

That is 5 + 2 x 4 + 2 x 2 x 4 = **29 properties** plus `load_id`. Zero, not NULL, when there was no activity (sums over an empty set are 0; only the window timestamps are NULL).

**Derived in queries, not stored:**

| Measure | Formula | Why not stored |
|---|---|---|
| Net traded shares | `{w}_{o}_buy_shares - {w}_{o}_sell_shares` | Trivial; stored sums stay additive |
| Share-weighted average price | `{w}_{o}_buy_notional_usd / {w}_{o}_buy_shares` (same for sell), NULL if 0 shares | Ratios cannot be summed across windows or markets |
| Pregame participant | `r.pre_trades > 0` | Default dashboard filter |

**Not included:** "dominant outcome exposure". Buying away is economically close to selling home, but without opening positions, maker fills, splits, merges, or redemptions it cannot be stated as exposure. The two per-outcome nets are shown side by side instead. Home and away are never summed together.

## 5. Source extract (implemented: `pipeline/graph/extract.py`)

The extract validates itself against gold before writing a `validated` manifest: TRADED grain uniqueness (wallet x market and wallet x game), row-by-row equality with `agg_wallet_game` (trades, notional, tokens, first/last time), totals against `fact_trade`, internal consistency (pre + post = total; home/away buy/sell notional = total; `tokens_traded` = outcomes with shares; pre trades before kickoff), referential integrity for every relationship endpoint, market shape (1 market, 2 tokens, 1 home), settlement values, winner/tie agreement with scores (D-025), and scope.

Abbreviated query shape:

```sql
SELECT w.proxy_wallet, o.condition_id, g.game_id,
       COUNT(*) AS trades, SUM(ft.notional_usd) AS notional_usd, ...
       SUM(CASE WHEN ft.is_pregame AND o.is_home_team AND ft.side = 'BUY'
                THEN ft.size_shares ELSE 0 END) AS pre_home_buy_shares, ...
FROM gold.fact_trade ft
JOIN gold.dim_outcome o ON o.outcome_key = ft.outcome_key
JOIN gold.dim_game    g ON g.game_key    = ft.game_key
JOIN gold.dim_wallet  w ON w.wallet_key  = ft.wallet_key
WHERE g.season = 2026 AND g.game_type = 'REG'
GROUP BY w.proxy_wallet, o.condition_id, g.game_id;
```

Read-only. No new MySQL tables. Gold surrogate keys are used only inside the query.

## 6. Load, refresh, and stale data (implemented: `pipeline/graph/load_neo4j.py`)

Neo4j has no decimal type: shares, notional, and settlement prices are stored as 64-bit floats. Exact values stay in MySQL; the post-load notional check allows $0.01 (the full 2026 float sum differs from the exact gold value by about $0.00002).


- Constraints first: one uniqueness constraint per node key (5 single-property constraints; works on every edition).
- Batched `UNWIND $rows` with `MERGE` on the key, then `SET` every property (overwrite, never increment).
- Every node and relationship gets `load_id` (one per load run). After a load succeeds: delete every `TRADED`, `FOR_GAME`, `IN_WEEK`, `HOME`, and `AWAY` relationship whose `load_id` is not current, then every `Trader`, `Market`, `Game`, `Week`, and `Team` node whose `load_id` is not current (in batches of 10,000). This handles rows removed or corrected upstream. Because v1 loads the whole 2026 REG scope every time, "not current" means "not in this extract".
- **Cleanup safety (stale data is deleted only after a complete, validated extract and a complete load):**
  1. The extract (Milestone 2) runs in one read-only, consistent-snapshot transaction. If gold is rebuilt mid-extract, the query fails instead of mixing two builds.
  2. The extract writes its files and then a `manifest.json` **last**. The manifest has `status = "validated"` only if every reconciliation check against gold passes; otherwise `status = "failed"` and the command exits non-zero.
  3. The manifest records a SHA-256 and row count for every file.
  4. The loader (Milestone 3) refuses to start unless the manifest says `validated` and every file's hash and row count match.
  5. Cleanup runs only after every batch has committed **and** post-load Neo4j counts equal the manifest counts. Any exception before that point skips cleanup. Nothing is deleted; some rows may already hold the new values, and rerunning the load finishes the job.
- Refresh trigger: after each successful gold build. Gold is truncated and rebuilt, so the graph always reloads the full 2026 REG scope (about 100K rows, small).
- Credentials: `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD` in `.env` (added to `.env.example` in Milestone 3).

## 7. Size and AuraDB Free fit

| | 2026 REG (v1) | All seasons (for comparison) |
|---|---|---|
| Nodes | about 21,050 (20,740 Trader + 136 Market + 136 Game + 9 Week + 32 Team) | about 175,200 |
| Relationships | about 101,000 (100,442 TRADED + 544 structural) | about 713,000 |
| AuraDB Free (200K nodes, 400K relationships) | 11% of nodes, 25% of relationships | **exceeds relationship limit** |

2026 counts confirmed on RDS by checks C1 and C8. The all-seasons column uses the gold handoff (710,097 `agg_wallet_game` rows).

AuraDB Free also pauses after about 3 days without writes, and a paused instance is deleted after 30 days (some Neo4j sources say 90). Because the graph is rebuildable, the mitigation is to resume or reload before demos and keep the loader the only way data gets in.

## 8. Source verification status

| Check | Status |
|---|---|
| One market, one condition, two tokens per game (2024 to 2026) | **Verified on bronze via the silver transform:** 285/285, 285/285, 179/179 distinct `game_id` = `market_id` = `condition_id` |
| C1 scope | **Pass (RDS, 2026-11-17).** 136 games, 136 markets, 306,068 trades, 20,740 wallets, weeks 1 to 9; 98,663 pregame / 207,405 post-kickoff |
| C2 silver vs gold trades | Pass: difference 0 |
| C3 one market per game | Pass: 0 games with more than 1 market, 1 condition, or 2 tokens |
| C4 one home token per game | Pass: 0 exceptions |
| C5 extract vs `agg_wallet_game` | Pass: 100,442 = 100,442 = 100,442 matched; 0 multi-market rows; 0 trade, volume, token, or time mismatches |
| C6 totals | Pass: trade and volume differences 0 |
| C7 settlement | Pass: 135 resolved, 1 tie (`2026_05_NYG_WAS`, 0.5 / 0.5, `is_winner` 0 for both, winner NULL), 0 unresolved, 0 tie/score mismatches |
| C8 size | Pass: 20,740 traders, 100,442 TRADED, 47,627 with pregame activity |
| C9 domains | Pass: BUY 266,875, SELL 39,193; 0 NULL notional |

Results file: `graph/sql/m1_results.txt` (run by `graph/sql/run_m1_checks.py`, read-only session).

## 9. Open items

1. ~~RDS results for C1 to C9.~~ Done 2026-11-17, all pass (section 8).
2. Gold holds weeks 1 to 9 only. Week 10 onward needs ingest, silver, and gold reruns first; the graph takes whatever gold holds, and load stats record the week range.
3. Trades exactly at kickoff count as `post` (`is_pregame` uses strict `<`).
4. ~~`Trader.first_seen_utc`: keep or drop.~~ Kept (M1 approval). It spans all seasons, so a wallet can show a 2024 date.
5. ~~Repeatability test against AuraDB.~~ Passed 2026-11-18 (`run-all`: 6 of 6 checks, cleanup deleted 0 relationships and 0 nodes on both reloads, about 66 s per load).

## 10. Out of scope for v1 (extensions)

Other seasons and cross-season returning wallets; materialized wallet-to-wallet edges (10M to 43M pairs); community detection; spreads and totals markets; predictive use.
