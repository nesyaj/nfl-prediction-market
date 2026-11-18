-- Q7 wallet_close_drift: one row per wallet with qualifying pregame BUYs. Inputs for the
-- descriptive-only D3 close_drift_prob = sum(v * (close implied prob - price)) / sum(v).
-- Close implied prob comes from gold.fact_checkpoint_price (checkpoint_label = 'close').
-- Parameter: close_drift_min_minutes (plus Q0 scope). Price movement only; not profit.
SELECT st.proxy_wallet,
       COUNT(*)                                                 AS n_close_drift_buys,
       SUM(st.notional_usd)                                     AS close_drift_notional_usd,
       SUM(st.notional_usd * (cp.implied_prob - st.price))      AS close_drift_weighted_usd
FROM scope_trades st
JOIN gold.fact_checkpoint_price cp
  ON cp.outcome_key = st.outcome_key
 AND cp.checkpoint_label = 'close'
WHERE st.is_pregame = 1
  AND st.side = 'BUY'
  AND st.minutes_before_kickoff > %(close_drift_min_minutes)s
  AND cp.implied_prob IS NOT NULL
GROUP BY st.proxy_wallet
