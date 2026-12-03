# Q3 summary-table optimization

## Optimization problem: repeated aggregation of raw trades

Q3 asks for trading volume, trade count, and distinct wallets per game.
Computing it directly from `fact_trade` repeatedly scans individual fills and
performs a distinct-wallet aggregation. The existing `agg_wallet_game` table
already stores one row per wallet/game, so the same answer can be calculated
from fewer rows without recomputing distinct wallets across fills.

`before.sql` computes Q3 directly from `fact_trade`. `after.sql` computes the
same result from `agg_wallet_game`, which Gold already refreshes. No schema or
index changes are needed. The summary's wallet/game grain preserves distinct
wallet counts across both outcome tokens. This optimization only supports the
all-trades totals shown here; it cannot answer arbitrary pregame time slices.

From the repository root, using the existing dependencies and `MYSQL_*` settings
in `.env` (the benchmark explicitly selects the `gold` schema, regardless of
`MYSQL_DATABASE`):

```bash
python sql/analytical_queries/optimization/benchmark.py --season 2025
```

The runner uses one read-only snapshot, requires identical nonempty results,
warms both queries, alternates six timed executions, and captures
`EXPLAIN ANALYZE` for both. It saves the plans and a measured report in
`sql/analytical_queries/optimization/results/<run_id>/`. Client timings include network/transfer time;
inspect server rows, loops, and iterator times in the plans too. Summary storage
and Gold refresh time are not included. Do not rebuild Gold during the run.

To inspect the two files directly in Workbench, replace `:season` with `2025`
and prepend `EXPLAIN ANALYZE` to each SELECT (after the comments).

## Measured evidence

Validated on RDS MySQL 8.4.11, season 2025, on 2026-12-03.
Both queries returned exactly the same 285 game rows.

| Measurement | Before: raw trades | After: wallet/game summary |
|---|---|---|
| Median client time, 6 runs | 9,143.399 ms | 1,633.944 ms |
| EXPLAIN ANALYZE root completion time, one execution | 9,407 ms | 1,657 ms |
| Join output rows consumed by aggregation | About 1.07 million | 373,706 |

The measured client speedup was **5.596x**. The plans show fewer rows aggregated
and lower server execution time with the summary. This proves the improvement
for this query and dataset; it excludes summary refresh/storage costs.

Saved [run report](results/sql_optimization_20261203T211110Z_c17911/README.md),
[before plan](results/sql_optimization_20261203T211110Z_c17911/before_explain.txt),
and [after plan](results/sql_optimization_20261203T211110Z_c17911/after_explain.txt).
Include these with `../queries.sql` in the submission.
