// C1 neighbours: a wallet's top-k most similar cohort wallets by participation Jaccard (D-028).
// Parameters: $wallet, $window ('pre' or 'all'), $min_degree, $k.
// Window 'pre' counts a market only when the wallet has pregame trades in it (pre_trades > 0).
// Both wallets must be in the cohort (at least $min_degree markets in the window).
// Read-only. Shared markets do not mean the wallets traded with each other (taker fills only).
MATCH (me:Trader {proxy_wallet: $wallet})-[a:TRADED]->(m:Market)
WHERE $window = 'all' OR a.pre_trades > 0
WITH me, collect(m) AS mine, count(m) AS d_me
WHERE d_me >= $min_degree
UNWIND mine AS m
MATCH (m)<-[b:TRADED]-(o:Trader)
WHERE o <> me AND ($window = 'all' OR b.pre_trades > 0)
WITH d_me, o, count(*) AS shared
WITH d_me, o, shared,
     COUNT { (o)-[r:TRADED]->() WHERE $window = 'all' OR r.pre_trades > 0 } AS d_o
WHERE d_o >= $min_degree
RETURN o.proxy_wallet AS neighbour, shared, d_o,
       toFloat(shared) / (d_me + d_o - shared) AS jaccard
ORDER BY jaccard DESC, shared DESC, neighbour
LIMIT $k
