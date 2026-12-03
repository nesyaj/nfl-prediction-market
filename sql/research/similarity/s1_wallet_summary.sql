-- S1 wallet summary: SQL equivalent of Cypher C1v (all seven similarity metrics for one wallet).
-- No row when the wallet is outside the cohort or no cohort wallet shares a market (same as C1v).
, ranked AS (
    SELECT p.*, ROW_NUMBER() OVER (ORDER BY p.j DESC) AS rn FROM pairs p
)
SELECT MIN(d_me)                                                              AS degree,
       MAX(j)                                                                 AS max_jaccard,
       SUM(CASE WHEN rn <= %(k)s THEN j ELSE 0 END) / %(k)s                   AS topk_jaccard,
       COUNT(*)                                                               AS n_share_any,
       SUM(CASE WHEN shared >= %(min_shared)s THEN 1 ELSE 0 END)              AS coparticipants,
       SUM(CASE WHEN j >= %(tau)s AND shared >= %(min_shared)s THEN 1 ELSE 0 END) AS n_neighbours,
       SUM(CASE WHEN shared = d_me AND d_o = d_me THEN 1 ELSE 0 END)          AS n_identical
FROM ranked
HAVING COUNT(*) > 0
