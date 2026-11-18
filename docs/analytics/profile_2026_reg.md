# Phase A: profile of 2026 REG trading activity

Status (2026-11-18): **approved and confirmed against Gold** (585 of 585 values, section 1.1). Scope: 2026 regular season, weeks 1 to 9, moneyline markets, taker fills only.

Reproduce: `python notebooks/trader_intelligence/phase_a_profile.py --source local` (or `--source gold` on RDS). Numbers: `docs/analytics/profile/summary_local.json`. Figures: `docs/analytics/profile/figures/`.

## 1. Data used, and why it can be trusted

The workspace cannot reach RDS, so this profile rebuilt gold's `fact_trade` rows from the local bronze trade pages, using silver's dedup key, gold's notional rounding, and gold's kickoff and week from the validated graph extract. Before any profiling, the rebuild had to match gold exactly:

| Check | Rebuilt | Gold | Result |
|---|---|---|---|
| Trades | 306,068 | 306,068 | match |
| Notional (exact decimal) | 210,299,871.376775 | 210,299,871.376775 | match |
| Wallets / games | 20,740 / 136 | 20,740 / 136 | match |
| Pregame trades | 98,663 | 98,663 | match |
| Wallet-game rows (trades, pregame trades, notional per row) | 100,442, 0 mismatches | 100,442 | match |

Trade-level fields outside those totals are price and timestamp. Building the Gold confirmation step exposed one difference: about 35% of bronze prices carry more than 6 decimals (for example `0.9199999996`), while silver and gold store `DECIMAL(7,6)` (`0.920000`). The local rebuild now rounds prices the same way. This changed only price-band shares (for example pregame BUYs below 0.35: 13.7% to 13.1%; at 0.65 or higher: 21.7% to 22.7%). No threshold decision changed.

### 1.1 Gold confirmation (required before Phase B)

Environment setup and the full command sequence are in `notebooks/trader_intelligence/README.md` (install `requirements-analysis.txt`, run the preflight, profile local and gold, confirm).

```bash
python notebooks/trader_intelligence/phase_a_profile.py --source gold   # read-only, writes summary_gold.json
python notebooks/trader_intelligence/phase_a_confirm.py                 # compares all 585 values with summary_local.json
```

`phase_a_confirm.py` passes only if every integer and string matches exactly and every float matches to a relative tolerance of 1e-9, and only if the gold summary records the database version (so a simulated file cannot pass). It writes `docs/analytics/profile/gold_confirmation.json`. A dry run with gold-typed inputs (decimals, 0/1 flags, timezone-naive timestamps, shuffled row order) passed after the price rounding fix; the real RDS run on 2026-11-18 returned `RESULT: CONFIRMED`.

## 2. Headline findings

1. **Extremely uneven activity.** The median wallet made 2 trades in 2 games for $33. The top 1% of wallets account for 85% of notional and 50% of trades (notional Gini 0.98).
2. **Most wallets are one-off.** 37% made a single trade, 50% traded one game, 63% were active in one week.
3. **Threshold of 3+ games and 5+ trades** keeps 6,041 wallets (29%) and 90% of trades and notional. That is the recommended analysis cohort.
4. **Two separate populations by timing.** 37% of wallets never traded before kickoff, and 37% only traded before kickoff. Pregame and in-game activity need separate features.
5. **SELLs are mostly in-game, and often near 1.0.** 85% of taker SELLs happen after kickoff, and 24% of those are at price 0.95 or higher. SELL activity is not the mirror of BUY activity, so keeping BUY and SELL separate is supported by the data.
6. **Signs of automation.** 11% of consecutive trades by the same wallet in the same game are in the same second; there is a visible spike at exactly 60 seconds. One wallet made 16,541 trades (5.4% of all trades, 180 per game, no SELLs).
7. **Ticket size measures scale, not style.** Median trade notional has Spearman 0.86 with total notional. It belongs in the activity-inclusive experiment, not the behaviour-focused one.
8. **Historical flag needed a correction.** "First seen before the first 2026 kickoff" gives 4,120 wallets, but 855 of them simply traded week 1 markets before kickoff. The corrected flag (an earlier trade in our dataset than the wallet's first in-scope trade) gives **3,265 wallets (15.7%)**, all at least 191 days earlier, so they are prior-season participants.

## 3. Wallet activity levels

![Activity CCDF](profile/figures/01_activity_ccdf.png)

| Per wallet | p25 | p50 | p75 | p90 | p99 | max |
|---|---|---|---|---|---|---|
| Trades | 1 | 2 | 7 | 19 | 157 | 16,541 |
| Games | 1 | 2 | 4 | 11 | 48 | 136 |
| Weeks active | 1 | 1 | 2 | 4 | 9 | 9 |
| Notional (USD) | 8 | 33 | 259 | 2,037 | 112,834 | 10.6M |
| Median trade notional (USD) | 4 | 10 | 49 | 250 | 5,642 | 417,216 |

The tails are close to straight lines on log-log axes: no natural break that separates "real traders" from noise. Any threshold is a choice, so Phase B keeps base features for all wallets and applies the cohort only to ratio, similarity, and clustering steps.

![Lorenz curves](profile/figures/02_lorenz.png)

**Implication for clustering:** raw scale features would dominate K-means and PCA. Log transforms and robust scaling are required in the activity-inclusive experiment.

## 4. Cohort eligibility

![Cohort grid](profile/figures/03_cohort_grid.png)

| Candidate cohort | Wallets | Share of trades | Share of notional | 3+ pregame games | 4+ weeks since entry | Active in weeks 1-5 and 6-9 |
|---|---|---|---|---|---|---|
| All | 20,740 | 100% | 100% | 3,869 | 16,801 | 3,947 |
| games >= 2 | 10,419 | 94.9% | 92.2% | 3,869 | 8,997 | 3,947 |
| **games >= 3 and trades >= 5** | **6,041** | **90.3%** | **90.1%** | 3,258 | 5,416 | 3,121 |
| games >= 5 and trades >= 10 | 3,586 | 84.0% | 85.6% | 2,225 | 3,311 | 2,230 |

**Recommended thresholds (for your approval):**

| Use | Rule | Wallets |
|---|---|---|
| Base features, descriptive dashboard | all wallets | 20,740 |
| Behavioural features and both clustering experiments | `n_games >= 3` and `n_trades >= 5` | 6,041 |
| Sensitivity check | `n_games >= 5` and `n_trades >= 10` | 3,586 |
| All-trade similarity | `n_games >= 3` | 7,367 |
| Pregame similarity | `n_games_pre >= 3` | 3,869 |
| Activity trend (R9) | first week <= 6 (4+ weeks observable) | 5,416 in cohort |
| Temporal stability comparison | active in weeks 1-5 and 6-9 | 3,121 in cohort |

Reasoning: moving from 3/5 to 5/10 drops 40% of the cohort but only 4.5 points of notional. 3/5 is the smallest rule where every ratio has at least a few observations; 5/10 shows whether results depend on that choice.

## 5. Missing values

![Missingness](profile/figures/04_missingness.png)

A feature is NULL when its denominator is zero. In the recommended cohort:

| Denominator | NULL share (all wallets) | NULL share (cohort) |
|---|---|---|
| Pregame trades (timing features) | 37% | 27% |
| Pregame BUYs (price-band features, D1) | 38% | 28% |
| Post-kickoff trades (Y6) | 37% | 13% |
| SELL trades (SELL-side features) | 63% | 38% |
| Within-game gaps (pace, bursts) | 55% | 14% |
| 2+ active weeks (return rate, gaps) | 63% | 15% |
| 3+ pregame games (pregame similarity) | 81% | 46% |

**Implications:**

- NULL here usually means "never did this", which is informative. Phase B should keep the NULL and add a has-activity indicator (for example `has_sell`, `has_pregame`), not fill with 0 or the mean.
- K-means and PCA cannot take NULLs. The clustering notebooks need an explicit rule: indicator plus a neutral fill, or a separate feature block per activity type. HDBSCAN has the same limitation. This is a methodology decision, not a data fix.
- Pregame similarity is undefined for almost half the cohort, so it is a feature for a sub-population, not a clustering input for everyone.

## 6. Timing and price

![Prices](profile/figures/06_prices.png)

![Timing](profile/figures/07_timing.png)

| Fact | Value |
|---|---|
| Pregame trades in the final hour / more than 24 h ahead | 23% / 31% |
| Median pregame trade | 7.7 h before kickoff |
| Post-kickoff trades, 99th percentile | 219 min after kickoff (essentially all in-game) |
| Pregame BUYs below 0.25 / below 0.35 | 4.4% / 13.1% |
| Pregame BUYs at 0.50+ / 0.65+ | 52.6% / 22.7% |
| Post-kickoff BUYs at 0.95+ | 5.4% |
| Post-kickoff SELLs at 0.95+ | 24.1% |

**Price cut-off recommendations:**

- `fav_cut = 0.50` is uninformative: one side of every game is at or above 0.50, so about half of all BUYs qualify by construction. Use **0.65**.
- `longshot_cut = 0.25` catches only 4.4% of pregame BUYs. Use **0.35**.
- `near_cert_cut = 0.95` is reasonable for both BUY and SELL; report 0.90 and 0.98 as sensitivity.
- Post-kickoff trades stop around 3.5 hours, so in-game and postgame are mostly the same bucket. Y6 does not need a game-end time.

## 7. Trade size, pace, and outliers

![Size and gaps](profile/figures/08_size_gaps.png)

- Trade notional: median $15, p99 $10,934, max $4.85M in one trade.
- Within-game gaps: 11% in the same second, 29% within 10 s, 44% within 60 s; a spike at exactly 60 s (1.5% of gaps).
- `burst_seconds = 60` would label 44% of gaps as bursts, which is too broad. Use **10 s** for bursts, and report 60 s as sensitivity.

Outliers (addresses shortened):

| Pattern | Example | Treatment |
|---|---|---|
| High-frequency taker | `0x84cf...2f63`: 16,541 trades, 92 games, 180 trades per game, median $15, no SELLs | Keep. Likely automated; this is a behaviour to find, not an error |
| Single-game whale | `0x5169...1842`: 8 trades, 1 game, 3.4% of all notional | Excluded from the cohort by `n_games >= 3`; still in descriptive views |
| Season-long large taker | `0x2c33...0563`: 676 trades, 122 games, all 9 weeks, 5.1% of notional, no SELLs | Keep |
| Wallets with 100+ trades per game | 7 wallets | Keep; robust scaling limits their pull |

No wallet looks like a data error. Removing outliers would remove the most distinctive behaviour, so the plan is transform and robust-scale, not trim.

## 8. Markets and similarity feasibility

![Markets](profile/figures/09_markets.png)

- Wallets per market: median 657 (310 pregame), range 187 to 1,938.
- The largest single wallet's share of a market's notional: median 16%, max 78%. Notional-based market features are fragile; count-based ones are safer.

Co-participation pairs (counted, never stored):

| Similarity cohort | Wallets | Pairs sharing 1+ | 2+ | 3+ |
|---|---|---|---|---|
| Pregame, 3+ pregame games | 3,869 | 2.68M | 1.16M | 0.58M |
| All trades, 3+ games | 7,367 | 10.9M | 5.66M | 3.29M |

This confirms the decision not to materialize pairs in Neo4j: even the pregame cohort has over a million pairs with 2+ shared markets. Per-wallet top-k summaries are the right output.

## 9. Retention

![Retention](profile/figures/05_retention.png)

- Entry cohorts shrink from 4,827 (week 1) to about 1,200 to 1,500 for weeks 7 to 9.
- Week 1 and week 2 entrants return most often (38% and 33% the next week; 17% of week 1 entrants are still active in week 9). Entrants from weeks 3 to 8 return at 17% to 23% the next week.
- 27% of wallets were active in week 8 or 9, so their recency is censored.

**Implication:** entry week is strongly tied to retention, so `first_week` must stay a stratifier and not become a clustering input, or clusters will mostly reflect when a wallet arrived.

## 10. Scale leakage (input to the two clustering experiments)

![Scale leakage](profile/figures/10_scale_leakage.png)

Spearman correlation with scale, in the recommended cohort:

| Candidate behaviour feature | Highest correlation with scale | Assignment |
|---|---|---|
| Median trade notional | 0.86 (log notional) | **Scale.** Activity-inclusive only |
| Weeks active | 0.68 (games) | **Scale.** Behaviour-focused uses `active_week_ratio` instead |
| Two-sided game share | 0.47 (log trades) | Behaviour, but report its scale correlation |
| Trades per game | 0.45 (log trades) | Behaviour (intensity), report correlation |
| Pregame, SELL, round-trip shares | 0.21 or less | Behaviour |

## 11. Decisions (approved 2026-11-18)

1. All wallets kept for descriptive analysis; clustering cohort `n_games >= 3` and `n_trades >= 5`, with `5 / 10` as sensitivity.
2. Price cut-offs: favourite 0.65, longshot 0.35, near-certain 0.95 (0.90 and 0.98 as sensitivity).
3. Burst threshold 10 s (60 s as sensitivity).
4. NULL kept, plus has-activity indicators; each clustering notebook declares its own fill rule.
5. Corrected historical flag `seen_in_prior_seasons`.
6. Outliers and raw values preserved; no trimming.
7. Both clustering experiments maintained (activity-inclusive and behaviour-focused).
8. Remaining gate: Gold confirmation (1.1).

## 12. Limitations of this profile

- Built from a local rebuild that matches gold on every reconciled total and every wallet-game row, with prices rounded as gold stores them. Confirmed against Gold on 2026-11-18 (1.1).
- Weeks 1 to 9 only. Retention and stability numbers will change as the season grows.
- Taker fills only. Wallets that mainly post limit orders are under-represented in every number here.
