-- S4 neighbour markets: SQL equivalent of Cypher C3 (markets traded by the top-k neighbours).
-- String sort keys use CAST(... AS BINARY): byte (code point) order, the same as Neo4j and Python.
-- The gold columns use a case- and accent-insensitive collation that sorts '_' before letters, so
-- '2026_03_LA_DEN' would sort before '2026_03_LAC_BUF' in MySQL but after it in Neo4j.
, top_n AS (
    SELECT p.wallet_key
    FROM pairs p
    JOIN gold.dim_wallet w ON w.wallet_key = p.wallet_key
    ORDER BY p.j DESC, p.shared DESC, CAST(w.proxy_wallet AS BINARY)
    LIMIT %(k)s
)
SELECT g.game_id, g.week, COUNT(*) AS neighbours,
       MAX(CASE WHEN wm.game_key IN (SELECT game_key FROM mine) THEN 1 ELSE 0 END) AS wallet_traded
FROM top_n t
JOIN wm ON wm.wallet_key = t.wallet_key
JOIN gold.dim_game g ON g.game_key = wm.game_key
GROUP BY g.game_id, g.week
ORDER BY neighbours DESC, g.week, CAST(g.game_id AS BINARY)
