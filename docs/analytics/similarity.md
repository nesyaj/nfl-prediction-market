# Trader participation similarity (Phase C)

Status (2026-11-20): **Phase C complete. C0 to C6 implemented and independently validated on Gold: similarity dataset 123 of 123 (`trader_similarity_20261119T223359Z_2fcbc3`), exact Gold vs local identity 3 of 3, Neo4j cross-check 302 of 302, full SQL vs Cypher benchmark validated with 0 equivalence mismatches (`similarity_benchmark_20261119T225538Z_a77f56`). Validation record and measured performance: section 16.**

Research objective: measure how similar wallets' market participation is, and how much of that similarity exceeds what wallet activity levels, market popularity, and timing would produce by chance.

This is **participation similarity only**. Two wallets that trade the same markets have not traded with each other (taker fills only, D-020, D-027), and similarity is not evidence of coordination, shared intent, the same person, or similar behaviour. Similarity outputs never enter either behavioural clustering experiment (set `G`, `trader_features.md` 4.2).

The original proposal (workspace file "Phase C Proposal - Participation Similarity.md") is superseded by this document. Section 9 lists the corrections made at approval.

---

## 1. Scope and inputs

| Item | Value |
|---|---|
| Scope | 2026 REG, weeks 1 to 9 (same Q0 scope CTE as Phase B) |
| Source | `gold` (authoritative, read-only consistent snapshot). `local` (DuckDB on the reconciled bronze rebuild) for development and tests only |
| Grain | One row per wallet x market (game) with `trades` and `pre_trades` (`sql/analytics/similarity/q10_wallet_market.sql`) |
| Windows | `pre`: markets where the wallet has `pre_trades > 0`. `all`: every market the wallet traded |
| Cohorts | `all`: `d_i >= 3` (7,367). `pre`: `d_i^pre >= 3` (3,869). The pregame cohort is a subset of the all-trade cohort |
| Linked runs | Each run records the Phase B feature `run_id` and graph `extract_id` it was reconciled against |
| Storage | `data/local/similarity/` (gitignored). Never written into `wallet_features.parquet`, MySQL, or Neo4j. No wallet pair is persisted |

## 2. Definitions

For window `w`:

- `M_i` = markets where wallet `i` traded in `w`; `d_i = |M_i|`.
- Cohort `C` = wallets with `d_i >= min_degree` (3). **Both wallets of every pair must be in `C`** (cohort-to-cohort neighbour universe).
- `s_ij = |M_i ∩ M_j|`; `J_ij = s_ij / (d_i + d_j - s_ij)`, computed in float64 from integers (correctly rounded, so Python and Cypher produce the same double).
- `n_m` = all in-scope wallets (not only the cohort) active in market `m` in window `w`. Context only (Cypher C2); no metric is weighted by it.

| Metric | Definition | Notes |
|---|---|---|
| `max_jaccard` | `max_{j in C, j ≠ i} J_ij`; 0 if no cohort wallet shares a market | Coarse for small `d_i` |
| `topk_jaccard` | Mean of the `k` largest `J_ij` over **all** other cohort wallets, zeros included | Always defined when `|C| > k`. Primary measure |
| `n_neighbours` | `#{j : J_ij >= tau and s_ij >= min_shared}` | See 2.1 |
| `n_identical` | `#{j : M_j = M_i}`, equivalently `s_ij = d_i = d_j`, equivalently `J_ij = 1` | Integer test, not a float comparison |
| `coparticipants` | `#{j : s_ij >= min_shared}` | Diagnostic only: Spearman about 0.95 with `d_i` in exploration |
| `n_share_any` | `#{j : s_ij >= 1}` | Reconciliation and context |

Parameters (D-028): `min_degree = 3`, `min_shared = 3`, `k = 5` (sensitivity 3, 10), `tau = 0.5` (sensitivity grid in the C3 summary).

### 2.1 What the thresholds mean

`min_shared = 3` does **not** mean identical participation sets.

- For a wallet with `d_i = 3`, `s_ij >= 3` means all three of its markets are in `M_j` (`M_i` is a subset of `M_j`). The sets are identical only if also `d_j = 3`.
- Adding `J_ij >= 0.5`: `3 / d_j >= 0.5`, so `d_j <= 6`. A 3-market wallet's neighbour is any cohort wallet whose set contains its 3 markets plus at most 3 others.
- In general, `J_ij >= tau` and `s_ij >= s` together bound `d_j` between `s_ij` and `s_ij / tau - d_i + s_ij`.
- Identity is reported separately by `n_identical`.

### 2.2 Adamic-Adar (removed)

Adamic-Adar (`sum over shared m of 1 / ln(n_m)`) is not in the dataset (D-028). Exploratory evidence: market sizes span 187 to 1,938 wallets (`all`) and 106 to 1,082 (`pre`), so the weights differ by only about 1.45x to 1.5x. Popularity-weighted Jaccard had Spearman 0.998 (`all`) and 0.996 (`pre`) with plain Jaccard; raw top-5 Adamic-Adar had Spearman 0.99 with `d_i`, because it is a sum and grows with breadth. Popularity is handled by the null models instead, and `n_m` per shared market is shown in Cypher C2. These figures came from one exploratory sandbox pass; C2 recomputes the redundancy table (VC12) on validated runs.

---

## 3. Computation

| | All | Pre |
|---|---|---|
| Cohort `n` | 7,367 | 3,869 |
| Markets | 136 | 136 |
| Incidences | 84,017 | 36,544 |
| Sparse product work `sum_m n_m^2` | about 59M | about 11M |

- `X` = cohort x market `scipy.sparse.csr_matrix` (int32), wallets sorted by `proxy_wallet`, markets by `game_id`.
- Row blocks (default 1,024): `S = X_block @ X.T` (dense block), self-pairs removed, Jaccard from integers, top-k by sorting the `k` largest values in descending order, then threshold counts. Only per-wallet summaries leave a block.
- Results do not depend on block size (tested). Memory is bounded by `block_rows x n x 8` bytes per array (about 60 MB at 1,024 x 7,367).

---

## 4. Null models (C3)

| Null | Preserves | Method | Role |
|---|---|---|---|
| N0 | Each wallet's degree | Uniform random markets | Popularity step only |
| N1 | Wallet degree and market size within the cohort, exactly | Curveball (Strona et al. 2014) on the full matrix | Secondary |
| **N2** | N1 plus each wallet's per-week degree and each market's size | Curveball within each week's columns | **Primary** |

**Null-rigid wallets (refined in C3).** A wallet active in every market of a week cannot change its markets in that week under N2.

- *Partly rigid* (some, not all, of its markets lie in fully occupied weeks): its lift is not fixed, because other wallets' rows move and its other weeks are shuffled. Observed range of N2 lift: 0.961 to 1.069 (`all`, 98 wallets).
- *Fully rigid* (every market lies in a fully occupied week): its lift **is** exactly 1 under N2. For any other wallet `j`, `s_ij` equals the sum of `j`'s per-week degrees over those weeks, and N2 preserves per-week degrees, so every `J_ij` is identical in every draw. This is a mathematical property of N2, confirmed by test (`test_rigid_wallets_partial_vary_but_fully_rigid_are_fixed`) and data: 4 wallets (`all`) and 2 (`pre`), N2 lift 1.000000 within 1e-14, percentile 0.5, p = 1.

Correction 2 (section 9) is therefore right for partly rigid wallets and does not hold for fully rigid ones. Fully rigid wallets' N2 columns carry no information about chance; the summary reports their count (`nulls.<window>.rigid`).

### 4.1 Per-wallet null quantities

For wallet `i`, with `T_i` the observed `topk_jaccard` and `T_i^(r)` its value in null draw `r = 1..R` (`R = 200` under D-028; `R = 400` proposed in A2):

| Quantity | Formula | Range | Meaning |
|---|---|---|---|
| Null mean | `mu_i = mean_r T_i^(r)` | | Expected top-k under the null |
| Monte Carlo SE | `se_i = sd_r(T_i^(r)) / sqrt(R)` | | Simulation uncertainty of `mu_i` |
| Lift | `T_i / mu_i`; NULL if `mu_i = 0` | | Ratio to the null |
| Empirical percentile | `(#{r : T_i^(r) < T_i} + 0.5 #{r : T_i^(r) = T_i}) / R` | 0 to 1 | Where the observed value sits in the null distribution (mid-rank for ties). Descriptive |
| Upper-tail empirical p-value | `(1 + #{r : T_i^(r) >= T_i}) / (R + 1)` | `1/(R+1)` to 1 | Evidence against the null in the "more similar than chance" direction. Never 0; ties count against the observation |

These are different quantities. In general `p ≠ 1 - percentile`, because of the `+1` correction and tie handling.

**Per-wallet p-values are descriptive only.** With `R = 200` the smallest attainable p is `1/201 ≈ 0.005`. Benjamini-Hochberg at `q = 0.05` across 7,367 wallets needs the smallest p below `0.05 / 7,367 ≈ 6.8e-6`, which would need `R` above about 147,000 draws. So no wallet can be flagged as significant, and none will be. Inference is made at the population level (4.3).

### 4.2 Convergence and Monte Carlo tolerances

Each null draw is an independent chain started from the observed matrix with `c x n` curveball trades (N2: `c x n_week` per week block).

**Mixing (choose `c`).** Pilot with `c` in {5, 10, 20, 40}, 50 draws each. Monitored statistics: cohort mean `topk_jaccard` in each degree band (3, 4 to 5, 6 to 10, 11 to 20, 21+), the identical-wallet count, the count of pairs meeting the neighbour rule, and the perturbation score (share of observed incidences absent from the null matrix). `c` is accepted when, comparing `c` with `2c`, every statistic satisfies:

| Statistic | Tolerance |
|---|---|
| Band mean `topk_jaccard` | `|difference| <= max(0.002, 2 x combined MC SE)` |
| Counts (identical, neighbour pairs) | `|relative difference| <= max(1%, 2 x combined MC SE / mean)` |
| Perturbation score | `|difference| <= 0.005` |

The smallest passing `c`, but not below 10, is used. If 40 fails, stop and report.

**Number of draws (`R = 200`).** Accepted only if all of these hold after the run, otherwise stop and report:

| Target | Tolerance |
|---|---|
| Per-wallet `se_i` | 95th percentile `<= 0.005` (Jaccard units) |
| Per-wallet lift relative MC SE (`se_i / mu_i`) | `<= 0.02` for at least 95% of the cohort |
| Population lift `mean(T) / mean(mu)` | 95% MC interval half-width `<= 0.002` (from the `R` draw-level population means) |
| Population test p-value | Reported with its MC SE `sqrt(p (1 - p) / R)`; resolution `1/(R+1)` stated next to it |

### 4.3 Population-level tests (headline)

For a population statistic `S` (band mean `topk_jaccard`, identical-wallet count, neighbour-pair count): upper-tail p = `(1 + #{r : S^(r) >= S_obs}) / (R + 1)`, plus the standardized difference `(S_obs - mean S^(r)) / sd S^(r)` as a descriptive effect size, and the observed / null ratio. Results are reported by cohort, window, and degree band.

### 4.4 Amendments to the D-028 criteria (approved 2026-11-19, D-029)

**Original result preserved.** The first full local run under the D-028 criteria (`trader_similarity_20261118T200901Z_1a6a44`, R = 200, rule `two_se`) **failed VC7** in 5 of 123 checks (status `failed`). Nothing was changed silently; the run and its manifest are kept as evidence, and the D-028 rule stays selectable (`--mixing-rule two_se --draws 200`) so the failure can be reproduced.

| Failure | Evidence | Cause | Proposed amendment |
|---|---|---|---|
| N1 mixing: no multiplier accepted (`all` and `pre`) | `all`: 10 vs 20 differs in perturbation (0.753 vs 0.762, > 0.005) and identical-wallet count; 20 vs 40 differs only in identical-wallet count (12.6 vs 10.1, 2.5 combined SE). `pre`: 20 vs 40 differs only in identical count (3.84 vs 5.16, 2.4 combined SE). Mean top-k agrees to 0.0002 at every multiplier | The rule applies a 2-SE tolerance separately to about 8 SE-based statistics per comparison, so a perfectly mixed chain fails by chance with probability of roughly 30% (1 - 0.954^8 if the statistics were independent). The identical-wallet count under N1 is small (about 4 to 12) and overdispersed | **A1:** Bonferroni z across the SE-based statistics of one comparison (`z = 2.73` for 8 statistics, family-wise 5%). Perturbation keeps its absolute 0.005 tolerance, so genuine non-mixing (N1 at 10 vs 20) still fails. Result: N1 accepts c = 20, N2 keeps c = 10 (N2 passes under both rules) |
| Per-wallet MC SE: 95th percentile above 0.005 (N1 `pre`; N2 `pre` and `all`) | 0.00513, 0.00534, 0.00587 at R = 200; every other MC tolerance passed (lift relative SE <= 0.02 for 100% of wallets; population lift half-width <= 0.00045) | R too small for the strictest per-wallet target | **A2:** R = 400. SE shrinks by `sqrt(2)`: observed 95th percentiles 0.00309 to 0.00414 |

A1 changes a test threshold after seeing data; it is disclosed as a post hoc amendment and was approved on 2026-11-19. A2 only adds draws (precision, not bias). Before approval, the amended runs (`..._201653Z_1cc091`, `..._202407Z_e9722e`) were marked `provisional` (criteria differed from the defaults then in force). After approval, `params.NULLS` defaults are `draws = 400`, `mixing_rule = "bonferroni"`, and the default command produced `trader_similarity_20261119T201507Z_2d54bd`: **validated, 123 of 123**, with the same parquet content hash as the provisional runs. Any run whose criteria differ from the current defaults is still marked `provisional`, and the analysis loader refuses it.

---

### 4.5 Convergence robustness across independent seeds (requested at D-029 approval; criteria fixed before running)

The default run (base seed 20261118) is repeated with independent base seeds from `params.ROBUSTNESS_SEEDS`: a full run with seed 20261119 and a mixing-pilot-only run with seed 20261120. Every draw seed is derived from the base seed, so the draws are disjoint. `python -m pipeline.similarity.compare` evaluates these criteria, which were written down before the runs:

| Code | Criterion | Tolerance |
|---|---|---|
| R1 | Observed (non-null) columns identical | exact |
| R2 | Chosen curveball multipliers identical for every window and null (full and pilot-only runs) | equal |
| R3 | Population lift (N1, N2; each window) | `|difference| <= 0.002` (the MC tolerance) |
| R4 | Null-ladder shares (popularity, timing, residual) | `|difference| <= 0.01` |
| R5 | Per-wallet null means agree within their Monte Carlo error: `z_i = (mu_i^A - mu_i^B) / sqrt(se_A^2 + se_B^2)` over wallets with `se > 0` | `|mean z| <= 0.1` and `sd z` in [0.9, 1.1] (also tests that the SEs are calibrated) |
| R6 | Per-wallet lift ranking | Spearman `>= 0.99` |
| R7 | Population-test p-values identical for every statistic, null, window | no differences |
| R8 | Share of wallets with `p <= 0.05` | `|difference| <= 0.01` |

**Results (local source, 2026-11-19): 26 of 26 criteria pass; the pilot-only run agrees.**

| Criterion | Seed 20261118 (`..._201507Z_2d54bd`) vs seed 20261119 (`..._202700Z_a03000`) |
|---|---|
| R1 observed columns | identical |
| R2 chosen multipliers | N1 c = 20, N2 c = 10 in both windows, for both full runs **and** the pilot-only seed 20261120 (`pilot_20261119T203221Z_4283fe`) |
| R3 population lift | largest difference 0.00018 (pre N2: 1.0873 vs 1.0875); all N2 1.0921 in both |
| R4 null-ladder shares | largest difference 0.0011 (pre); all 11% / 62% / 27% in both |
| R5 per-wallet z (mean, sd) | all N2 (0.003, 1.004); all N1 (0.007, 1.010); pre N2 (0.017, 1.004); pre N1 (-0.011, 1.015) |
| R6 per-wallet lift Spearman | 0.998 to 0.999 |
| R7 population p-values | identical (all at the minimum 1/401) |
| R8 share with p <= 0.05 | largest difference 0.0036 |

R5's standard deviations near 1 also confirm that the reported per-wallet Monte Carlo SEs are calibrated.

## 5. Output dataset (C2; schema approved)

`data/local/similarity/<run_id>/`: `wallet_similarity.parquet` (one row per in-scope wallet, 20,740, NULL outside the cohort), `similarity_summary.json`, `registry.json`, `manifest.json` (written last). Mirrored to `s3://nfl-polymarket-2026/Features/similarity/<run_id>/` only after validation, under the Phase B S3 rules.

Columns per window `w` (`pre`, `all`):

| Column | Unit |
|---|---|
| `in_sim_cohort_{w}` | flag |
| `sim_degree_{w}` (support) | count |
| `sim_n_share_any_{w}`, `sim_coparticipants_{w}` | count (diagnostic) |
| `sim_max_jaccard_{w}`, `sim_topk_jaccard_{w}` | index 0 to 1 |
| `sim_n_neighbours_{w}`, `sim_n_identical_{w}` | count |
| for null `x` in {`n1`, `n2`}: `sim_null_topk_{x}_{w}`, `sim_null_topk_se_{x}_{w}`, `sim_lift_{x}_{w}`, `sim_pct_{x}_{w}`, `sim_p_{x}_{w}` | index, index, ratio, share, p-value |

Total: `proxy_wallet` + 2 x 18 = 37 columns. No column names a neighbour.

---

## 6. Neo4j queries (C4) and benchmark (C5)

Parameters: `$wallet`, `$other`, `$window` (`'pre'` or `'all'`), `$min_degree`, `$min_shared`, `$tau`, `$k`. Cohort membership is computed inside each query, so no graph schema change is needed.

| File | Purpose |
|---|---|
| `graph/cypher/c1_neighbours.cypher` | Top-k neighbours for display (ordered by Jaccard, shared, wallet ID) |
| `graph/cypher/c1v_wallet_summary.cypher` | **Validation query: every Python metric for one wallet**, over all cohort wallets sharing at least one market |
| `graph/cypher/c2_pair_detail.cypher` | Two wallets in each shared market: week, teams, trades, pregame trades, first trade, BUY and SELL shares per token, `n_m`; markets only one traded; Jaccard |
| `graph/cypher/c2s_pair_summary.cypher` | Pair overlap summary: both degrees, shared, markets only one wallet traded, Jaccard |
| `graph/cypher/c3_neighbour_markets.cypher` | Markets traded by C1's neighbours, with neighbour counts and whether `$wallet` traded them |

C1v (`graph/cypher/c1v_wallet_summary.cypher`; validated live 2026-11-19, 302 of 302 checks):

```cypher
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
RETURN d_me AS degree, js[0] AS max_jaccard,
       reduce(s = 0.0, x IN js[0..$k] | s + x) / $k AS topk_jaccard,
       n_share_any, coparticipants, n_neighbours, n_identical
```

`topk_jaccard` divides by `k` even when fewer than `k` wallets share a market, which equals Python's "zeros included" rule. If no cohort wallet shares a market, the query returns no row; the cross-check treats that as degree from C1 and zeros elsewhere (Python's definition). VC4 compares all seven values for 30 degree-stratified wallets in both windows (exact for counts; 1e-12 for Jaccard values).

Benchmark (C5): `all` window like-for-like (SQL on `gold.agg_wallet_game` vs Cypher on `TRADED`, same grain). `pre` window reported separately as a different storage grain (SQL must aggregate `fact_trade`); **no Gold schema change** (D-028). Identical result sets are checked before timing. 3 warm-ups, 30 timed runs per query and wallet, alternating engines; median and p95 client time plus `EXPLAIN ANALYZE` and `PROFILE`; instance classes, regions, and client location recorded.

### 6.1 Benchmark smoke-test mismatches (found 2026-11-19, fixed)

The smoke test (`--runs 3 --per-stratum 1`, `benchmark_20261119T211215Z_15df48`) failed 4 of 32 equivalence checks. All 4 are the same root cause:

| Query | Window | Wallet (degree) | First difference (SQL vs Cypher) |
|---|---|---|---|
| pair_detail | pre | `0x5b6331…` (131) | row 22: `2026_03_LA_DEN` vs `2026_03_LAC_BUF` |
| neighbour_markets | pre | `0x5b6331…` (131) | row 26: `2026_04_LA_PHI` vs `2026_04_LAC_SEA` |
| pair_detail | all | `0xd9e0aa…` (136) | row 38: `2026_03_LA_DEN` vs `2026_03_LAC_BUF` |
| neighbour_markets | all | `0xd9e0aa…` (136) | row 52: `2026_04_LA_PHI` vs `2026_04_LAC_SEA` |

Root cause: both queries order rows by `week, game_id`. Gold's `game_id` uses MySQL's default case- and accent-insensitive collation, which sorts `_` before letters (`LA_DEN` < `LAC_BUF`). Neo4j and Python sort by code point, where `_` (0x5F) follows `C` (0x43) (`LAC_BUF` < `LA_DEN`). The mismatch appears only for the maximum-degree wallets, the only ones whose results contain both an LA and an LAC game in the same week. The other 28 checks, including both windows of `wallet_summary` and `neighbours`, matched. The local DuckDB tests did not catch it because DuckDB compares strings by bytes.

Fix: every string sort key in the SQL equivalents uses `CAST(... AS BINARY)` (byte order, identical to Neo4j). This covers `game_id` in S3 and S4, and `proxy_wallet` in S2 and S4 for safety (hex addresses sort the same under both collations, but the cast removes the dependency). The equivalence requirement is unchanged: rows must match in order. Regression tests: `test_string_sort_keys_are_byte_ordered_like_neo4j` (static check of every ORDER BY) and `test_game_ids_with_underscore_vs_letter_sort_by_code_point`. The smoke test's timings are not used as evidence.

---

## 7. Validation plan

| Code | Check | Milestone |
|---|---|---|
| VC1 | Hand-built fixtures with hand-computed metrics, including window filtering | C1 (done) |
| VC2 | Independent brute-force reference (exact fractions) on random data; equality across block sizes | C1 (done) |
| VC3 | Gold reconciliation of incidence, degrees, cohorts, and pair counts | C1 (Gold: 27/27, `incidence_check_20261118T194917Z_d84082`) |
| VC4 | Python vs Cypher (C1v) on 30 wallets, both windows | C4 (**passed** 302 of 302 on Gold, `similarity_crosscheck_20261119T210838Z_79fc7f`) |
| VC5 | SQL vs Cypher identical result sets | C5 (smoke test failed 4 of 32 on sort order, 6.1; fixed; rerun pending) |
| VC6 | Null margins exact; planted-structure and null-generated fixtures | C3 (done: every draw checked; fixtures pass) |
| VC7 | Mixing and Monte Carlo tolerances (4.2) | C3 (failed under the D-028 criteria; passes under D-029, 4.4; robust across seeds, 4.5) |
| VC8 | Same seed gives the same content hash | Done locally: incidence, dataset, and summary hashes identical on rerun |
| VC9 | Edge cases (below-threshold degree, empty window, cohort not larger than `k`, identical wallets, no shared markets, null mean 0) | C1 (metrics), C3 (nulls) |
| VC10 | Ranges and NULL-iff-outside-cohort | C2 (done: all pass) |
| VC11 | Stage timings and peak memory in every report | C1 onward |
| VC12 | Spearman redundancy table of all similarity columns and degree | C2 (done, section 11.4) |

---

## 8. C1 implementation

| File | Role |
|---|---|
| `sql/analytics/similarity/q10_wallet_market.sql` | Wallet x market incidence; appended to the Phase B Q0 scope CTE (scope stays defined in one place) |
| `pipeline/similarity/params.py` | Approved parameters (D-028), library version |
| `pipeline/similarity/sources.py` | Runs Q10 and the Phase B Q9 reference totals on gold (READ ONLY snapshot) or local DuckDB; no Phase B module is modified |
| `pipeline/similarity/incidence.py` | Incidence per window, cohort, sparse matrix, market sizes, order-independent content hash |
| `pipeline/similarity/metrics.py` | Jaccard summaries in row blocks; pair counts by shared-market threshold; independent brute-force reference |
| `pipeline/similarity/empirical.py` | Mid-rank percentile, upper-tail p-value, Monte Carlo SE (used from C3) |
| `pipeline/similarity/reconcile.py` | CLI: build incidence, run VC3, write a report (written last, `validated` only if every check passes) |
| `pipeline/similarity/provenance.py` | Git commit and dirty-tree detection (read-only `git --no-optional-locks status`) |
| `tests/test_similarity_units.py` | VC1 hand fixture (every metric), VC2 brute-force agreement and block-size invariance, VC9 edge cases, percentile vs p-value, dirty-tree rules |
| `tests/test_similarity_pipeline.py` | Q10 on a hand-built gold fixture (window and scope filtering, kickoff boundary), reconciliation pass and failure cases, full local regression and VC8 |

Run (from the repository root):

```bash
python -m pipeline.similarity.reconcile --source gold     # authoritative; needs a clean tree or --allow-dirty
python -m pipeline.similarity.reconcile --source local    # development (local bronze + graph extract)
```

Output: `data/local/similarity/incidence_check_<run_id>.json`.

VC3 checks in the report:

| Check | Compared with |
|---|---|
| Incidence rows (`all`) = wallet-game rows; wallets; markets; trades; pregame trades | Gold Q9 reference totals from the same snapshot |
| Unique wallet x market; `trades >= 1`; `0 <= pre_trades <= trades` | Structure |
| Every wallet x market `trades` and `pre_trades` | Validated graph extract `TRADED` rows (independent of the gold run; partly circular for the local source, which is rebuilt from that extract) |
| Pregame incidence rows | Graph extract `pregame_traded_rows` |
| Every wallet's `d_i` and `d_i^pre` | Linked validated Phase B run `n_games`, `n_games_pre` (all 20,740) |
| Cohort sizes; pregame cohort is a subset of the all-trade cohort | Phase B run counts |
| Pairs sharing 1+, 2+, 3+ markets, both cohorts | Gold-confirmed Phase A profile (`docs/analytics/profile/summary_gold.json`), computed there by a separate dense method |

### 8.1 C1 results (local source, 2026-11-18)

Local run `incidence_check_20261118T192114Z_fc9612` (sandbox, Python 3.10, pandas 2.3): **status `validated`, 27 of 27 checks pass, 0 skipped.** Linked: Phase B local run `trader_features_20261118T064508Z_a1e9fc`, graph extract `graph_extract_20261118T065524Z_ac07cf`, Phase A gold profile.

| Quantity | Value |
|---|---|
| Wallet x market rows (`all` / `pre`) | 100,442 / 47,627 |
| Wallets, markets, trades, pregame trades | 20,740; 136; 306,068; 98,663 (all equal gold reference totals) |
| Graph TRADED comparison | 0 missing rows, 0 differences in `trades` or `pre_trades` |
| Per-wallet degree vs Phase B (20,740 wallets, both windows) | 0 differences |
| Cohorts (`all` / `pre`) | 7,367 / 3,869; pregame cohort is a subset |
| Pairs sharing 1+, 2+, 3+ (`all`) | 10,883,610; 5,660,594; 3,292,633 (equal to the gold profile) |
| Pairs sharing 1+, 2+, 3+ (`pre`) | 2,677,589; 1,161,530; 580,694 (equal to the gold profile) |
| Incidence content hash | `2cc7a647…f7e0d6`; identical on a second extraction (VC8) |
| Timings | query and local rebuild 4.5 s; incidence 0.06 s; pair counts (both windows) 0.4 s; whole command 6.8 s |
| Peak memory (process) | 969 MB, mostly the local bronze rebuild |
| `wallet_summaries` timing (not a C1 deliverable; measured for planning) | `all`: 0.84 to 0.92 s, traced peak 58 / 231 / 921 MB at block rows 256 / 1,024 / 4,096. `pre`: 0.21 to 0.23 s, 30 / 121 / 457 MB |

Gold run (2026-11-18, Jaysen): `incidence_check_20261118T194917Z_d84082`, **27 of 27 pass, 0 skipped**, MySQL 8.4.11, clean tree, peak memory 737.3 MB, query 20.2 s. Its incidence content hash equals the local hash (`2cc7a647…f7e0d6`), so the Gold wallet x market incidence is identical in content to the local one.

Tests: 32 new (24 unit, 8 pipeline), 124 total passing in the sandbox.

Provenance rule (D-028, Q9): reports record `git_commit` and `git_dirty`. A gold run refuses to start from a dirty tree (modified tracked files, or untracked files under `pipeline/`, `sql/`, `graph/`, or `tests/`) unless `--allow-dirty` is passed, in which case the report records it.

---

## 9. Corrections made at approval (2026-11-18)

| # | Proposal said | Corrected |
|---|---|---|
| 1 | One "percentile" column defined with the p-value formula `(1 + #{null >= obs}) / (R + 1)` | Two quantities: mid-rank empirical percentile and upper-tail empirical p-value (4.1) |
| 2 | Null-rigid wallets have a lift of exactly 1 | Wrong: their own row is fixed but other wallets move, so their overlaps still vary (section 4) |
| 3 | With `min_shared = 3`, "a 3-market wallet needs an identical set to count" | Wrong: it needs its 3 markets inside the other wallet's set; identity also needs `d_j = 3` (2.1) |
| 4 | "Real excess remains under N2 (... 1.8x the identical-twin count)" and "Identical high-degree sets are rare under both nulls" | The 1.8x was the neighbour-pair ratio, not twins. Twin ratios from the same exploratory draw: all 507 / 168 = 3.0x (N2) and 507 / 8 ≈ 63x (N1); pre 140 / 51 = 2.7x (N2) and 140 / 10 = 14x (N1). Neighbour-pair ratios (`J >= 0.5`, 2+ shared): all 32,581 / 18,188 = 1.8x (N2); pre 5,228 / 3,686 = 1.4x (N2). High-degree twins under the nulls were **not measured**, so that claim is withdrawn. Counts are wallets with at least one identical wallet, not pairs |
| 5 | C1 Cypher returned only the top-k list | Added C1v, which reproduces every Python metric including total neighbour and identical counts (section 6) |
| 6 | Convergence "below a stated tolerance" | Explicit mixing and Monte Carlo tolerances, MC SE for every null estimate, and the per-wallet BH infeasibility stated (4.1, 4.2) |

All sandbox numbers in the proposal (lifts of about 1.38 / 1.09, twin and pair counts, redundancy correlations, timings) came from one exploratory pass with one null draw each. They motivated design choices; they are not results. C2 and C3 replace them.

---

## 10. C2 to C5 implementation

| File | Role |
|---|---|
| `pipeline/similarity/nulls.py` | N0, N1, N2 generators (curveball; seeds from SHA-256 of window, null, multiplier, draw; only `random.random()`, which Python guarantees across versions); margin checks (VC6); perturbation; rigid share |
| `pipeline/similarity/simulate.py` | Runs draws (optional process pool; results independent of worker count), keeps only per-wallet top-k and population statistics, resumable per-draw cache keyed by library version, incidence hash, and parameters |
| `pipeline/similarity/convergence.py` | Mixing pilot comparisons and multiplier choice; Monte Carlo tolerance checks |
| `pipeline/similarity/extract.py` | C2 + C3 CLI: VC3 again, observed metrics, sensitivity grid, pilot, main draws, per-wallet null columns, population tests, null ladder, calibration, redundancy, pre vs all comparison, VC10, files and manifest |
| `pipeline/similarity/registry.py`, `validate.py`, `dataset.py`, `s3.py` | Column registry (37 columns, all set `G`); VC10 checks; loader that refuses unvalidated or modified runs; S3 publish (reuses the Phase B controls) |
| `pipeline/similarity/queries.py` | Loads Cypher and composes SQL for both windows; normalizes and compares results across engines |
| `pipeline/similarity/compare.py` | Compares two runs: `identity` (same seed: content and summary hashes) or `robustness` (different seeds: criteria R1 to R8, 4.5); also checks a pilot-only report's multipliers. `extract.py --seed` and `--pilot-only` produce the robustness runs; the loader ignores non-default seeds unless a run is named explicitly |
| `pipeline/similarity/crosscheck.py` | C4 CLI (VC4): C1v, C1, C2s, C2, C3 checks on 30 degree-stratified wallets per window, plus TRADED scope check; READ transactions only |
| `pipeline/similarity/benchmark.py` | C5 CLI (VC5): equivalence first, then warm-ups and timed alternating runs, EXPLAIN ANALYZE and PROFILE, Python bulk vs extrapolated per-wallet cost; JSON and Markdown reports |
| `graph/cypher/*.cypher` | C1, C1v, C2, C2s, C3 |
| `sql/analytics/similarity/s0_wm_{all,pre}.sql`, `s_pairs.sql`, `s1`..`s4` | SQL equivalents of C1v, C1, C2, C3 |
| `tests/test_similarity_nulls.py`, `tests/test_similarity_queries.py` | 38 tests: margins, determinism, worker and cache independence, planted and null-generated fixtures, rigid wallets, mixing and MC rules, build and write and load and publish; SQL semantics vs Python, cross-check and benchmark logic, read-only query files |

Material implementation decisions:

| Decision | Reason |
|---|---|
| N0 is computed with the same R as N1 and N2 and reported at population level only (no per-wallet columns) | Schema approved 37 columns (N1, N2 per wallet); N0 is the popularity step of the ladder |
| Pilot draws at the chosen multiplier are reused as the first main draws (same seeds) | No bias (identical draws by construction); saves time |
| Draw cache under `data/local/similarity/cache/` (gitignored), `--no-cache` to disable | Long runs can resume; cached draws were checked against recomputation (3 of 3 identical) |
| `crosscheck` and `benchmark` also accept `provisional` runs | They use only observed columns, which do not depend on the null criteria; reports record the run status. With D-029 adopted, the default Gold run is `validated` |
| Process pool default `min(4, CPU count)` | Each worker peaks around 0.4 GB; fits 16 GB comfortably |
| `peak_memory_largest_worker_mb` added to the manifest | Main-process RSS does not include workers |

## 11. Results (local source, validated: 123 of 123 checks under D-028 as amended by D-029; robust across seeds; Gold rerun pending)

Run: `trader_similarity_20261119T201507Z_2d54bd` (validated, default parameters). Earlier runs `..._201653Z_1cc091` and `..._202407Z_e9722e` (provisional before approval) have the identical parquet content hash `f49a2f09fe1d9193…`; their summary files differ only by a field added later (`convergence.*.rule`). Independent seed 20261119 (`..._202700Z_a03000`, validated) reproduces every headline figure within the 4.5 tolerances. Source: local bronze rebuild, whose incidence is identical in content to Gold (section 8.1). Because every result is a deterministic function of the incidence and the seeds, the Gold run is expected to reproduce the same content hash; that is **expected, not yet observed**.

### 11.1 Observed similarity

| | All trades (7,367) | Pregame (3,869) |
|---|---|---|
| Mean top-5 Jaccard | 0.482 | 0.427 |
| Top-5 Jaccard, 5th / 25th / 50th / 75th / 95th percentile | 0.296 / 0.373 / 0.456 / 0.550 / 0.781 | 0.276 / 0.342 / 0.410 / 0.500 / 0.640 |
| Mean max Jaccard | 0.552 | 0.504 |
| Wallets with an identical-set wallet | 507 (6.9%) | 140 (3.6%) |
| Wallets with at least one neighbour (J >= 0.5, 3+ shared) | 3,908 (53.0%) | 1,572 (40.6%) |
| Neighbour pairs (counted, not stored) | 26,305 | 2,815 |
| Mean top-5 by degree: 3 / 4-5 / 6-10 / 11-20 / 21+ | 0.523 / 0.489 / 0.454 / 0.473 / 0.470 | 0.474 / 0.443 / 0.407 / 0.383 / 0.390 |

Small participation histories have the highest raw Jaccard (a 3-market wallet reaches 0.5 by sharing 2 of 4 combined markets), which is why raw values are compared only within degree bands or against the null.

### 11.2 Null ladder: how much is activity, popularity, and timing

Mean top-5 Jaccard under each null (400 draws; null SD 0.0004 to 0.0008):

| | Observed | N0 activity only | N1 + popularity | N2 + week timing | Shares of excess over N0: popularity / timing / residual |
|---|---|---|---|---|---|
| All | 0.482 | 0.332 | 0.348 | 0.441 | 11% / 62% / 27% |
| Pre | 0.427 | 0.306 | 0.323 | 0.393 | 14% / 58% / 28% |

By degree band the residual share ranges from 22% to 33% (`all`) and 25% to 34% (`pre`). Interpretation: most similarity beyond random market choice comes from wallets being active in the same weeks; market popularity contributes little (market sizes vary only about 10x); about a quarter remains after both.

### 11.3 Population-level comparisons (headline inference)

Observed value vs N2 (primary) and N1, 400 draws each. Every observed statistic exceeded all 400 draws of every null, so every upper-tail p equals the minimum attainable `1/401 = 0.0025` (MC SE 0.0025). The standardized differences give the scale.

| Statistic | All: observed | N2 mean (95% null range) | Ratio N2 | Ratio N1 | Pre: observed | N2 mean (95% range) | Ratio N2 | Ratio N1 |
|---|---|---|---|---|---|---|---|---|
| Mean top-5 Jaccard | 0.482 | 0.441 (0.440 to 0.443) | 1.092 | 1.385 | 0.427 | 0.393 (0.391 to 0.395) | 1.087 | 1.322 |
| Wallets with identical set | 507 | 154 (124 to 184) | 3.30 | 48.9 | 140 | 45 (29 to 62) | 3.14 | 34.8 |
| Neighbour pairs | 26,305 | 13,220 (12,897 to 13,539) | 1.99 | 7.22 | 2,815 | 1,927 (1,816 to 2,033) | 1.46 | 13.0 |
| Wallets with a neighbour | 3,908 | 3,174 (3,114 to 3,229) | 1.23 | 5.42 | 1,572 | 1,100 (1,055 to 1,145) | 1.43 | 7.17 |
| Standardized difference vs N2 (top-5 / identical / pairs) | 63.5 / 24.1 / 77.3 | | | | 40.8 / 10.5 / 16.2 | | | |

Monte Carlo uncertainty of the population lift is negligible (95% half-width 0.0002 to 0.0003).

### 11.4 Per-wallet null quantities (descriptive only)

| | All N2 | All N1 | Pre N2 | Pre N1 |
|---|---|---|---|---|
| Median lift, **full cohort** (5th to 95th percentile) | 1.040 (0.858 to 1.528), n = 7,367 | 1.274 (0.944 to 2.393) | 1.061 (0.847 to 1.454), n = 3,869 | 1.277 (0.925 to 1.992) |
| Share of wallets with p <= 0.05 | 26.0% | 66.7% | 25.5% | 61.3% |
| Same, by degree 3 / 4-5 / 6-10 / 11-20 / 21+ (N2) | 16% / 19% / 27% / 36% / 37% | | 15% / 22% / 27% / 39% / 35% | |

If N2 held for every wallet, at most about 5% would have p <= 0.05; 26% do. This is a population-level calibration statement. It does not identify which wallets are "really" similar (no multiple-testing-valid per-wallet flag is possible at R = 400; see 4.1), and per-wallet p-values are not independent.

### 11.5 Pregame vs all-trade (paired, 3,869 wallets in both cohorts)

These are **paired-cohort** figures: the 3,869 wallets of the pregame cohort, each measured in both windows. They are not the full-cohort figures in 11.4. The pregame values are the same in both tables (the pregame cohort is the same set of wallets), but the all-trade values here cover only those 3,869 wallets.

| Median over the 3,869 paired wallets | Pregame window | All-trade window | Full all-trade cohort (7,367), for reference |
|---|---|---|---|
| Top-5 Jaccard | 0.410 | 0.426 | 0.456 |
| N2 lift | 1.061 | 1.029 | 1.040 |

Top-5 Jaccard: Spearman 0.758 between windows. N2 lift: Spearman 0.642; higher in the pregame window for 63% of paired wallets. N2 percentile: Spearman 0.623. Pregame participation is less similar in raw terms but slightly more in excess of timing, with moderate rank agreement, so the two windows are related but not interchangeable.

### 11.6 Sensitivity and redundancy (VC12)

- `k`: top-k at k = 3 and 10 has Spearman 0.991 and 0.987 (`all`), 0.987 and 0.979 (`pre`) with k = 5. Rankings are robust to `k`.
- Neighbour rule (share of wallets with a neighbour, `all` / `pre`): tau 0.3: 91% to 98% / 84% to 96%; tau 0.5: 53% (3 shared) and 62% (2 shared) / 41% and 54%; tau 0.7: 21% / 13% (shared threshold irrelevant). Neighbour counts are threshold-driven; only tau 0.5 with 3 shared is stored.
- Spearman above 0.9 (`all`): degree vs co-participants 0.970; share-any vs co-participants 0.901; max vs top-k Jaccard 0.942; N2 lift vs N2 percentile 0.955 (`pre` similar). Top-k Jaccard vs degree -0.255; N2 lift vs degree 0.056. Co-participation counts are breadth measures, as expected; top-k is the primary measure; lift and percentile carry the same ranking.

### 11.7 Statistical significance vs practical significance

| | Statistical | Practical |
|---|---|---|
| What it says | Every population statistic is beyond all 400 null draws (p = 0.0025, the floor set by R), with standardized differences of 10 to 77 against N2 (larger against N0 and N1) | How large the excess is in the data's own units |
| Why it is so strong | The null SD of a cohort-wide mean is tiny (0.0004 to 0.0008 Jaccard) because thousands of wallets are averaged. Large z values reflect precision, not importance | |
| Mean top-5 Jaccard | Beyond every N2 draw | +0.041 (all: 0.482 vs 0.441) and +0.034 (pre: 0.427 vs 0.393); about 9% above N2. Small at the typical wallet |
| Typical wallet | | Median N2 lift 1.040 (all) and 1.061 (pre); 74% of wallets have p > 0.05 against N2 |
| Exact overlap | Beyond every N2 draw | Largest practical excess: 507 vs about 154 wallets with an identical set (all), roughly 350 more than timing and popularity predict (4.8% of the cohort); 140 vs about 45 (pre) |
| Neighbour structure | Beyond every N2 draw | About 2x the neighbour pairs (all) and 1.5x (pre) |

Conclusion: at the population level the excess is statistically significant under each specified null model (every observed statistic exceeds all 400 draws, p = 0.0025, the smallest attainable), but practically modest for most wallets. It is concentrated in a minority of wallets, especially exact market-set overlap and higher-degree wallets (11.4). None of this is evidence of coordination or shared intent.

## 12. Architecture justification (polyglot persistence)

| Workload | Engine | Evidence |
|---|---|---|
| Bulk similarity for every cohort wallet, null models | Python (scipy sparse, row blocks) | Observed pass for both windows 1.1 s; one N2 draw about 1 s single-threaded; 3,300 draws took about 16 minutes on 4 sandbox cores (cumulative over resumed invocations; a single cold run has not been timed). Pairs are never materialized (5.66M pairs share 2+ markets in `all`) |
| One wallet's neighbours, pair explanation, neighbour markets | Neo4j (live Cypher on TRADED) | Validated against Python (302 of 302) and SQL (0 mismatches). Full benchmark median 0.33 to 0.40 s per query from the client, nearly flat in wallet degree; comparable to SQL on the like-for-like window, 2.3 to 2.9x faster where gold has no pregame wallet x market table (16.3) |
| Authoritative activity, reconciliation | MySQL gold | Gold incidence equals the local rebuild in content (C1) |

Engine split from the full benchmark (16.3): computing every cohort wallet's similarity takes 0.97 s (`all`) and 0.26 s (`pre`) in Python, against an extrapolated 32 to 44 min (`all`) and 25 to 59 min (`pre`) if issued as one query per wallet in either database, about 2,000 to 13,000 times longer. This is the decisive evidence for the engine split (Python for bulk, a database for single-wallet queries). Between the two databases, single-wallet latency is comparable; the case for Neo4j rests on the query model (multi-hop patterns from one start node, no gold schema change) and its flatter latency across wallet degree, not on raw speed. Local DuckDB timings (about 0.01 s per wallet) are not comparable to RDS or AuraDB and are not used as evidence.

## 13. Limitations

- Taker fills only (D-020): makers are invisible, and shared markets do not mean the wallets traded with each other.
- Participation similarity is not coordination, shared intent, the same actor, or similar behaviour. Identical sets can be coincidence, automation, or one actor with several wallets; the data cannot separate these.
- Weeks 1 to 9, 136 markets, 2026 REG only; one moneyline market per game. Results will change as Gold adds weeks.
- Cohorts condition on activity (3+ markets), so findings describe active wallets only, and the pregame cohort is a selected subset.
- The nulls assume that, within a week, a wallet's market choices are exchangeable given margins. Residual similarity under N2 may reflect team affinity, kickoff-slot habits, or game-day attention, which no null models.
- Fully rigid wallets (6 across windows) have uninformative N2 columns (lift exactly 1).
- Per-wallet p-values and percentiles are descriptive; the minimum p is 1/(R+1) and wallets are not independent. Population tests are capped at p = 0.0025 by R; standardized differences carry the scale.
- A1 (mixing rule) was adopted after the pre-specified D-028 rule failed (approved, D-029); the failed run is preserved. The primary null N2 passes either rule.
- Hardware and network differ between RDS and AuraDB Free, so benchmark latency mixes engine and deployment effects.

## 14. Reproducibility

| Item | How |
|---|---|
| Inputs | Gold incidence (Q10) in one READ ONLY snapshot; content hash recorded (`incidence_content_sha256`) |
| Parameters | `params.py` (D-028, D-029); every run records scope, similarity parameters, null parameters, chosen multipliers, tolerances |
| Randomness | Per-draw seeds from SHA-256 of (seed, window, null, multiplier, draw); `random.random()` only; pools sorted before shuffling. Results do not depend on worker count, cache, or block size (tested) |
| Outputs | Order-independent content hash of the parquet; file SHA-256s; manifest written last |
| Repeat check (local) | Rerun gave identical parquet content hash and identical summary file hash; independent seeds pass R1 to R8 (4.5) |
| Gold vs local | First Gold run `..._204740Z_d60854` (commit `aea1783`): I1 and I2 passed, I3 **failed** on a platform floating-point difference (14.1). After the fix, Gold run `trader_similarity_20261119T223359Z_2fcbc3` (commit `a31c06c`) vs local `..._222818Z_0e246e`: **identity 3 of 3** (incidence, parquet content hash `f49a2f09…`, summary file) |

Commands:

```bash
python -m pipeline.similarity.extract --source gold --no-cache     # validated if all 123 checks pass
python -m pipeline.similarity.compare <gold_run_id> trader_similarity_20261119T222818Z_0e246e   # identity vs local
python -m pipeline.similarity.crosscheck        # Neo4j vs Python (VC4)
python -m pipeline.similarity.benchmark         # SQL vs Cypher (VC5) and engine-split evidence
```

### 14.1 Platform-dependent floating point in the Bonferroni multiplier (found 2026-11-19, fixed)

The first Gold vs local identity check passed I1 (incidence) and I2 (parquet content hash) but failed I3 (summary file identity). A field-by-field comparison of the two summaries found exactly 122 differing values, all in `convergence`: 108 `z` fields (`2.7343687865331763` on Gold vs `2.734368786533176` locally, 1 ULP) and 14 `tolerance` fields (`z x combined SE`, 1 to 2 ULP; tolerances at their fixed floor do not use `z` and matched). Every other value (observed metrics, null statistics, population tests, ladder, MC values, calibration, sensitivity, redundancy) and every pass/fail flag were identical; the smallest pass margin was 0.00089.

Root cause: `statistics.NormalDist().inv_cdf` depends on the platform math library, and its last bit differs between macOS arm64 / Python 3.13 (Gold run) and Linux / Python 3.10 (sandbox). A 40-digit reference puts all computations within about 6e-15 of the true value, so neither machine is wrong. The reproducibility design covered random draws and integer Jaccard but not this one library-dependent constant.

Fix (approved 2026-11-19): `convergence.z_multiplier` rounds the Bonferroni z to 6 decimals (`2.734369` for 8 statistics). The rounded value is identical on every platform; the tolerance change is below 1e-6 and no pass/fail flag or chosen multiplier changed (local rerun `..._222818Z_0e246e`: 123 of 123, same parquet hash, 108 `z` and 18 `tolerance` fields changed, all flags identical). I3 remains an exact identity check. Regression test: `test_bonferroni_z_is_fixed_precision_and_platform_independent`. Library version 0.2.1.

## 15. Pending validation

| Check | Status | Who |
|---|---|---|
| Approval of A1 and A2 (D-029) | **Approved 2026-11-19**; adopted as defaults | Done |
| Convergence robustness across independent seeds (4.5) | **Passed locally**: 26 of 26 (full run, seed 20261119); pilot-only seed 20261120 chose the same multipliers | Done (local) |
| Gold similarity run (C2 + C3) | **Passed** 123 of 123 (`..._223359Z_2fcbc3`, 729.7 s, 844.6 MB); exact identity with local 3 of 3 | Done |
| Neo4j cross-check, 30 wallets per window, all seven metrics (VC4) | **Passed** 302 of 302, status validated (`similarity_crosscheck_20261119T210838Z_79fc7f`, against Gold run `d60854`) | Done |
| SQL vs Cypher equivalence (VC5) | First smoke test `..._211215Z_15df48` failed 4 of 32 (sort order, 6.1). After the fix, smoke test `similarity_benchmark_20261119T224751Z_ea81af`: **validated, 0 mismatches, 32 of 32** | Done |
| Full performance benchmark | **Done**: `similarity_benchmark_20261119T225538Z_a77f56`, validated, 0 mismatches, 480 timings per query, window, and engine (16.3) | Done |
| Python 3.13 / pandas 3 run of the new modules | **Passed**: 166 of 166 tests and all Gold runs on Jaysen's environment | Done |

## 16. Independent validation record (Phase C closure)

### 16.1 Validated results (Jaysen's environment: macOS arm64, Python 3.13.11, MySQL 8.4.11 on RDS, Neo4j 5.27 Aura)

| Check | Run or report | Result |
|---|---|---|
| Automated tests | commit `a31c06c` | 169 of 169 |
| C1 incidence vs Gold (VC3) | `incidence_check_20261118T194917Z_d84082` | 27 of 27, 0 skipped |
| Similarity dataset on Gold (VC3, VC6, VC7, VC10) | `trader_similarity_20261119T223359Z_2fcbc3` | **validated, 123 of 123, 0 skipped**; clean tree; 729.7 s with 4 workers (pilot 221.7 s, main draws 477.6 s); peak memory 844.6 MB main, 581.9 MB largest worker; multipliers N1 20, N2 10 in both windows |
| Gold vs local identity (VC8 across machines) | `compare_..._2fcbc3__..._0e246e` | **3 of 3**: incidence, parquet content hash `f49a2f09…`, summary file byte-identical. Every published number in section 11 is therefore reproduced exactly from Gold |
| Neo4j vs Python (VC4) | `similarity_crosscheck_20261119T210838Z_79fc7f` | **302 of 302**: scope check and all seven metrics for 30 degree-stratified wallets per window, plus C1, C2s, C2, C3 consistency. Run against Gold run `d60854`, whose parquet content is identical to `2fcbc3` |
| SQL vs Cypher equivalence (VC5) | `similarity_benchmark_20261119T224751Z_ea81af` | **0 mismatches**, 32 of 32 query, window, and wallet combinations identical row for row |
| Seed robustness | local, section 4.5 | 26 of 26 criteria |

Issues found by independent validation and fixed: the Bonferroni multiplier's platform-dependent last bit (14.1) and a MySQL collation sort-order difference (6.1). Both fixes have regression tests; no result changed.

### 16.2 Benchmark smoke test (preliminary; superseded by 16.3)

`similarity_benchmark_20261119T224751Z_ea81af`: 1 wallet per degree stratum (minimum, median, 90th percentile, maximum) per window, 3 warm-ups, **3 timed runs**, so each cell below has only n = 12 timings (4 wallets x 3 runs). Its purpose was to confirm equivalence and that the harness works. The timings are indicative only. Instance class, region, and client location were not recorded.

Median client time in ms (p95 in brackets):

| Query | `all` SQL | `all` Cypher | `pre` SQL | `pre` Cypher |
|---|---|---|---|---|
| wallet_summary | 404 (708) | 415 (574) | 968 (1,185) | 414 (582) |
| neighbours | 364 (1,131) | 429 (565) | 968 (1,060) | 425 (640) |
| pair_detail | 206 (1,208) | 367 (598) | 1,044 (1,946) | 361 (801) |
| neighbour_markets | 457 (732) | 411 (605) | 966 (1,000) | 396 (652) |

Preliminary observations, to be confirmed or revised by the full benchmark:

- **`all` window (like-for-like grain):** SQL and Cypher medians are within the same range (about 0.2 to 0.46 s), with no consistent winner.
- **`pre` window:** SQL is 2.3 to 2.9x slower (about 1.0 s vs 0.4 s). This reflects the different storage grain (SQL aggregates `fact_trade` because gold has no pregame wallet x market table, D-028) as much as the engine.
- **Neo4j client times are nearly flat** (0.36 to 0.43 s) across queries and wallet degree, while Neo4j reports results available after 56 to 143 ms on the server. Most client time is therefore round trip and per-call session overhead to the remote AuraDB instance, not query work.
- **Engine split:** Python bulk computation for every cohort wallet takes 0.95 s (`all`) and 0.25 s (`pre`). Issuing one query per wallet would take an extrapolated 2,821 to 2,959 s (`all`) and 1,549 to 3,745 s (`pre`). That is about 3,000 to 15,000 times longer, and this conclusion does not depend on the precise latencies.
- Server-side profiles (MySQL EXPLAIN ANALYZE, Neo4j PROFILE db hits: about 54K to 97K for the neighbour queries, 4K to 6K for pair detail) are stored in the report for one median-degree wallet per window. They are not interpreted from a single execution.

### 16.3 Full performance benchmark (validated)

Run `similarity_benchmark_20261119T225538Z_a77f56` (2026-11-19, 22:55 to 00:11 UTC, 76 minutes) against Gold run `2fcbc3`. Protocol as in section 6: 3 warm-ups, then 30 timed runs per query and wallet, alternating which engine goes first.

* **Wallets:** 5 per degree stratum (minimum, median, 90th percentile), but 1 at the maximum, because a single wallet holds the maximum degree in each window (131 pre, 136 all). That makes 16 wallets per window and **480 timings per query, window, and engine**.
* **Equivalence:** all 128 query, window, and wallet combinations returned identical results in both engines (**0 mismatches**) before timing.
* **Not recorded:** instance class, region, and client location (`--rds-class`, `--aura-region`, `--client-location` were not set). Client: macOS arm64, Python 3.13.11. Servers: MySQL 8.4.11 on RDS (buffer pool 128 MB); Neo4j 5.27 Aura (AuraDB Free).

**Client wall time, all wallets (ms):** median (p95)

| Query | `all` SQL | `all` Cypher | `pre` SQL | `pre` Cypher |
|---|---|---|---|---|
| wallet_summary (C1v) | 261 (614) | 365 (537) | 918 (1,069) | 394 (554) |
| neighbours (C1) | 269 (661) | 365 (524) | 920 (1,141) | 391 (569) |
| pair_detail (C2) | 97 (1,044) | 325 (484) | 1,000 (1,782) | 343 (520) |
| neighbour_markets (C3) | 268 (660) | 365 (534) | 912 (1,106) | 399 (584) |

**Median by wallet degree, `all` window (ms), SQL / Cypher:**

| Query | Degree 3 | 6 | 25 | 136 |
|---|---|---|---|---|
| wallet_summary | 196 / 348 | 257 / 349 | 440 / 397 | 634 / 510 |
| neighbours | 198 / 346 | 264 / 349 | 466 / 395 | 700 / 490 |
| pair_detail | 82 / 324 | 89 / 319 | 238 / 330 | 1,062 / 484 |
| neighbour_markets | 198 / 349 | 264 / 353 | 429 / 397 | 672 / 538 |

In the `pre` window, SQL is flat at about 0.88 to 1.06 s for every degree except the maximum (up to 1.8 s for pair_detail). Cypher is 0.33 to 0.41 s for degrees 3 to 20 and 0.50 to 0.56 s at the maximum.

**Findings (measured):**

1. **Like-for-like window (`all`, both engines read a wallet x market grain):**
   * SQL has the lower median: about 25% to 30% below Cypher for the three neighbour-based queries, and 3.4x lower for pair detail.
   * SQL also has the heavier tail (p95 0.61 to 1.04 s vs 0.48 to 0.54 s).
   * SQL latency grows with wallet degree (about 3x from degree 3 to 136), while Cypher's grows about 1.5x.
   * The engines cross over around the 90th-percentile degree: SQL is faster for typical wallets, and Cypher for the most active ones.
2. **Pregame window:** Cypher is 2.3 to 2.9x faster at the median. The SQL side must aggregate `fact_trade` on every query, because gold has no pregame wallet x market table (no schema change, D-028). This is a storage-design effect as much as an engine effect.
3. **Neo4j overhead:** Neo4j reports results available after 1 to 88 ms on the server (PROFILE, median-degree wallet). Its client time of 0.32 to 0.40 s is therefore mostly round trip and per-call session overhead to the remote AuraDB Free instance. A pooled session or a co-located client would lower it; that was not tested.
4. **Engine split:**

   | Window | Python bulk (all cohort wallets) | One SQL query per wallet, extrapolated | One Cypher query per wallet, extrapolated | Ratio |
   |---|---|---|---|---|
   | `all` (7,367) | 0.97 s | 1,907 s (32 min) | 2,614 s (44 min) | about 2,000 to 2,700x |
   | `pre` (3,869) | 0.26 s | 3,532 s (59 min) | 1,523 s (25 min) | about 5,800 to 13,400x |

5. **Server-side profiles** (Neo4j db hits: about 54K to 97K for neighbour queries, 4K to 6K for pair detail) are stored for one median-degree wallet per window. MySQL `EXPLAIN ANALYZE` root timings from a single execution do not separate CTE materialization reliably, so they are recorded but not interpreted.

**Smoke test vs full run:** the full run confirms the smoke test's pregame and engine-split findings. It revises the smoke test's "no consistent winner" for the `all` window: with 40 times more timings, SQL has the lower median there for typical wallets.

**Limitations:**

* RDS and AuraDB Free run on different hardware and at different network distances, and neither was recorded.
* Client timings include network latency.
* Only 16 wallets per window, with a single wallet in the maximum stratum.
* Results apply to 2026 weeks 1 to 9 (100,442 wallet x market rows). Relative performance at larger scale was not measured.

### 16.4 What Phase C establishes

- **Participation similarity:** a validated, reproducible per-wallet dataset (37 columns, set `G`, never a clustering input) for both windows.
- **Null comparison:** wallets' market participation is more similar than activity, popularity, and week timing explain together. The excess is statistically significant at the population level under the specified null models (p = 0.0025, the smallest attainable with R = 400) but practically modest at the typical wallet, and concentrated in exact market-set overlap (section 11).
- **Architecture:** Python serves bulk similarity (2,000 to 13,000 times faster than per-wallet database queries) and Neo4j serves single-wallet relationship queries. All three engines are validated against each other and against Gold. Measured single-wallet latency is comparable between SQL and Cypher where both read the same grain; Neo4j's advantages are the query model and flatter latency across wallet degree, and it is clearly faster only where gold lacks a pregame wallet x market table.
- **What it does not establish:** coordination, shared intent, the same actor, or behavioural similarity.

