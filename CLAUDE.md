# CLAUDE.md

Context for Claude Code when working in this repo. Keep this file current when decisions change.

## Project

NFL Prediction Market Intelligence Platform. Team final project for Cloud Native Data Engineering (ADSP 31011, UChicago MS in Applied Data Science, Autumn 2026). Team of 4. Jaysen leads setup.

**MVP:** a descriptive, historical dashboard where a user can slice NFL Polymarket game-winner (moneyline) markets by season, week, team, game, and time before kickoff to answer four questions:

1. **Calibration:** when teams are priced at p%, do they win p% of the time?
2. **Information arrival:** do prices get better calibrated closer to kickoff? (Checkpoints are flexible; 24h and 1h were the original plan.)
3. **Market activity:** which games draw the most volume, trades, and unique wallets, and when does activity accelerate?
4. **Wallet network:** which wallets repeatedly trade the same NFL markets?

Descriptive, not predictive. No trading.

## Architecture (planned)

```
Polymarket APIs + NFLverse CSV
  -> S3 bronze (raw, unchanged)
  -> RDS MySQL silver (normalized, typed, quality-checked)
  -> RDS MySQL gold (star schema)
  -> Neo4j Aura (wallet network, later)
  -> Streamlit on ECS Fargate via GitHub Actions (later)
```

## Current phase

Feasibility (EDA 01, EDA 02) complete. **Now: pipeline foundation.** Built: `pipeline/common/` helpers, `pipeline/ingest/prices_fine_2026.py` (D-019, ran 2026-11-04, 120 games), `pipeline/ingest/nflverse.py` (ran), `pipeline/ingest/gamma_events.py` (ran 2024 to 2026), `pipeline/ingest/trades.py` (2025 ran: 285/285, 1.06M trades), `pipeline/ingest/prices_history.py` (12h and 3h, built), `pipeline/common/gamma.py` (shared event walking and moneyline extraction), and checks `coverage_2026.py`, `gamma_match.py`. **Bronze is complete for 2024 to 2026 (2026 through 11/02), about 3 GB, in `data/bronze` and uploaded to `s3://nfl-polymarket-2026/Bronze` on 2026-11-04 (run logs in `pipeline/ingest/README.md`; sync after each pull, D-023).** Silver: `pipeline/silver/teams_games.py` built (team, team_alias, game; dry run clean, not yet run against MySQL). Next: `sql/ddl/silver.sql` (teammate), then Gamma loader. Order is in `docs/handoff_2026-11-04.md`.

Goal: everything required through Milestone 3 (analytical SQL queries plus one proven optimization). Phases and gates are in `README.md`.

## Confirmed decisions

Full log with reasons in `docs/decisions.md`. Summary:

- Database is **MySQL 8** on RDS. (Older slides say PostgreSQL; they are out of date.)
- **NFLverse** is the source of truth for games, weeks, game type, and final scores. Polymarket is the source for everything about markets, prices, trades, and wallets.
- Season scope: **2024, 2025, 2026 to date** (D-018). 2025 first; 2024 needs a matching review.
- Checkpoint prices come from **trades** (D-017). Price history is 12-hour only for 2024 and 2025.
- Live order books, 5-minute trends, injuries, and weather event studies are **stretch goals**.
- Pipeline runs as local Python scripts (no Colab uploads). Same code will later run in a container.
- Code lives on GitHub.

## Working rules

- **Discuss the plan before writing code.** Build in small steps and verify each one before the next.
- Prefer readable, plain Python over abstraction. Do not rewrite working modules when a focused change will do.
- Do not use em dashes in any writing.
- Never commit secrets. Credentials come from `.env` and the AWS profile named in `AWS_PROFILE`.
- Bronze is immutable: write raw responses exactly as returned, plus a small metadata envelope (source, endpoint, params, extracted_at). Never edit bronze files.
- Every pipeline run gets a `run_id` stored on loaded rows and in logs.

## Data gotchas (verified)

- **Token IDs are 77-digit numbers. Always store and read them as strings** (VARCHAR). Pandas will silently convert them to floats otherwise.
- Gamma returns `outcomes`, `outcomePrices`, and `clobTokenIds` as JSON-encoded strings, paired by position.
- Polymarket `event.eventWeek` is wrong after week 11 (week 13 holds 90 games; playoffs are mislabeled). Use NFLverse for week.
- Polymarket `event.score` is missing for 15 of 285 2025 games. Use NFLverse for scores.
- `event.teams[].ordering` gives correct home/away for 2025 and 2026 but is **reversed for 2024 weeks 1 to 4** (slug too). Take home/away from NFLverse; match on the unordered team pair (D-022). 2024 slugs use LAR, WSH, LAS for LA, WAS, LV. `event.teams[].record` is the team's current record, not its record at game time. Do not use it.
- `event.markets` embeds every market for the game (spreads, props, etc.), about 124 KB per event. Keep it in bronze; drop it in silver. Filter to `sportsMarketType == "moneyline"`.
- Resolved moneyline markets have `outcomePrices` of "0"/"1", which gives the winner.
- Kickoff time: use `market.gameStartTime`.
- `/v2/prices-history`: explicit start/end windows cap at 15 days; `interval=max` floors `bucket_seconds` at 600, so 5-min history needs explicit windows. Sending `bucket_seconds` over expired data returns an empty page, not a coarser one.
- Price history (Data API v2, 3-hour buckets) includes zero-width ticks with terminal 0/1 prices timestamped before kickoff. Exclude them from checkpoint selection.
- Data API v2 uses opaque cursor pagination; Gamma `/events/keyset` uses `after_cursor`. Do not modify cursors.

## MySQL notes

- No `TIMESTAMPTZ`: store `DATETIME(6)` in UTC and set session `time_zone = '+00:00'`.
- Upserts use `INSERT ... ON DUPLICATE KEY UPDATE`.
- No materialized views. Optimization options: index, partition, or a summary table refreshed by the pipeline.
- `EXPLAIN ANALYZE` is available (8.0.18+) for before/after evidence.

## Where things are

- `docs/course/requirements.md`: rubric and milestone checklist with status
- `docs/decisions.md`: decision log
- `docs/aws_setup.md`: AWS and RDS connection details to collect from the teammate managing AWS
- `notebooks/reference/`: original Colab notebooks, for reference only
- Outside the repo (parent folder): class PDFs, submitted slides (`Submission_PartA.pptx`), meeting notes (`Requirements Document.docx`), 2025 Gamma export (`Outputs/`)
