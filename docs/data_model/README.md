# Data model (Phase 2)

Not started. The model is decided after the feasibility memo, because what we can retrieve determines the tables.

## Inputs to reconcile

| Source | What it has | Where |
|---|---|---|
| Submitted slides (M2) | Gold star schema: `fact_market_outcome`, `fact_price_snapshot`, `fact_trade`, `fact_wallet_position`; dims game, team, market, token, wallet, date, kickoff offset | `Submission_PartA.pptx` slides 11 to 14 (parent folder) |
| EER draft notebook | 8 normalized MySQL tables: data_source, team, game, prediction_event, prediction_market, market_outcome, outcome_price_observation, market_metric_observation. No wallet or trade tables. | `notebooks/reference/NFL_Prediction_EER_Collaborative_Draft.ipynb` |
| AWS smoke test | Simple model built from currently open markets. Not used going forward. | `notebooks/reference/polymarket_s3_rds_aws_test.ipynb` |

Starting point (O-1): EER draft as the silver layer, plus wallet and trade tables; slides star schema as the gold layer.

## Requirements the model must meet

- Rubric: at least 5 entities, correct keys, cardinality, normalization (silver); star schema (gold).
- Slice by season, week, team, game, and hours before kickoff (D-001, D-005).
- Team plays several roles: team backed in the market, home team, away team (D-005).
- Store the full pre-kickoff price path so checkpoints are chosen at query time (D-002).
- Token IDs stored as VARCHAR.
- Every loaded row carries a `run_id` for lineage.

## Deliverables

- `sql/ddl/silver.sql`, `sql/ddl/gold.sql`
- Grain statement for every table (one row = ...)
- Diagram (MySQL Workbench reverse-engineer or draw.io)
