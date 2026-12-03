-- S2 neighbours: SQL equivalent of Cypher C1 (top-k neighbours, same ordering and tie-breaks).
-- String sort keys use CAST(... AS BINARY): byte (code point) order, the same as Neo4j and Python.
-- The gold columns use a case- and accent-insensitive collation that sorts '_' before letters, so
-- '2026_03_LA_DEN' would sort before '2026_03_LAC_BUF' in MySQL but after it in Neo4j.
SELECT w.proxy_wallet AS neighbour, p.shared, p.d_o, p.j AS jaccard
FROM pairs p
JOIN gold.dim_wallet w ON w.wallet_key = p.wallet_key
ORDER BY p.j DESC, p.shared DESC, CAST(w.proxy_wallet AS BINARY)
LIMIT %(k)s
