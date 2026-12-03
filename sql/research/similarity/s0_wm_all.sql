-- S0 (all window): wallet x market participation from gold.agg_wallet_game, the same grain as the
-- Neo4j TRADED relationship (one row per wallet x market). Scope filter as in Phase B Q0.
-- The benchmark queries (s1 to s4) are appended to this CTE by pipeline/similarity/queries.py.
WITH wm AS (
    SELECT a.wallet_key, a.game_key
    FROM gold.agg_wallet_game a
    JOIN gold.dim_game g ON g.game_key = a.game_key
    WHERE g.season = %(season)s
      AND g.game_type = %(game_type)s
      AND g.week BETWEEN %(week_min)s AND %(week_max)s
)
