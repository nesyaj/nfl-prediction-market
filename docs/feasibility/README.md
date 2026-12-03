# Phase 1: Feasibility plan

**Goal:** find out what historical data we can actually retrieve for resolved NFL games, then confirm or adjust each business question *before* we commit to a data model.

**Output:** `docs/feasibility/memo.md` with a go / adjust / drop call for each question, plus the evidence.

Status: feasibility completed. This document preserves the original plan. Evidence and decisions are in [EDA 01](eda_01_gamma_2025_export.md), [EDA 02 results](eda_02_results.md), and [the decision log](../decisions.md). The originally proposed `memo.md` was not created; use those results instead.

## Test cohort

About 10 resolved 2025 games, picked on purpose rather than at random:

- The 5 games from the earlier pilot (so we can compare results directly)
- 1 to 2 high-volume games (prime time, Super Bowl)
- 1 to 2 low-volume games
- At least 1 playoff game

## Checks

| ID | Question | How we test it | What we measure | Feeds business question |
|---|---|---|---|---|
| F1 | How fine-grained is historical price data? | Data API v2 `/v2/prices-history` at several bucket sizes (3h, 1h, 10m, 1m), and CLOB `/prices-history` with `startTs`, `endTs`, `fidelity` | Typical gap between observations in the 48h before kickoff; share of tokens with a valid price within 10 and 60 minutes of each candidate checkpoint (48h, 24h, 12h, 6h, 3h, 1h) | Q1, Q2 |
| F2 | Can we pull every trade for a resolved market? | Data API v2 `/v2/trades` filtered by the market's `condition_id` | Trades per market; earliest trade vs. market open; whether pagination ever stops early; wallet, price, size, side, timestamp, tx hash all present; duplicates | Q3, Q4 |
| F3 | Do trade totals match Polymarket's own volume? | Sum trade notional (size x price) per market and compare with Gamma `volumeNum` | Percent difference | Q3 (completeness check) |
| F4 | Can trades rebuild the price path? | Last trade price before each checkpoint, from F2 data | Agreement with F1 prices; coverage at each checkpoint | Q2 fallback |
| F5 | Can we get wallet positions for closed markets? | Data API v2 `/v2/positions` anchored on one `condition_id` | Rows returned, fields present | Q4 (nice to have) |
| F6 | How far back do Polymarket NFL game markets go? | Scan Gamma events for game slugs (`nfl-xxx-yyy-YYYY-MM-DD`) and count by season | Games per season | Scope (D-006) |
| F7 | Do Polymarket games join cleanly to NFLverse? | Match all 285 2025 games on date + team codes; compare winners | Matched / unmatched; team-code differences needing a mapping; winner disagreements | All (slicing by week and team) |

## Decision rules for the memo

- **Q2 checkpoints:** pick the checkpoints where at least about 90% of tokens have a price within 60 minutes. If 24h and 1h qualify, keep them. If not, use what qualifies (for example 24h and 3h), or use trade-derived prices from F4.
- **Q3:** go if F2 returns complete trade history and F3 is within a few percent. Otherwise adjust to Gamma-level volume only.
- **Q4:** go if trades include wallet addresses for complete history. This also justifies Neo4j.
- **Optimization (O-3):** note the largest table by row count. That is the best candidate for the Milestone 3 before/after test.

## Ground rules

- Read-only public endpoints; stay under about 5 requests per second.
- Save every raw response locally under `data/local/feasibility/` (gitignored) so results can be re-checked without calling the API again.
- Missing data is recorded as missing, never filled with zeros.
- Token IDs stay strings.

## Original setup proposals (historical)

- **Where the checks live.** Suggestion: a shared HTTP client (retries, rate limit, logging) in `pipeline/common/` because every later phase reuses it, plus one feasibility notebook under `notebooks/` that imports it and runs locally.
- **Python version and environment.** Suggestion: Python 3.12, a `.venv`, and a pinned `requirements.txt`.

## Known risks going in

- The earlier pilot found only 8 of 20 checkpoints usable with 3-hour buckets, and the CLOB fine-history notebook was never run.
- Busy games may have very large trade counts, which affects how long the full backfill takes and how much space it needs.
- Historical data for older markets may have been thinned out by Polymarket. Asking for a finer `fidelity` does not create data that was not kept.
