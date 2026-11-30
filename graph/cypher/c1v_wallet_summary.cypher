// C1v wallet summary: every Python similarity metric for one wallet (cross-engine validation, VC4).
// Parameters: $wallet, $window ('pre' or 'all'), $min_degree, $min_shared, $tau, $k.
// Same definitions as pipeline/similarity/metrics.py:
//   max_jaccard, topk_jaccard (divided by k even if fewer than k wallets share a market = zeros included),
//   n_share_any, coparticipants (shared >= min_shared), n_neighbours (J >= tau and shared >= min_shared),
//   n_identical (same market set).
// Returns no row if the wallet is outside the cohort or no cohort wallet shares a market.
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
WITH d_me, shared, d_o, toFloat(shared) / (d_me + d_o - shared) AS j
ORDER BY j DESC
WITH d_me,
     collect(j) AS js,
     count(*) AS n_share_any,
     sum(CASE WHEN shared >= $min_shared THEN 1 ELSE 0 END) AS coparticipants,
     sum(CASE WHEN j >= $tau AND shared >= $min_shared THEN 1 ELSE 0 END) AS n_neighbours,
     sum(CASE WHEN shared = d_me AND d_o = d_me THEN 1 ELSE 0 END) AS n_identical
RETURN d_me AS degree,
       js[0] AS max_jaccard,
       reduce(s = 0.0, x IN js[0..$k] | s + x) / $k AS topk_jaccard,
       n_share_any, coparticipants, n_neighbours, n_identical
