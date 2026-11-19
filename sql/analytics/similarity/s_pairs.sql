-- Pairs for one wallet: every cohort wallet sharing at least one market with it, with shared count,
-- both degrees, and Jaccard as DOUBLE (same definition as Cypher C1 and pipeline/similarity/metrics.py).
, me AS (
    SELECT w.wallet_key FROM gold.dim_wallet w WHERE w.proxy_wallet = %(wallet)s
),
mine AS (
    SELECT wm.game_key FROM wm JOIN me ON me.wallet_key = wm.wallet_key
),
d_me AS (
    SELECT COUNT(*) AS d FROM mine
),
shared AS (
    SELECT wm.wallet_key, COUNT(*) AS shared
    FROM wm
    JOIN mine ON mine.game_key = wm.game_key
    WHERE wm.wallet_key <> (SELECT wallet_key FROM me)
    GROUP BY wm.wallet_key
),
cand AS (
    SELECT s.wallet_key, s.shared, COUNT(*) AS d_o
    FROM shared s
    JOIN wm ON wm.wallet_key = s.wallet_key
    GROUP BY s.wallet_key, s.shared
),
pairs AS (
    SELECT c.wallet_key, c.shared, c.d_o, d.d AS d_me,
           CAST(c.shared AS DOUBLE) / (d.d + c.d_o - c.shared) AS j
    FROM cand c
    CROSS JOIN d_me d
    WHERE d.d >= %(min_degree)s
      AND c.d_o >= %(min_degree)s
)
