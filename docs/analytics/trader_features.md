# Trader intelligence: feature catalog and research plan

Status (2026-11-18): **v2.1. Phase A and Phase B approved.** Phase A confirmed against Gold (585 of 585 values); Phase B gold run validated (67 of 67) and matches the local build except one documented descriptive column (`pipeline/features/README.md`). Clustering research notebooks 02 to 07 are built (Package 3, D-031, `persona_discovery.md`); no cluster solution is final and no persona is named. Community notebooks 08 and 09 are built and approved (Package 4 closed, D-032, `communities.md`); no community is named or interpreted. Similarity and community analysis are independent workstreams, not part of the Phase B dataset. Phase C (participation similarity, D-028 and D-029) is complete and validated on Gold; its authoritative definitions and results are in `docs/analytics/similarity.md`, which supersedes section 4.2 where they differ.

Research question: **can we identify distinct types of prediction market traders based solely on their observed trading behavior?**

Personas are not predefined. They may be named only after clustering, from what the clusters show.

### Changes from v1

| Area | v1 | v2 |
|---|---|---|
| BUY and SELL | SELL of team A counted as exposure toward team B ("directional notional") | Removed. BUY and SELL are measured separately everywhere. Nothing is described as holdings or exposure |
| Similarity | Pregame only by default | Every similarity feature computed twice: `_pre` and `_all` |
| Clustering inputs | One Y/N flag | Two experiments: activity-inclusive (`A`) and behaviour-focused (`B`), which excludes absolute scale |
| Similarity in clustering | Inputs | Excluded from both experiments so communities and behavioural clusters stay independent and comparable |
| Temporal instability | Below 0.3 flagged as noise | Reported as a possible behavioural finding (drift); never an automatic exclusion |
| Historical flag | `first_seen_utc < first 2026 kickoff` | `first_seen_utc < wallet's first in-scope trade`. The v1 rule miscounted 855 wallets (profile, section 2) |
| Price and burst cut-offs | 0.50 / 0.25 / 0.95, 60 s | Proposed from profile: 0.65 / 0.35 / 0.95, 10 s |
| Units and supports | Mixed | Every feature has a unit and every ratio names its support column |
| Outputs | Local; S3 optional | Local and S3, with access controls and a reproducibility manifest |

---

## 1. Ground rules

### 1.1 What the data can and cannot say

| We observe | We do not observe | Consequence |
|---|---|---|
| Taker fills (D-020): the wallet crossed the spread | Maker fills, transfers, splits, merges, redemptions | "Trading style" means **taker style**. Wallets that mainly post limit orders are under-represented |
| Side, shares, price, time, token | Positions held before the season or acquired as maker | No feature describes holdings or exposure. A taker SELL may close a position we never saw open |
| Settlement price per token | Fees, payouts, balances | No P&L, ROI, or skill feature. Outcome-linked metrics are descriptive only (4.6) |
| One proxy wallet address | The person or program behind it | A wallet is not a person. We never state intent |

Wording rule for every feature name, chart, and dashboard label: "taker BUY notional", "SELL trade share", "pregame trade share". Never "position", "exposure", "bet", "profit", "belief", "conviction", or "strategy".

**BUY and SELL are kept apart.** A taker SELL of team A is not converted into activity "toward" team B, and BUY and SELL amounts are never netted into a single directional number. Where a feature compares the two, it does so within one token and calls the result traded flow.

### 1.2 Scope, cohorts, and parameters

| Parameter | Value | Source |
|---|---|---|
| `season`, `game_type` | 2026, `REG` | approved scope |
| `week_min`, `week_max` | 1, 9 | gold contains weeks 1 to 9 |
| Scope filter | Applied once, in Q0, to every query. Every feature, support count, and cohort rule is computed inside the same scope | fixes v1 inconsistency (R10 and S8 read outside it) |
| Analysis cohort | `n_games >= 3` and `n_trades >= 5` (6,041 wallets); sensitivity `>= 5` and `>= 10` (3,586) | profile section 4, approved 2026-11-18 |
| Cohort basis | Computed on **all** in-scope trades (both windows), never per window | so `_pre` and `_all` features describe the same wallets |
| Similarity cohorts | `_all`: `n_games >= 3` (7,367). `_pre`: `n_games_pre >= 3` (3,869) | profile section 8 |
| `fav_cut`, `longshot_cut`, `near_cert_cut` | 0.65, 0.35, 0.95 | profile section 6, approved 2026-11-18 |
| `burst_seconds` | 10 (sensitivity 60) | profile section 7, approved 2026-11-18 |
| `sim_min_shared`, `sim_k`, `sim_tau` | 3, 5, 0.5 (`min_shared` was 2 before D-028) | `pipeline/similarity/params.py`; sensitivity in Phase C |
| Price precision | Price thresholds are applied to gold `DECIMAL(7,6)` prices in SQL (exact). Any Python comparison rounds to 6 decimals first | 35% of raw bronze prices have more than 6 decimals (profile 1) |
| Population | All wallets for descriptive features; the cohort only for clustering inputs. Outliers and raw values preserved | approved 2026-11-18 |

### 1.3 Units and support counts

| Unit | Meaning |
|---|---|
| `count` | integer count |
| `USD` | notional in USDC, `size_shares * price` |
| `share` | ratio in [0, 1] |
| `prob` | probability points in [-1, 1] (price differences) |
| `min`, `sec`, `days`, `weeks` | time |
| `index` | dimensionless score with the stated range |

Every ratio has a **support column**: the denominator count that must be positive for the value to exist. The feature is NULL when its support is 0, and the support column is always written next to it. Support columns used below:

`n_trades`, `n_games`, `n_buy`, `n_sell`, `n_pre`, `n_post`, `n_pre_buy`, `n_pre_sell`, `n_post_buy`, `n_post_sell`, `n_gaps` (consecutive same-wallet same-game pairs), `weeks_active`, `eligible_weeks` (`week_max - first_week + 1`), `n_games_pre`.

### 1.4 Notation

For wallet `w`: `T` = its in-scope trades; `T_buy`, `T_sell` = by side; `T_pre`, `T_post` = by window (`pre` = `ft.is_pregame = 1`, strictly before NFLverse kickoff). `G` = games traded, `K` = active weeks. For trade `t`: `s` shares, `p` price, `v = s * p` notional (USD), `m` = `ft.minutes_before_kickoff` (negative after kickoff), `team(t)` = team the token backs.

---

## 2. Architecture

### 2.1 Where each metric is calculated (approved)

| Metric type | Engine | Why |
|---|---|---|
| Counts, sums, conditional shares, price bands, timing (pillars 1, 3, 4) | **MySQL** (gold, read-only) | Single-wallet aggregates over `fact_trade` |
| Medians, CV, slopes, streaks, entropy normalisation | **Python (pandas)** on MySQL output | MySQL 8 has no median or percentile functions; clearer and testable in Python |
| Bulk similarity summaries (pillar 2) | **Python (scipy sparse)** on the wallet x market matrix from MySQL | Per-wallet top-k summaries only; pairs are never stored |
| One wallet's neighbours, pair comparison, neighbour markets | **Neo4j** (Cypher, live) | Multi-hop pattern from one start node |
| Community detection (pillar 5, later) | **Neo4j Aura Graph Analytics** session, or igraph | Independent of behavioural clustering (section 7) |

### 2.2 Pipeline (proposed, not built)

```text
gold (RDS, read-only, consistent snapshot)
  -> sql/analytics/features/Q0..Q7.sql      parameterized query library
  -> pipeline/features/extract.py           runs Q1..Q7 in one READ ONLY transaction
  -> pipeline/features/derive.py            pure functions: ratios, medians, streaks, entropy
  -> data/local/features/<run_id>/
       wallet_features.parquet              one row per wallet: raw features + support columns + indicators
       registry.json                        feature definitions, units, supports, experiment sets (copy of the registry used)
       manifest.json                        written last (2.4)
  -> s3://nfl-polymarket-2026/Features/trader/<run_id>/   same three files, after validation (2.4)
Neo4j (already loaded)
  -> graph/cypher/C1..C3.cypher             parameterized ego queries
```

Phase C (D-028) is a separate pipeline: `pipeline/similarity/` writes `data/local/similarity/<run_id>/`, never `wallet_features.parquet`. See `docs/analytics/similarity.md`.

- **Feature registry** (`pipeline/features/registry.py`): name, pillar, definition, unit, support column, valid range, source query, experiment set (`A`, `B`, `D`, or none), interpretation text. Notebooks select inputs from it; the dashboard reads tooltips from it.
- **Raw features only.** Transforms, scaling, imputation, and feature selection happen inside each analysis notebook and are recorded there.
- **NULL plus indicator.** Undefined values stay NULL; each activity type also gets a 0/1 indicator (`has_pre`, `has_post`, `has_sell`, `has_gaps`, `has_multi_week`) because "never did this" is itself behaviour (profile section 5).

### 2.3 Downstream consumers

| Consumer | Uses |
|---|---|
| Analysis notebooks (section 7) | `wallet_features.parquet` by `run_id`; never query databases directly |
| Streamlit (later) | Feature values with cohort percentiles, registry text, live Neo4j ego network (C1) |

### 2.4 Reproducibility and S3 access

Every run is identified by `run_id` and is immutable once validated.

`manifest.json` (written last) records: `run_id`, status, git commit, registry version, all parameters (1.2), gold reference totals at extract time, row counts, validation results (section 5), SHA-256 of each file, and an order-independent content hash of the parquet (same method as `pipeline/graph/repeatability.py`). A rerun on unchanged gold must reproduce the content hash (V8).

S3 publication rules:

| Control | Rule |
|---|---|
| Location | `s3://nfl-polymarket-2026/Features/trader/<run_id>/`; never overwrite an existing `run_id` |
| What is uploaded | Only runs whose manifest says `validated` |
| Content | `proxy_wallet` plus features. No pseudonyms or profile fields (gold PII rule). Addresses are public on-chain identifiers but are still treated as pseudonymous data and not published outside the team |
| Bucket access | Private bucket, S3 Block Public Access on, no public or cross-account policies, no presigned links shared outside the team |
| IAM | Team members read `Features/*`; one writer role or profile (`nfl-project`) writes; no delete permission (matches the existing bronze policy, D-023) |
| Encryption and history | Default server-side encryption; bucket versioning on |
| Local copies | `data/` stays gitignored; feature files are never committed |

These settings must be checked against the actual bucket before the first upload; this workspace cannot see the AWS configuration.

---

## 3. Reusable query library

All MySQL templates start from one scope CTE and use PyMySQL named parameters (`%(season)s`), the same style as `pipeline/graph/extract.py`. Gold surrogate keys appear only inside joins; outputs carry `proxy_wallet`, `game_id`, `team_code` (D-026).

| ID | Output grain | Purpose | Main gold columns |
|---|---|---|---|
| **Q0** `scope_trades` (CTE) | trade | The only scope filter and join logic | `fact_trade.*`; `dim_game.season, game_type, week, kickoff_utc`; `dim_outcome.is_home_team, team_key, settlement_price, is_winner`; `dim_wallet.proxy_wallet`; `dim_team.team_code` |
| **Q1** `wallet_activity` | wallet | Counts and sums by side x window, price bands, final hour, early, near-certain; all support columns | Q0 |
| **Q2** `wallet_game` | wallet x game | Trades, notional, BUY and SELL shares per token, tokens traded, first/last time | Q0 |
| **Q3** `wallet_week` | wallet x week | Trades, notional, games | Q0 |
| ~~Q4~~ | | Folded into Q2 in the build: Q2 carries the team of each token, so team-by-side sums come from Q2 | |
| **Q5** `market_context` | game x window | Wallets per market for `pre` and `all`, notional, kickoff slot inputs, close implied probability per token | Q0, `fact_checkpoint_price` (`checkpoint_label = 'close'`) |
| **Q6** `trade_sequence` | trade | `LAG(traded_at_utc)` per wallet and game | Q0, window functions |
| **Q7** `buy_vs_close` | trade | Pregame BUYs joined to the close implied probability of the same token | Q0, `fact_checkpoint_price` |

```sql
WITH scope_trades AS (
  SELECT w.proxy_wallet, g.game_id, g.week, g.kickoff_utc,
         o.is_home_team, o.settlement_price, o.is_winner, bt.team_code,
         ft.side, ft.size_shares, ft.price, ft.notional_usd,
         ft.traded_at_utc, ft.minutes_before_kickoff, ft.is_pregame, ft.offset_key
  FROM gold.fact_trade ft
  JOIN gold.dim_game    g  ON g.game_key    = ft.game_key
  JOIN gold.dim_outcome o  ON o.outcome_key = ft.outcome_key
  JOIN gold.dim_wallet  w  ON w.wallet_key  = ft.wallet_key
  JOIN gold.dim_team    bt ON bt.team_key   = o.team_key
  WHERE g.season = %(season)s AND g.game_type = %(game_type)s
    AND g.week BETWEEN %(week_min)s AND %(week_max)s
)
```

Neo4j templates (parameters `$wallet`, `$window` in {`pre`, `all`}, `$week_min`, `$week_max`, `$min_shared`, `$k`):

| ID | Purpose | Pattern |
|---|---|---|
| **C1** `ego_neighbours` | Top-k wallets sharing markets with one wallet: shared count, Jaccard (Adamic-Adar removed, D-028). Validation variant C1v reproduces every Python similarity metric (`similarity.md` section 6) | `(me:Trader {proxy_wallet:$wallet})-[a:TRADED]->(m)<-[b:TRADED]-(o:Trader)`; `pre` requires `a.pre_trades > 0 AND b.pre_trades > 0`; week filter via `(m)-[:FOR_GAME]->(g:Game)` |
| **C2** `pair_detail` | Two wallets side by side in shared markets: BUY and SELL shares per token, timing | Two TRADED edges into the same Market |
| **C3** `neighbour_markets` | Markets traded by `me`'s neighbours that `me` did not trade | C1, then `(o)-[:TRADED]->(m2) WHERE NOT (me)-[:TRADED]->(m2)` |

Nothing writes. Pairs exist only in query results.

---

## 4. Feature catalog

**How to read the tables.** Source: `ft` = `gold.fact_trade`, `g` = `gold.dim_game`, `o` = `gold.dim_outcome`, `w` = `gold.dim_wallet`, `cp` = `gold.fact_checkpoint_price`. Unit in brackets. **Support** = column that must be positive (otherwise NULL). Validation codes V1 to V10 are in section 5.

**Set** (which clustering experiment may use the feature, section 7.2):

- `AB`: both experiments (scale-free behaviour).
- `A`: activity-inclusive only (absolute scale).
- `D`: descriptive only (never a clustering input).
- `S`: stratifier or label (used to split or colour results, never an input).
- `G`: graph and similarity analysis (excluded from both experiments to keep communities independent).

All `AB` assignments are provisional until V10 (scale leakage) is run in Phase D.

### 4.0 Activity base and indicators

| ID | Feature | Interpretation | Definition [unit] | Support | Source | Approach | Limitations | Validation | Set |
|---|---|---|---|---|---|---|---|---|---|
| A1 | `n_trades` | How often the wallet takes liquidity | `|T|` [count] | none | `ft` rows | Q1 `COUNT(*)` | One order can fill as several trades | V1 (sum 306,068), V3 | A |
| A2 | `n_games` | Breadth of participation | `|G|` [count] | none | `g.game_id` | Q1 `COUNT(DISTINCT)` | Moneyline only, 1 market per game | V1 (sum 100,442), V7 (TRADED degree) | A |
| A3 | `buy_notional_usd`, `sell_notional_usd` | Scale of taker BUY and SELL activity, kept separate | `sum v` over `T_buy`; over `T_sell` [USD] | none | `ft.notional_usd, side` | Q1 | Notional is not money at risk and not profit | V1 (sum of both = gold notional), V3 | A |
| A4 | `trades_per_game` | Depth of activity within a game | `n_trades / n_games` [count] | `n_games` | derived | Python | Split fills inflate it; Spearman 0.45 with log trades in profile | V2 (>= 1), V10 | AB |
| A5 | `median_trade_notional` | Typical ticket size | median of `v` over `T` [USD] | `n_trades` | `ft.notional_usd` | Q6 rows, Python | Spearman 0.86 with total notional: a scale measure | V3, V10 | A |
| A6 | `active_span_days` | Length of engagement in the season | `max - min traded_at_utc` [days] | `n_trades` | `ft.traded_at_utc` | Q1, Python | Right-censored at `week_max` | V2 | S |
| A7 | `game_coverage_rate` | Selectivity among games available in the weeks the wallet was active | `n_games / |{games in scope with week in K}|` [share] | `weeks_active` | `g.game_id, g.week` | Q3 + Q5, Python | "Available" ignores kickoff overlap and attention | V2 | AB |
| A8 | `has_pre`, `has_post`, `has_sell`, `has_gaps`, `has_multi_week` | Whether the wallet ever did each kind of activity | `n_pre > 0`, `n_post > 0`, `n_sell > 0`, `n_gaps > 0`, `weeks_active > 1` [0/1] | none | Q1 | Q1 | Binary; carries the information that NULL features would lose | V4 (each indicator = 0 exactly where its features are NULL) | AB |

### 4.1 Pillar 1: Specialization

| ID | Feature | Interpretation | Definition [unit] | Support | Source | Approach | Limitations | Validation | Set |
|---|---|---|---|---|---|---|---|---|---|
| S1 | `team_buy_hhi` | Concentration of BUY activity on a few teams' tokens | `sum_team (b_team / sum b)^2`, `b_team` = BUY notional on tokens backing that team [index, 1/32 to 1] | `n_buy` | `ft.side, notional_usd`, `o.team_key` | Q2, Python | Few-game wallets look concentrated by construction (2 teams per game) | V2, V3, V5 | AB |
| S2 | `team_sell_hhi` | Concentration of SELL activity on a few teams' tokens | as S1 over SELL notional [index] | `n_sell` | as S1 | Q2, Python | NULL for 38% of the cohort | V2, V4 | AB |
| S3 | `team_buy_entropy_norm` | Spread of BUY activity over the teams the wallet could have bought | `H(b) / ln(n_teams_available)`, `n_teams_available` = distinct teams in the wallet's games [index, 0 to 1] | `n_buy`, `n_games >= 1` | as S1 | Q2 + Q5, Python | Normalising by available teams (not 32) avoids penalising narrow wallets; overlaps S1 | V2, V6 vs S1 | AB |
| S4 | `top_buy_team_share` / `top_buy_team_code` | How much BUY activity goes to one team's token, and which | max of `b_team / sum b` [share] / argmax [label] | `n_buy` | as S1 | Q2, Python | Not a fan or loyalty claim | V3 | share AB, code S |
| S5 | `home_buy_share`, `home_sell_share` | Lean toward home tokens, BUY and SELL separately | BUY notional on home tokens / BUY notional; same for SELL [share] | `n_buy`; `n_sell` | `o.is_home_team`, `ft.side` | Q1 | NFLverse home; neutral sites count as listed | V2, V5 | AB |
| S6 | `max_game_share` | One dominant game vs spread out | max over games of game notional / total notional [share] | `n_games >= 2` | Q2 | Q2, Python | Lower bound is `1 / n_games` | V2, V10 | AB |
| S7 | `slot_entropy_norm` | Trades one broadcast slot or all slots | entropy of trade counts over 6 slots (TNF, Sun early, Sun late, SNF, MNF, other) / `ln(min(6, n_games))` [index, 0 to 1] | `n_games >= 2` | `g.kickoff_utc` to US/Eastern in Python (`zoneinfo`) | Q5 + Q2, Python | Slot rules are ours; uses NFLverse kickoff (D-014) | V2, V3 (slot table checked for all 136 games) | AB |
| S8 | `primetime_share` | Preference for national-TV games | trades in TNF, SNF, MNF / `n_trades` [share] | `n_trades` | as S7 | as S7 | Overlaps S7 | V2, V6 | AB |
| S9 | `niche_selection_pre`, `niche_selection_all` | Picks less crowded games | mean over games traded (each game weight 1) of `1 - pct_rank(wallets in the market)`, crowding measured in the same window [index, 0 to 1] | `n_games_pre`; `n_games` | Q5 wallets per market by window | Q5 + Q2, Python | Game-weighted, not notional-weighted, because one wallet can account for up to 78% of a market's notional (profile section 8) | V2, V5 | AB |

### 4.2 Pillar 2: Similarity (each feature computed for `_pre` and `_all`)

Participation similarity: which wallets trade the same markets. `_pre` uses markets where both wallets have `pre_trades > 0` and the pregame cohort; `_all` uses all trades and the all-trade cohort. Behavioural similarity (distance between feature vectors) is a clustering-notebook concern, not a feature.

**Set `G` for all.** These features describe the same participation structure that community detection uses, so they are excluded from both clustering experiments to keep the comparison between behavioural clusters and communities fair (section 7.4).

**Updated by D-028 (2026-11-18).** These columns are written to a separate similarity dataset (`data/local/similarity/<run_id>/wallet_similarity.parquet`), not to `wallet_features.parquet`. Full definitions, null models, and column list: `docs/analytics/similarity.md`.

| ID | Feature | Interpretation | Definition [unit] | Support | Source | Approach | Limitations | Validation | Set |
|---|---|---|---|---|---|---|---|---|---|
| M1 | `sim_max_jaccard_{pre,all}` | Has a near-twin in market selection | max over other cohort wallets of `|G_w ∩ G_o| / |G_w ∪ G_o|` [index, 0 to 1] | cohort membership | Q10 wallet x market incidence (`trades`, `pre_trades`) | Python sparse row blocks; C1v cross-check | Co-participation only, not trading with each other; coarse for 3-market wallets; twins may be one actor or coincidence | VC2, VC4 | G |
| M2 | `sim_topk_jaccard_{pre,all}` | Embedded in a group with similar selections (**primary**) | mean of the top `sim_k` Jaccard values over all other cohort wallets, zeros included [index] | as M1 | as M1 | as M1 | Depends on `sim_k` | VC2, VC4, k = 3 / 5 / 10 | G |
| M3 | `sim_n_neighbours_{pre,all}` | Size of the look-alike set | count with Jaccard >= `sim_tau` and shared >= `sim_min_shared` (3) [count] | as M1 | as M1 | as M1 | Threshold-dependent; 3 shared is not identity (`similarity.md` 2.1) | VC4, sensitivity grid | G |
| M3b | `sim_n_identical_{pre,all}` | Wallets with exactly the same market set | count with `s = d_w = d_o` [count] | as M1 | as M1 | as M1 | Common by chance for 3-market wallets | VC4 | G |
| ~~M4~~ | ~~`sim_topk_mean_aa`~~ | **Removed (D-028).** Adamic-Adar tracked plain Jaccard (Spearman 0.998 weighted) and wallet breadth (0.99 raw) in exploration; popularity is handled by the null models | | | | | | | |
| M5 | `sim_lift_{n1,n2}_{pre,all}`, `sim_pct_*`, `sim_p_*`, `sim_null_topk_*`, `sim_null_topk_se_*` | Overlap beyond what activity, popularity, and (N2) timing explain | M2 / null mean of M2 under 200 fixed-margins draws: N1 global, **N2 week-stratified (primary)**; mid-rank percentile; upper-tail p-value; Monte Carlo SE [ratio, share, p] | as M1 | as M1 | Python curveball | Per-wallet p-values are descriptive only (no multiple-testing-valid flags at `R = 200`) | VC6, VC7 | G |
| M6 | `sim_coparticipants_{pre,all}`, `sim_n_share_any_{pre,all}` | **Diagnostic only**: number of wallets sharing 3+ / 1+ markets | count [count] | as M1 | as M1 | as M1 | Mostly a function of breadth (Spearman about 0.95 with `n_games` in exploration) | VC12 | G |

Profile check: 1.16M pregame and 5.66M all-trade pairs share 2+ markets, so pairs stay unstored.

### 4.3 Pillar 3: Retention

Retention is measured in NFL weeks inside scope and is **right-censored** at `week_max`.

| ID | Feature | Interpretation | Definition [unit] | Support | Source | Approach | Limitations | Validation | Set |
|---|---|---|---|---|---|---|---|---|---|
| R1 | `first_week` | Entry cohort | min week in `K` [weeks] | none | `g.week` | Q3 | Strongly tied to retention (profile section 9) | V3 | S |
| R2 | `last_week` | Most recent activity | max week in `K` [weeks] | none | `g.week` | Q3 | Censored | V3 | S |
| R3 | `weeks_active` | Persistence | `|K|` [count] | none | `g.week` | Q3 | Spearman 0.68 with `n_games`: scale | V2, V10 | A |
| R4 | `active_week_ratio` | Consistency after entry | `weeks_active / eligible_weeks` [share] | `eligible_weeks >= 2` | derived | Python | Noisy for late entrants | V2, V4 | AB |
| R5 | `longest_streak_weeks` | Habitual weekly participation | longest run of consecutive active weeks [weeks] | none | Q3 | SQL gaps-and-islands or Python | Bounded by `weeks_active` | V3 | A |
| R6 | `return_rate` | Comes back the next week | `#{t in K, t+1 in K} / #{t in K, t < week_max}` [share] | `#{t in K, t < week_max}` | Q3 | Python | NULL if only active in `week_max` | V2, V4 | AB |
| R7 | `mean_gap_weeks` | Intermittent vs steady | mean difference between consecutive active weeks [weeks, >= 1] | `weeks_active >= 2` | Q3 | Python | | V2 | AB |
| R8 | `weeks_since_last`, `is_censored` | Recency; whether absence can be claimed | `week_max - last_week` [weeks]; `last_week >= week_max - 1` [0/1] | none | derived | Python | Mostly reflects calendar position, not behaviour | V2 | S |
| R9 | `activity_trend` | Ramping up or tapering off | OLS slope of `ln(1 + weekly notional)` on week from `first_week` to `week_max`, zero weeks included [ln-USD per week] | `eligible_weeks >= 4` | Q3 | Python (numpy) | Few points for late entrants | V5, sign check on 3 traced wallets | AB |
| R10 | `seen_in_prior_seasons` | The wallet appears in our dataset before this scope | `w.first_seen_utc < min(traded_at_utc over T)` [0/1] | none | `w.first_seen_utc`, `ft.traded_at_utc` | Q1 | `first_seen_utc` = first trade in our dataset (NFL moneyline, taker, 2024 onward), not wallet creation. 3,265 wallets; all at least 191 days earlier | V3; no wallet with `first_seen_utc` later than its first in-scope trade (profile: 0) | D |

### 4.4 Pillar 4: Trading style

| ID | Feature | Interpretation | Definition [unit] | Support | Source | Approach | Limitations | Validation | Set |
|---|---|---|---|---|---|---|---|---|---|
| Y1 | `pregame_trade_share` | Before kickoff vs in-game | `n_pre / n_trades` [share] | `n_trades` | `ft.is_pregame` | Q1 | Trades at kickoff count as post | V1 (98,663), V2 | AB |
| Y2 | `pregame_notional_share` | Same, by notional | pregame notional / total notional [share] | `n_trades` | `ft.is_pregame, notional_usd` | Q1 | | V2, V6 vs Y1 | AB |
| Y3 | `median_mins_before_kickoff` | How far ahead pregame trades are | median of `m` over `T_pre` [min] | `n_pre` | `ft.minutes_before_kickoff` | Q6 rows, Python | Market opening times differ | V2 (> 0), V4 | AB |
| Y4 | `final_hour_share` | Last-hour pregame activity | pregame notional with `0 <= m < 60` (`offset_key = 0`) / pregame notional [share] | `n_pre` | `ft.offset_key` | Q1 | Last hour is busiest for everyone | V2, V4 | AB |
| Y5 | `early_share` | Acting a day or more ahead | pregame notional with `m >= 1440` / pregame notional [share] | `n_pre` | `ft.minutes_before_kickoff` | Q1 | As Y3 | V2, V4 | AB |
| Y6 | `near_cert_buy_share`, `near_cert_sell_share` | In-game trading at prices near 1.0, BUY and SELL separately | post BUY notional with `p >= near_cert_cut` / post BUY notional; same for SELL [share] | `n_post_buy`; `n_post_sell` | `ft.is_pregame, side, price` | Q1 | No game-end time; post-kickoff trades end about 3.5 h after kickoff, so this is in-game | V2, V4, cut-off 0.90 / 0.95 / 0.98 | AB |
| Y7 | `trade_size_cv` | Consistent vs variable ticket size | population std / mean of `v` [index, >= 0] | `n_trades >= 2` | `ft.notional_usd` | Q6 rows, Python (deterministic; SQL `STDDEV_POP` is not bit-reproducible on parallel engines) | Split fills | V2, V4 | AB |
| Y8 | `max_trade_share` | One dominant ticket vs many similar | max `v` / total notional [share] | `n_trades >= 2` | `ft.notional_usd` | Q1 | Lower bound `1 / n_trades`, so partly scale | V2, V10 | AB |
| Y9 | `sell_trade_share` | How often the wallet sells as taker | `n_sell / n_trades` [share] | `n_trades` | `ft.side` | Q1 | 85% of SELLs are post-kickoff | V1 (39,193), V2 | AB |
| Y10 | `sell_notional_share` | Same, by notional | SELL notional / total notional [share] | `n_trades` | `ft.side, notional_usd` | Q1 | | V2, V6 vs Y9 | AB |
| Y11 | `two_sided_game_share` | Trades both tokens in the same game | games with both tokens traded / `n_games` [share] | `n_games` | `ft.outcome_key` per game | Q2 | Hedging, switching, or arbitrage are indistinguishable; Spearman 0.47 with log trades | V2, V7 (TRADED `tokens_traded`), V10 | AB |
| Y12 | `round_trip_game_share` | BUYs and SELLs the same token in the same game | games where some token has both sides / `n_games` [share] | `n_games` | `ft.side, outcome_key` | Q2 | Only taker legs visible | V2, V3 | AB |
| Y13 | `token_flow_balance` | Within one token, one-way vs two-way traded flow | shares-weighted mean over wallet x game x token of `|buy_shares - sell_shares| / (buy_shares + sell_shares)` [index, 0 = equal BUY and SELL shares, 1 = one side only] | tokens traded | `ft.side, size_shares, outcome_key` | Q2, Python | Traded flow within one token only; not a holding | V2, V3 || D |
| Y14 | `pre_buy_vwap`, `pre_sell_vwap` | Price level traded before kickoff, BUY and SELL separately | `sum v / sum s` over `T_pre ∩ T_buy`; over `T_pre ∩ T_sell` [prob, 0 to 1] | `n_pre_buy`; `n_pre_sell` | `ft.size_shares, notional_usd, side, is_pregame` | Q1 | In-game prices excluded on purpose (they drift to 0 or 1) | V2 | AB |
| Y15 | `longshot_buy_share` | Appetite for low-priced tokens before kickoff | pregame BUY notional with `p < longshot_cut` / pregame BUY notional [share] | `n_pre_buy` | `ft.price, side, is_pregame` | Q1 | 13.1% of pregame BUYs at 0.35 | V2, V4 | AB |
| Y16 | `favourite_buy_share` | Preference for the priced favourite before kickoff | pregame BUY notional with `p >= fav_cut` / pregame BUY notional [share] | `n_pre_buy` | as Y15 | Q1 | 22.7% at 0.65; 0.50 was uninformative | V2, V4, V6 vs Y14 | AB |
| Y17 | `median_intertrade_secs` | Pace within a game | median of `traded_at - LAG(traded_at)` per wallet and game [sec] | `n_gaps` | `ft.traded_at_utc` | Q6, Python | 11% of gaps are 0 s | V2, V4 | AB |
| Y18 | `burst_share` | Rapid repeated taking | gaps `<= burst_seconds` / `n_gaps` [share] | `n_gaps` | as Y17 | Q6 | Automation and exchange splitting look the same | V2, sensitivity 10 / 60 s | AB |

### 4.5 Pillar 5: Trader communities (built in Package 4, D-032)

**Status (2026-11-20):** built as notebook `08_graph_communities` with `pipeline/similarity/communities.py` (D-032, `docs/analytics/communities.md`): threshold graph (`s_ij >= 3`, Jaccard weights) from the Phase C incidence, igraph Leiden (modularity, resolution 1) with a Louvain cross-check, N2 and N1 null graphs (R = 50), seed and odd / even stability. The Aura Graph Analytics option below was not used (igraph fallback, approved Q2); Node Similarity cross-checks are not included. Interpretation is deferred to the research session. The design rules below still hold. It is **independent of behavioural clustering**:

| Rule | Detail |
|---|---|
| Inputs | Only the participation graph: `(Trader)-[:TRADED]->(Market)` for the similarity cohorts, run separately for `pre` and `all` |
| Never uses | Behavioural features, behavioural cluster labels, or experiment sets |
| Projection | Wallet-wallet weights computed inside the algorithm session (Adamic-Adar, or shared count >= `sim_min_shared`), streamed, never written back |
| Algorithms (later) | Leiden or Louvain; Weakly Connected Components as a sanity check; Node Similarity top-k as a cross-check for M1 to M4 |
| Where | Aura Graph Analytics session (to be confirmed on our Free instance) or igraph on the same matrix |
| Outputs (later) | `community_id_{pre,all}`, `community_size`, `within_community_share`, kept in a separate file from behavioural clusters |
| Comparison | Only after both exist (section 7.4) |

### 4.6 Descriptive-only metrics (never clustering inputs)

| ID | Feature | Definition [unit] | Support | Why descriptive only |
|---|---|---|---|---|
| D1 | `winner_token_buy_share` | pregame BUY notional on tokens with `o.is_winner = 1` / pregame BUY notional [share] | `n_pre_buy` | Outcome-linked; mostly chance over 9 weeks; would make clusters about results. Ties count as not winning (D-025). Not P&L |
| D2 | `winner_token_sell_share` | pregame SELL notional on tokens with `o.is_winner = 1` / pregame SELL notional [share] | `n_pre_sell` | Same; kept separate from D1 (no netting) |
| D3 | `close_drift_prob` | notional-weighted mean of `(cp.implied_prob at close - p)` over pregame BUYs with `m > 60` [prob] | pregame BUYs with `m > 60` | Close price is itself the last pregame trade (D-017), so the benchmark is partly endogenous. Price movement, not profit. Use gold runs: the local rebuild differs for 787 wallets (by at most 0.01) because of tied last trades in 4 markets |
| Y13 | `token_flow_balance` | see Y13 [index] | `n_tokens_traded` | Compares BUY and SELL shares within one token; descriptive so no reading as netting enters clustering (decided 2026-11-18) |
| D4 | `seen_in_prior_seasons` (R10) | see R10 [0/1] | none | Historical participation; reads a date from earlier seasons |
| D5 | Drift features `<feature>_delta` (computed in Phase D by rerunning the extract with `--week-min/--week-max`; not in the Phase B file) | value in weeks 6 to 9 minus weeks 1 to 5, for `AB` features with support in both halves [feature unit] | support in both halves | See 5.2; explored in EDA before any use as an input |

**Not built:** P&L, ROI, holdings, exposure, position size, win rate as skill, "sharp" or "whale" labels, statements about intent.

---

## 5. Validation requirements

### 5.1 Checks

| Code | Check | Pass rule |
|---|---|---|
| V1 | Reconciliation to gold | For the default scope: trades 306,068; BUY + SELL notional = gold notional (exact in MySQL, +/- $0.01 after float); pregame trades 98,663; SELL trades 39,193; wallet-game rows 100,442; wallets 20,740. For any other scope, the same sums against a gold query with the same Q0 filter |
| V2 | Valid range and unit | Every value inside its stated range and unit; no `inf` or `NaN` |
| V3 | Hand trace | Three wallets (small, median, heavy) recomputed by hand from raw `fact_trade` rows, feature by feature |
| V4 | Support and NULLs | Support column present for every ratio; NULL exactly when support is 0; indicator (A8) agrees; NULL share reported per feature and cohort |
| V5 | Temporal stability | Section 5.2 |
| V6 | Redundancy | Absolute Spearman above 0.9 within the cohort flagged; one feature of the pair kept per experiment, with the choice recorded |
| V7 | Cross-engine agreement | Same value from SQL/Python and Neo4j (Cypher or TRADED properties) for 20 sampled wallets |
| V8 | Repeatability | Rerun on unchanged gold reproduces the parquet content hash |
| V9 | Null-model baseline | Similarity and crowding features compared with degree-preserving shuffles |
| V10 | Scale leakage | Spearman of every `AB` feature with log notional, log trades, and `n_games` in the cohort. Above 0.5 is reported; above 0.7 proposes moving the feature to `A`, for your approval (profile: median trade notional 0.86, weeks active 0.68) |

### 5.2 Temporal stability is a finding, not a filter

For wallets active in both halves (weeks 1 to 5 and 6 to 9; 3,121 in the cohort), each `AB` feature is computed per half and compared:

- Spearman correlation between halves, and the distribution of the per-wallet change (D5).
- Low stability is **reported, not used to drop the feature.** It can mean the feature is noisy, or that wallets change behaviour during the season, or that the market changed (for example more liquidity late in the season). EDA separates these by comparing the change distribution with a within-half split (odd vs even weeks): if odd/even agreement is high but early/late agreement is low, that is drift, which is a behavioural result.
- Any later decision to exclude a feature for instability is made explicitly, with the evidence, not by threshold.

### 5.3 Run-level checks in the manifest

One row per `proxy_wallet`; row count = wallets in scope; parameter values; registry version; git commit; gold reference totals; timings; NULL share per feature; content hash.

---

## 6. Risks and open questions

| Risk | Effect | Mitigation |
|---|---|---|
| Heavy tails (top 1% = 85% of notional) | Scale dominates distance-based methods | Two experiments; log transforms and robust scaling in notebooks |
| Half the wallets traded one game | Ratios meaningless for them | Cohort rule; base features still kept for everyone |
| Structural NULLs (SELL-side NULL for 38% of the cohort) | K-means, PCA, HDBSCAN need complete matrices | Indicators (A8) in the table; each notebook declares its fill rule (7.3) |
| Taker-only data | Makers invisible | Wording rules; stated as a limitation of any type found |
| Weeks 1 to 9 only | Retention censored | `is_censored`, eligible-week supports, rerun as gold grows |
| Automation | One wallet = 5.4% of trades | Kept; robust scaling; reported as a behaviour |
| Aura Graph Analytics availability on Free | Community step platform | Resolved 2026-11-20: igraph used (D-032, Q2); Neo4j GDS not used |
| One actor, many wallets | "Types" may be wallets of one actor | Stated; near-twins (M1) are a signal, not proof |

---

## 7. Research methodology

Order: features, profiling, definitions, and validation first; machine learning only after Phase D is approved. Each method has its own notebook. Personas are named only at the end, from what the clusters and their explanations show.

### 7.1 Notebook conventions

- Location: `notebooks/trader_intelligence/NN_<method>.ipynb`. Inputs: one feature `run_id` (local or S3), read through a small loader that checks the manifest is `validated`.
- No database access inside notebooks. All randomness seeded; seeds and parameters in the first cell.
- Each notebook writes its outputs to `data/local/analysis/<notebook>/<feature_run_id>/` with its own small manifest (parameters, input `run_id`, seed, library versions).
- Every chart and label follows the wording rule in 1.1.

### 7.2 Two clustering experiments

| Experiment | Inputs | Question it answers |
|---|---|---|
| **A: activity-inclusive** | Sets `A` + `AB` | Do types differ mainly by how much they trade, and how does scale combine with style? |
| **B: behaviour-focused** | Set `AB` only (no absolute counts, notional, weeks active, or ticket size) | Are there distinct styles independent of size? |

Both use the same cohort, the same preprocessing rules, and are compared with each other (adjusted Rand index, contingency tables). Results that appear in A but vanish in B are scale effects.

### 7.3 Notebooks

| # | Notebook | Purpose | Key choices and pitfalls |
|---|---|---|---|
| 00 | `00_eda` | Feature distributions, NULL patterns, correlations, V5 stability and drift (5.2), V6, V10 | Extends the Phase A profile to the real features. Decides transforms per feature (log1p for counts and USD; shares left in [0, 1] or logit if piled at 0 or 1) |
| 01 | `01_pca` | Structure of the feature space; how many independent behaviour dimensions exist | Run for A and B separately. Robust scaling first; PCA is sensitive to outliers and to NULL fill. Loadings are descriptions, not types |
| 02 | `02_kmeans` | Partition the cohort | Assumes roughly spherical, equal-size groups, which heavy tails violate. Choose k with silhouette, Davies-Bouldin, and bootstrap stability (ARI across resamples), not one score. Run on scaled features and on top PCA components; report both |
| 03 | `03_hdbscan` | Density-based clusters with a noise label | Allows irregular shapes and leaves outliers unassigned. `min_cluster_size` tied to cohort size (for example 1% to 2.5%, about 60 to 150 wallets). The noise share is itself a finding |
| 04 | `04_random_forest` | Explain clusters: can features predict cluster labels out of fold? | A surrogate model, not validation: clusters were built from the same features, so high accuracy is expected. Use out-of-fold accuracy to see which clusters are well separated |
| 05 | `05_permutation_importance` | Which features the surrogate depends on | On held-out folds. Correlated features share importance, so permute feature groups (for example the timing block) as well as single features |
| 06 | `06_shap` | Per-cluster and per-wallet attributions | TreeSHAP on the surrogate forest. Attributions describe the model, not causes; correlated features split credit |
| 07 | `07_decision_tree` | Human-readable rules for each cluster | Shallow tree (depth 3 to 4) predicting cluster labels; report fidelity to the clusters. The rules become the draft persona descriptions |
| 08 | `08_graph_communities` | Communities from the participation graph, `pre` and `all` | Independent inputs (4.5). Modularity against shuffled graphs; stability across seeds and halves; then compare with behavioural clusters (7.4) (built 2026-11-20, D-032) |
| 09 | `09_community_comparison` | Communities vs behavioural clusters (7.4) | Population intersection; ARI, NMI, contingency, permutation baseline; experiments A and B; behavioural labels from the config, never chosen by agreement (built 2026-11-20, D-032) |

### 7.4 Comparing communities and behavioural clusters

Only after both exist: contingency tables, ARI and NMI, and per-community behaviour profiles. Neither result is used to tune the other. Agreement would mean wallets that trade the same games also behave alike; disagreement is equally informative. Built as notebook `09_community_comparison` (D-032, `communities.md` 7); results are provisional until the research review sets `clustering.interpretation`.

### 7.5 From clusters to personas

1. Clusters must be stable (bootstrap ARI) and present in both K-means and HDBSCAN, or be clearly explained by the scale experiment.
2. Each stable cluster is described by its surrogate-tree rules, its SHAP profile, and its descriptive-only metrics (4.6).
3. Names are proposed from those descriptions, in observed-activity wording, and reviewed by you before use. Clusters that do not hold up stay unnamed.

---

## 8. Implementation phases

| Phase | Work | Output | Gate |
|---|---|---|---|
| **A. Profile** | Done: reconciled rebuild, distributions, cohorts, missingness, outliers, thresholds | `docs/analytics/profile_2026_reg.md`, `notebooks/trader_intelligence/phase_a_*.py` | Approved and gold-confirmed 2026-11-18 (585 of 585) |
| **B. MySQL feature library** | Built 2026-11-18: Q0 to Q9, `extract.py`, `derive.py`, registry, validation, S3, notebook loader, tests | `wallet_features.parquet` + registry + manifest (local, then S3) | Approved 2026-11-18: gold run 67 of 67, gold vs local MATCH |
| C. Similarity | Design approved 2026-11-18 (D-028). `pipeline/similarity/` (`_pre` and `_all`, per-wallet summaries only, N1 and N2 nulls); C1, C1v, C2, C3 Cypher; SQL vs Cypher timings (feeds Milestone 4). Milestones C0 to C6 in `similarity.md` | Separate dataset `data/local/similarity/<run_id>/`; `graph/cypher/` | VC1 to VC12 (`similarity.md` section 7). Independently validated on Gold 2026-11-20: dataset 123 of 123, Gold vs local identity 3 of 3, Neo4j cross-check 302 of 302, full SQL vs Cypher benchmark validated with 0 mismatches (`similarity.md` 16). Phase C complete |
| D. Validation report | V5 (with drift), V6, V10, NULL rates; final experiment sets. **Done 2026-11-20 (Package 2, D-030):** `pipeline/features/phase_d.py`, `--week-step` extract option; input sets A 43 / B 34 and preprocessing approved and validated on Gold (config only; registry unchanged) | `docs/analytics/feature_validation.md`, `config/trader_analysis.yaml` | Passed 2026-11-20: approved, Gold-validated |
| E. Analysis notebooks | 00 to 09 (section 7). **`00_eda` and `01_pca` built 2026-11-20 (Package 2)** with shared preprocessing (`pipeline/features/preprocess.py`) and PCA (`pipeline/features/pca.py`); execution and interpretation at the research review. 02 to 07 built and validated on Python 3.13 2026-11-20 (Package 3 closed, D-031; `persona_discovery.md`), interpretation at the research review. **08 and 09 built 2026-11-20 and approved after validation on Python 3.13 (Package 4 closed, D-032; `communities.md`)**, execution and interpretation at the research session | Notebooks and outputs | Separate approval |

---

## 9. Decisions for review

Approved on 2026-11-18: engine split; `_pre` and `_all` similarity; descriptive-only outcome metrics kept; historical participation flag kept; local and S3 outputs with access controls; BUY and SELL kept separate; two clustering experiments; instability treated as a finding; communities independent of behavioural clustering.

Approved on 2026-11-18 (Phase A): cohort `n_games >= 3` and `n_trades >= 5` (sensitivity 5 / 10); price cut-offs 0.65 / 0.35 / 0.95; burst 10 s; corrected `seen_in_prior_seasons`; NULL plus indicators with fill rules per notebook; all wallets kept for descriptive analysis; outliers and raw values preserved.

Gate before Phase B: Gold confirmation of the profile (profile section 1.1). Passed 2026-11-18 (585 of 585).

Decided 2026-11-18 (Phase B start): Y13 `token_flow_balance` kept as descriptive only (set `D`); similarity features excluded from both initial clustering experiments; similarity and community analysis kept as independent research workstreams.

Open for the Phase B review: see `pipeline/features/README.md` and the Phase B summary.

Approved on 2026-11-18 (Phase C, D-028): week-stratified null primary; Adamic-Adar removed; cohort-to-cohort neighbours; `min_shared = 3`, `k = 5`, `tau = 0.5`, `R = 200`; separate similarity dataset (one row per in-scope wallet); no Gold schema change for the benchmark; `git_dirty` recorded and clean tree required for gold runs; Phase A and B artifacts unchanged.
