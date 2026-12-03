# Q3 index optimization

Required optimization type: **index**.

## Problem and change

Q3 computes game trading volume, trade counts, and distinct wallets. The existing
`fact_trade` game/offset index locates fills but does not cover wallet and notional
values, requiring additional table reads. Add this covering index:

```sql
CREATE INDEX ix_fact_trade_game_wallet_notional
    ON gold.fact_trade (game_key, wallet_key, notional_usd);
```

`create_index.sql` contains this additive change. It does not drop existing indexes
or modify rows. It adds storage and write/index-maintenance cost. Gold DDL includes
it for new installations; existing tables get it through the benchmark runner.

`before.sql` and `after.sql` read the **same raw fact_trade rows** and perform the
same aggregation. The baseline ignores only this new index; the optimized version
forces it. That isolates the index's effect without dropping existing indexes or
changing global optimizer settings. MySQL hint syntax is documented in the
[MySQL index-hint reference](https://dev.mysql.com/doc/refman/8.4/en/index-hints.html).
Both versions must return identical nonempty results. Q3 in `../queries.sql` still
uses its existing summary table; this experiment tests the equivalent raw-trade
calculation and does not change the dashboard or its query implementation.

## Run and capture proof

From the repository root, with `MYSQL_*` credentials configured in `.env`:

```bash
python sql/analytical_queries/optimization/benchmark.py --season 2025
```

The runner selects `gold`, checks the named index's columns, and creates it if
missing. Creating the index requires INDEX permission and can take time or briefly
wait for metadata locks; do not run concurrently with a Gold rebuild. It retains
the index, then uses a read-only consistent snapshot for the query comparison.
The runner warms both queries, alternates six timed runs, checks exact result
equality, and saves the timings and both `EXPLAIN ANALYZE` plans under
`results/sql_index_optimization_<timestamp>_<suffix>/`.

To use Workbench: create the index once, replace `:season` with `2025` in the two
SELECT files, and prepend `EXPLAIN ANALYZE` to each SELECT. Inspect the optimized
plan for the named covering index and compare actual server times/rows/loops.
Client timings also include network and transfer time. A measured slowdown is
reported honestly and does not satisfy proof of improvement.

## Validated index evidence

Run: `sql_index_optimization_20261203T214447Z_08b9e6`, 2026-12-03,
RDS MySQL 8.4.11, season 2025. Both queries returned identical results for 285 games.

| Measurement | Before: index ignored | After: covering index used |
|---|---|---|
| Median client time, 6 alternating runs | 9,638.815 ms | 972.889 ms |
| EXPLAIN ANALYZE root completion, one execution | 9,847 ms | 1,043 ms |
| Trade rows read by the join | About 1.07 million | About 1.07 million |

Measured client speedup: **9.907x**. The optimized plan explicitly shows
`Covering index lookup` using `ix_fact_trade_game_wallet_notional`; the baseline
uses `ix_fact_trade_game_offset`. Both read the same fills. The improvement is
index access, not fewer records or use of a summary table. The index is retained.
Construction time, index storage, and write-maintenance cost are excluded.

Evidence: [run report](results/sql_index_optimization_20261203T214447Z_08b9e6/README.md),
[before plan](results/sql_index_optimization_20261203T214447Z_08b9e6/before_explain.txt),
[after plan](results/sql_index_optimization_20261203T214447Z_08b9e6/after_explain.txt).
