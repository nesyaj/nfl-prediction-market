// C2s pair summary: overlap of two wallets in the window (degrees, shared, only-one counts, Jaccard).
// Parameters: $wallet, $other, $window ('pre' or 'all').
MATCH (a:Trader {proxy_wallet: $wallet})
MATCH (b:Trader {proxy_wallet: $other})
WITH COLLECT { MATCH (a)-[r:TRADED]->(m:Market) WHERE $window = 'all' OR r.pre_trades > 0
               RETURN m.condition_id } AS ma,
     COLLECT { MATCH (b)-[r:TRADED]->(m:Market) WHERE $window = 'all' OR r.pre_trades > 0
               RETURN m.condition_id } AS mb
WITH ma, mb, size([x IN ma WHERE x IN mb]) AS shared
RETURN size(ma) AS d_a, size(mb) AS d_b, shared,
       size(ma) - shared AS only_a, size(mb) - shared AS only_b,
       CASE WHEN shared = 0 THEN 0.0 ELSE toFloat(shared) / (size(ma) + size(mb) - shared) END AS jaccard
