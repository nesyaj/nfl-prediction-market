# EDA 02 results: API checks

Run: 2026-11-03 01:24 to 01:30 UTC (Colab). Notebook: `notebooks/eda_02_api_checks.ipynb`. Plan: `eda_02_plan.md`. Raw outputs: `data/local/eda/` (not committed).

## Decision table

| Decision | Result | Evidence |
|---|---|---|
| Checkpoint price source | **Trades.** Last trade at or before the checkpoint, using either team's token (other token converted as 1 - p) | B2 |
| Checkpoints supported (2025) | **24h, 12h, 6h, 3h, 1h, 15m, and close** (last pregame trade): 100% of tokens have a trade price no older than 60 minutes. **48h is weaker** (80%); keep only with an age flag | B2 |
| Price-history role | 12-hour grain for 2024 and 2025 games (confirmed). Use for charts and as a cross-check only | B1, D |
| Capture 2026 fine-grained prices now? | **Yes, this week.** 5-min data present for a game 36 days old, gone for one 88 days old; 30-min only partly left at 88 days. Week 1 (about 54 days ago) is close to the 60-day floor | B3 |
| Trade grain | One taker fill (`taker_only=true`). `taker_only=false` adds about 1.4 maker rows per taker row, all in the same transactions | C4 |
| Trade uniqueness | Composite key (tx hash, token, wallet, side, size, price, timestamp): **0 collisions in 101,965 trades**. One fill per tx hash in taker mode | C3 |
| Trade completeness | **All 10 pulls complete.** Summed trade shares equal Gamma `volumeNum` **exactly** (ratio 1.00 for all 10) | C1, C5 |
| Meaning of Gamma volume | `volumeNum` is **shares traded**, not dollars. Dollar value is about 0.48x that | C5 |
| Settlement source | Gamma `outcomePrices`, confirmed by `/v2/tokens.final_price` (570 of 570 agree). 284 agree with NFLverse, 1 tie (settled 0.5), 0 disagree, 0 disputed. `/v2/resolutions` does not return payouts or resolution time; not used | A4, A5 |
| Game matching | 285 of 285 matched, 0 unmatched, 0 ambiguous. 570 of 570 tokens mapped to teams | A2, A3 |
| Kickoff exceptions | 3 games where Gamma kickoff is exactly 5 hours earlier than NFLverse (PHI at LAC 12/08, DEN at KC 12/25, DET at MIN 12/25). Looks like Eastern time stored as UTC on Polymarket. Confirms NFLverse as canonical kickoff (D-014) | A2 |
| Supported seasons | **2024, 2025, 2026 to date.** No Polymarket NFL game events found for 2022 or 2023. 2024 has 333 events but only 215 matched: needs a matching review (likely preseason games plus team-code differences) | D |
| Ingestion cost (2025, trades) | 0.64M to 2.3M trades (mid 1.1M); about 640 to 2,300 requests; under 1 hour; under 1 GB in MySQL | C6 |

## Other findings

- **36% of trades happen after kickoff (in-game).** Calibration and checkpoints must use pregame trades only; in-game trading is still useful for market-activity questions.
- 6 trades are timestamped after market close (out of about 102K). Minor; flag in quality checks.
- 26,229 distinct wallets across 10 games (277 to 16,570 per game). Enough for the wallet network question.
- Polymarket lists **preseason games** (for example `nfl-car-ari-2026-08-07`). They have no NFLverse match and are excluded as `unmatched`.
- CLOB `/prices-history` returned 2,880 one-minute points over 2 days for a 2025 game. Unclear whether these are real observations or forward-filled. Not needed, since trades cover checkpoints; parked.
- The `/v2/resolutions` contract differs from the docs: it returns `price` and `proposed_price` scaled by 1e18 and no `payouts` or `resolved_at`.

## Model changes

1. `market.volume_usd` becomes `market.volume_shares` (Gamma `volumeNum` is shares).
2. Checkpoint prices are derived from `trade` in gold (summary table), not from `price_observation`.
3. `price_observation` holds the 12-hour history for all games plus the 5-min and 30-min capture for 2026 games.
4. Settlement fields on `outcome_token` come from Gamma and are checked against `/v2/tokens`.
5. Pregame vs. in-game is derived from `trade.traded_at_utc` vs. `game.kickoff_utc` (gold).

## Follow-ups

- ~~2024 matching review before loading 2024.~~ Done 2026-11-04: 285 of 285 matched. See D-022.
- Write the NFLverse moneyline definition from its data dictionary.
