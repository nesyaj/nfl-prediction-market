# Q3 summary-table optimization

Run ID: sql_optimization_20261203T211110Z_c17911
UTC: 2026-12-03T21:11:10.692565+00:00
MySQL: 8.4.11; season: 2025; identical result rows: 285.

| Query | Median client time (ms), 6 runs |
|---|---|
| Before: fact_trade | 9143.399 |
| After: agg_wallet_game | 1633.944 |

Before / after ratio: 5.596x. A ratio below 1 means no speedup.

Raw timings (ms): {'before': [9617.806291207671, 9170.676457695663, 9116.122375242412, 9096.082833595574, 9233.067000284791, 9076.24233327806], 'after': [1897.8945836424828, 1629.3066665530205, 1624.531832523644, 1651.7037497833371, 1638.580832630396, 1625.7843747735023]}

See before_explain.txt and after_explain.txt for actual server iterator times,
rows, and loops. Client timings include network and result transfer; the plans
are single executions and not averaged. Both queries used one read-only snapshot.
The summary already exists and is refreshed by the Gold build. This comparison
excludes its storage and refresh cost, and applies only to all-trades game totals,
not pregame slices. Do not rebuild Gold during this benchmark.
