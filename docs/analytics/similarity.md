# Trader participation similarity (Phase C)

Status (2026-11-18): **C0 approved (D-028). C1 implemented; awaiting Gold reconciliation and review. C2 not started.**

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

## 4. Null models (C3; design approved, not built)

| Null | Preserves | Method | Role |
|---|---|---|---|
| N0 | Each wallet's degree | Uniform random markets | Popularity step only |
| N1 | Wallet degree and market size within the cohort, exactly | Curveball (Strona et al. 2014) on the full matrix | Secondary |
| **N2** | N1 plus each wallet's per-week degree and each market's size | Curveball within each week's columns | **Primary** |

**Null-rigid wallets.** A wallet active in every market of a week cannot change its markets in that week under N2. Its lift is **not** fixed at 1: its own row stays the same, but other wallets' rows are randomised, so its overlaps `s_ij` and `J_ij` still change. Rigidity only means the null tests how other wallets arrange around it, not how it chose markets. C3 reports each wallet's rigid share (markets in fully occupied week blocks / `d_i`) as a diagnostic, and the share of the cohort that is rigid.

### 4.1 Per-wallet null quantities

For wallet `i`, with `T_i` the observed `topk_jaccard` and `T_i^(r)` its value in null draw `r = 1..R` (`R = 200`):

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

---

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
| `graph/cypher/c3_neighbour_markets.cypher` | Markets traded by C1's neighbours, with neighbour counts and whether `$wallet` traded them |

C1v (planned; validated in C4):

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

---

## 7. Validation plan

| Code | Check | Milestone |
|---|---|---|
| VC1 | Hand-built fixtures with hand-computed metrics, including window filtering | C1 (done) |
| VC2 | Independent brute-force reference (exact fractions) on random data; equality across block sizes | C1 (done) |
| VC3 | Gold reconciliation of incidence, degrees, cohorts, and pair counts | C1 (run on Gold pending) |
| VC4 | Python vs Cypher (C1v) on 30 wallets, both windows | C4 |
| VC5 | SQL vs Cypher identical result sets | C5 |
| VC6 | Null margins exact; planted-structure and null-generated fixtures | C3 |
| VC7 | Mixing and Monte Carlo tolerances (4.2) | C3 |
| VC8 | Same seed gives the same content hash | C1 (incidence), C2, C3 |
| VC9 | Edge cases (below-threshold degree, empty window, cohort not larger than `k`, identical wallets, no shared markets, null mean 0) | C1 (metrics), C3 (nulls) |
| VC10 | Ranges and NULL-iff-outside-cohort | C2 |
| VC11 | Stage timings and peak memory in every report | C1 onward |
| VC12 | Spearman redundancy table of all similarity columns and degree | C2 |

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

Gold run: **pending** (Jaysen runs `--source gold`; the sandbox cannot reach RDS). Because the local rebuild already matches gold on every wallet-market row, any gold difference would point to a change in gold since the Phase B run, not to Phase C code.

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
