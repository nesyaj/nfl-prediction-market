-- Q0 scope_trades: the ONLY scope filter and join logic for the trader feature library.
-- Every other query in this folder is appended to this CTE by pipeline/features/queries.py.
-- Grain: one taker fill. Parameters: season, game_type, week_min, week_max.
-- Gold surrogate keys are used only inside these joins (D-026); outputs carry source IDs.
WITH scope_trades AS (
    SELECT w.proxy_wallet,
           w.first_seen_utc,
           g.game_id,
           g.week,
           g.kickoff_utc,
           ft.outcome_key,
           o.is_home_team,
           o.is_winner,
           bt.team_code,
           ft.side,
           ft.size_shares,
           ft.price,
           ft.notional_usd,
           ft.traded_at_utc,
           ft.minutes_before_kickoff,
           ft.is_pregame,
           ft.offset_key
    FROM gold.fact_trade ft
    JOIN gold.dim_game    g  ON g.game_key    = ft.game_key
    JOIN gold.dim_outcome o  ON o.outcome_key = ft.outcome_key
    JOIN gold.dim_wallet  w  ON w.wallet_key  = ft.wallet_key
    JOIN gold.dim_team    bt ON bt.team_key   = o.team_key
    WHERE g.season = %(season)s
      AND g.game_type = %(game_type)s
      AND g.week BETWEEN %(week_min)s AND %(week_max)s
)
