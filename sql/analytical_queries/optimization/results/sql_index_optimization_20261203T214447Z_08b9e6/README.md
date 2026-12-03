# Q3 covering-index optimization

Run ID: sql_index_optimization_20261203T214447Z_08b9e6
UTC: 2026-12-03T21:44:47.965695+00:00
MySQL: 8.4.11; season: 2025; identical result rows: 285.

| Query | Median client time (ms), 6 runs |
|---|---|
| Before: covering index ignored | 9638.815 |
| After: covering index used | 972.889 |

Before / after ratio: 9.907x. A ratio below 1 means no speedup.

Raw timings (ms): {'before': [9649.96579196304, 9658.708041533828, 9900.214666500688, 9627.663209103048, 9392.239541746676, 9606.906875036657], 'after': [1307.455750182271, 1020.7798341289163, 940.4560420662165, 1005.3227078169584, 932.3245007544756, 938.6596661061049]}

See before_explain.txt and after_explain.txt for actual server iterator times,
rows, and loops. Client timings include network and result transfer; the plans
are single executions and not averaged. Both queries used one read-only snapshot.
Both queries read gold.fact_trade and differ only in IGNORE INDEX vs FORCE INDEX
for ix_fact_trade_game_wallet_notional (game_key, wallet_key, notional_usd).
Existing indexes remain available to the baseline. The index is retained for use
by the warehouse. Index construction time, storage, and additional write cost are
excluded. Do not rebuild Gold during this benchmark.

Measured speedup: YES.
