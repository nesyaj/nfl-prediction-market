# Review: silver (94921c4) and gold v0.2 (merged in PR #1)

Date: 2026-11-17. Reviewed: `pipeline/silver/*.py`, `sql/ddl/gold.sql`, `sql/gold/build_gold.sql`, `pipeline/gold/build.py`, and the gold build log `gold_20261118T031845Z_d6922e`. Checked against the four project questions, `docs/decisions.md`, and `docs/course/requirements.md`. Not checked: live RDS data (review is code plus build log only).

## Verdict

Valid for the project and good enough to start Milestone 3. The model answers all four questions, the grain is written on every table, and the build reconciles row counts with silver. Tie handling is intended (D-025). The only required fix is the silver rejection log, which Brad is adding.

## How the model maps to the four questions

| Question | Gold tables | Fit |
|---|---|---|
| Q1 Calibration | `fact_checkpoint_price` (implied_prob, is_winner, brier_score) | Good, after the tie fix |
| Q2 Information arrival | `fact_checkpoint_price` by checkpoint; `fact_price` for price paths | Good, with filters noted below |
| Q3 Market activity | `fact_trade`, `fact_outcome_result`, `dim_kickoff_offset` | Good |
| Q4 Wallet network | `agg_wallet_game`, `dim_wallet` | Good; also the Neo4j source |

## Required

**1. Ties: resolved by decision, no code change.** Silver sets `is_winner = (settlement_price == 1.0)`, so both tokens in a tie get FALSE, and gold carries that into calibration and Brier scores. The team decided this is the intended behavior (D-025): a tie is a loss for both sides. Two ties in scope. `dim_game.winner_team_key` stays NULL for ties, which is consistent with "neither team won." The check in item 3 must skip ties (it does, because it requires `winner_team_key IS NOT NULL`).

**2. Silver rejection logging (Brad is adding it).** Rows are still dropped silently in `transforms.py`. Also note: `INSERT IGNORE` in `insert_ignore_frame` skips rows that fail a foreign key or CHECK constraint with only a warning, so a trade for an unknown token would vanish without a trace. The rejection log should catch these before insert.

## Recommended

**3. Add a check that Polymarket's winner agrees with NFLverse's.** The 9 current checks prove completeness (row counts match silver). Three of them are true by construction and cannot fail: "7 checkpoints per outcome", "probabilities sum to 1" (gold computes the other side as 1 - price), and "trade volume reconciles" (both sides come from `fact_trade`). A check that compares independent sources is stronger:

```sql
-- should return 0: settled tokens whose winner disagrees with the final score
SELECT COUNT(*)
FROM dim_outcome o JOIN dim_game g ON g.game_key = o.game_key
WHERE o.is_winner IS NOT NULL AND g.winner_team_key IS NOT NULL
  AND o.is_winner <> (o.team_key = g.winner_team_key);
```

**4. Document the filters every analytical query needs.** Easy to get wrong in Milestone 3:

- Calibration: `is_winner IS NOT NULL` (drops unplayed games and, after fix 1, ties).
- 2026 has open markets for future games. Their checkpoints are computed from trades so far and will change. Filter to played games for Q1 and Q2.
- `fact_price` mixes `history_long` and `history_fine` for the same tokens. Always filter on `price_source` or values double count.
- `fact_price` includes zero-width terminal ticks (0/1 prices before kickoff, see AGENTS.md gotchas). Exclude `window_seconds = 0` for price-path charts.
- `agg_wallet_game` counts all trades, including in-game trades (about two thirds of 2026 trades are at or after kickoff). Fine for Q4; say so on the slide.

**5. Gold surrogate keys change on every rebuild (now D-026).** The build truncates and refills with AUTO_INCREMENT keys. Keys are consistent within one build, so gold joins and queries are unaffected. Anything outside MySQL (Neo4j export, saved dashboard links) uses source IDs: `game_id`, `token_id`, `proxy_wallet`, `team_code`. All of them are already columns on the gold dimensions.

## Notes (not problems)

- **Checkpoint method.** "Last pregame trade at or before the checkpoint, either token" is a defensible choice given D-017 (12-hour price history only for 2024 and 2025). Limitation: one small trade can set the price, and `is_stale` flags trades older than 60 minutes. Mention this on the methods slide. A volume-weighted price over a short window is an optional later improvement.
- **Build is not atomic.** TRUNCATE and CREATE TEMPORARY TABLE commit implicitly in MySQL, so a failed build leaves gold partly empty. Rerunning fixes it. Acceptable for this project.
- **Offsets stop at 168 hours.** Trades more than 7 days before kickoff get `offset_key` NULL. Fine for Q3.
- **PII.** `dim_wallet` drops the pseudonym. Good, and useful for the governance component.
- **Volume naming is correct.** `volume_shares` really is shares (D-020 matched summed trade shares to Gamma volumeNum).
- **Games without markets.** 842 games vs 749 markets. Consistent with 2026 future games that Polymarket has not listed yet. Confirm with a quick query.

## Milestone 3 opportunity

`fact_outcome_result` and `agg_wallet_game` are already summary tables built from `fact_trade`. That is a ready-made optimization story: run a Q3 or Q4 query against `fact_trade` vs the summary table and compare `EXPLAIN ANALYZE`. The other option is an index; note that gold already has indexes on the common join paths, so take the "before" numbers with the index dropped.
