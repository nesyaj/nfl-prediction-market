-- S2 neighbours: SQL equivalent of Cypher C1 (top-k neighbours, same ordering and tie-breaks).
SELECT w.proxy_wallet AS neighbour, p.shared, p.d_o, p.j AS jaccard
FROM pairs p
JOIN gold.dim_wallet w ON w.wallet_key = p.wallet_key
ORDER BY p.j DESC, p.shared DESC, w.proxy_wallet
LIMIT %(k)s
