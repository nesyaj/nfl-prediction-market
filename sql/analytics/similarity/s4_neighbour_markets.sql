-- S4 neighbour markets: SQL equivalent of Cypher C3 (markets traded by the top-k neighbours).
, top_n AS (
    SELECT p.wallet_key
    FROM pairs p
    JOIN gold.dim_wallet w ON w.wallet_key = p.wallet_key
    ORDER BY p.j DESC, p.shared DESC, w.proxy_wallet
    LIMIT %(k)s
)
SELECT g.game_id, g.week, COUNT(*) AS neighbours,
       MAX(CASE WHEN wm.game_key IN (SELECT game_key FROM mine) THEN 1 ELSE 0 END) AS wallet_traded
FROM top_n t
JOIN wm ON wm.wallet_key = t.wallet_key
JOIN gold.dim_game g ON g.game_key = wm.game_key
GROUP BY g.game_id, g.week
ORDER BY neighbours DESC, g.week, g.game_id
