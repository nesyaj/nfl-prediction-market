# Reference notebooks

Original Colab notebooks, copied 2026-10-28. **Reference only.** Do not run them as part of the pipeline; they rely on Colab uploads and downloads. Outputs were stripped from `Polymarket_Gamma_NFL_Tables.ipynb` to keep the repo small; the others keep their outputs as evidence.

| Notebook | What it does | Ran? | What we learned / reuse |
|---|---|---|---|
| `2025_season_pull.ipynb` | Full 2025 season Gamma backfill via `/events/keyset` then `/events/{id}` | Yes | 285 games, 285 moneyline markets, 0 duplicates. Best example of cursor pagination, retries, and a manifest. Basis for the bronze Gamma ingest. |
| `polymarket_2025_nfl_prices_pilot_5_games_corrected.ipynb` | Data API v2 price history for 5 games, 3-hour buckets, T-24h/T-1h checkpoints | Yes | Only 8 of 20 checkpoints usable. Zero-width 0/1 ticks before kickoff must be excluded. Good look-ahead-safe checkpoint logic. |
| `nfl_2025_clob_fine_history_5game_test.ipynb` | CLOB `/prices-history` at 1, 5, 60 minute fidelity for the same 5 games | **No** | Becomes check F1 in Phase 1. |
| `polymarket_trades_user_positions.ipynb` | Data API v2 trades and positions with cursor pagination | Yes (global sample only) | Trade fields include wallet, side, size, price, timestamp, tx hash. Positions need a `user` or `condition` anchor. Becomes F2 and F5. |
| `polymarket_nfl_game_winners.ipynb` | Gamma open NFL moneyline markets, strict filtering | Yes | Moneyline filter via `sportsMarketType`; NFL series and tag discovery from `/sports`. |
| `polymarket_nfl_clob_snapshots.ipynb` | Live CLOB order books | Failed (missing input CSV) | Live order books are a stretch goal (D-007). |
| `Polymarket_Gamma_NFL_Tables.ipynb` | Field discovery for events, markets, outcomes | Yes | Each game event has many markets (spreads, props); 10 events produced 6,222 outcome rows before filtering. |
| `NFLverse_Schedules_Source_Profile.ipynb` | Profiles the NFLverse schedules CSV | Yes | 7,548 games, 46 columns, seasons 1999 to 2026. `game_id` unique. Has week, game type, scores, home/away, weather, sportsbook lines. |
| `NFL_Prediction_EER_Collaborative_Draft.ipynb` | 8-table MySQL EER draft (DDL as a string) | Validation only | Starting point for the silver model (O-1). Missing wallet and trade tables. |
| `polymarket_s3_rds_aws_test.ipynb` | Gamma to S3 to RDS smoke test | Partly (S3 only) | S3 write to `nfl-polymarket-2026/Bronze/...` works. RDS steps never ran. |
| `eda_02_api_checks.ipynb` | API due diligence before the pipeline (plan: `docs/feasibility/eda_02_plan.md`). Writes results to `data/local/eda/`. |
