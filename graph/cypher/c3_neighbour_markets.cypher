// C3 neighbour markets: markets traded by a wallet's top-k neighbours (C1), with how many neighbours
// traded each and whether the wallet itself traded it. Descriptive only, never a recommendation.
// Parameters: $wallet, $window ('pre' or 'all'), $min_degree, $k.
MATCH (me:Trader {proxy_wallet: $wallet})-[a:TRADED]->(m:Market)
WHERE $window = 'all' OR a.pre_trades > 0
WITH me, collect(m) AS mine, count(m) AS d_me
WHERE d_me >= $min_degree
UNWIND mine AS m
MATCH (m)<-[b:TRADED]-(o:Trader)
WHERE o <> me AND ($window = 'all' OR b.pre_trades > 0)
WITH mine, d_me, o, count(*) AS shared
WITH mine, d_me, o, shared,
     COUNT { (o)-[r:TRADED]->() WHERE $window = 'all' OR r.pre_trades > 0 } AS d_o
WHERE d_o >= $min_degree
WITH mine, o, shared, toFloat(shared) / (d_me + d_o - shared) AS j
ORDER BY j DESC, shared DESC, o.proxy_wallet
LIMIT $k
MATCH (o)-[r2:TRADED]->(m2:Market)-[:FOR_GAME]->(g:Game)
WHERE $window = 'all' OR r2.pre_trades > 0
WITH g, m2, mine, count(DISTINCT o) AS neighbours
RETURN g.game_id AS game_id, g.week AS week, neighbours, m2 IN mine AS wallet_traded
ORDER BY neighbours DESC, week, game_id
