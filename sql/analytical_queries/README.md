# Analytical SQL queries and optimization

The class asks for working analytical queries against the team's own data, one
optimization proven with before/after numbers, and a SQL script commented with
the business question each query answers.

## Analytical script

Open `queries.sql` in MySQL Workbench and run the whole script against RDS.
It defaults to season 2025; change `@season` to explore another season.

| Query | Business question | Output |
|---|---|---|
| Q1 | When teams are priced at p%, do they win p% of the time? | Home-team calibration bins at 1h |
| Q2 | Do forecasts improve closer to kickoff? | Paired-game Brier scores at 24h and 1h |
| Q3 | Which games draw the most trading? | Dollar volume, fills, and unique wallets |
| Q4 | Which wallets repeatedly trade the same games? | Wallets sharing at least 3 games with a selected wallet |

Q1 and Q2 use one home outcome per game and exclude stale/missing prices,
unresolved outcomes, unplayed games, and ties. Q2 uses the same game cohort at
both checkpoints; Brier score measures forecast accuracy, not calibration alone.
Q3 and Q4 include all available trade times. These are descriptive queries.

## Optimization

The [optimization folder](optimization/README.md) contains a **covering-index**
comparison for the raw-trade calculation underlying Q3, before/after SQL, the
index DDL, and a runner that captures EXPLAIN ANALYZE and measured timings.
The live index run returned identical results for 285 games and measured a
9.907x client-time speedup. Saved EXPLAIN ANALYZE plans confirm use of the
covering index and lower server execution time.
