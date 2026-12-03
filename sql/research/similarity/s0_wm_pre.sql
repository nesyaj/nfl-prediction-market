-- S0 (pre window): wallet x market rows with at least one pregame trade. Gold has no pregame split at
-- the wallet x market grain, so this aggregates gold.fact_trade (a different storage grain from the
-- Neo4j TRADED relationship; reported separately in the benchmark, D-028). No gold schema change.
WITH wm AS (
    SELECT ft.wallet_key, ft.game_key
    FROM gold.fact_trade ft
    JOIN gold.dim_game g ON g.game_key = ft.game_key
    WHERE g.season = %(season)s
      AND g.game_type = %(game_type)s
      AND g.week BETWEEN %(week_min)s AND %(week_max)s
      AND ft.is_pregame = 1
    GROUP BY ft.wallet_key, ft.game_key
)
