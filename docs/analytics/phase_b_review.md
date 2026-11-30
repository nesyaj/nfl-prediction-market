# Phase B review: trader wallet feature library

Status (2026-11-18): **approved.** Gold run validated (67 of 67 checks), gold vs local `RESULT: MATCH`, 92 of 92 tests pass on the project environment (Python 3.13, pandas 3). No clustering. Similarity and community analysis are independent workstreams and are not in this dataset.

## 1. What was built

| Piece | Where |
|---|---|
| Parameterized SQL library (MySQL 8, one scope CTE, 7 queries) | `sql/analytics/features/` |
| Feature pipeline: sources, derivation, registry, validation, extract CLI, compare, S3, notebook loader | `pipeline/features/` (run guide: `pipeline/features/README.md`) |
| Tests: units, hand-traced SQL fixture, independent full-data reference | `tests/test_features_*.py` (21 new; 92 total pass) |
| Quickstart notebook (loading and input selection only) | `notebooks/trader_intelligence/00_feature_dataset_quickstart.ipynb` |
| Catalog v2.1 (decisions recorded) | `docs/analytics/trader_features.md` |

Decisions applied: within-token BUY/SELL balance (`token_flow_balance`) is descriptive only; similarity features are excluded from both clustering experiments and are not built here; approved cohort, price cut-offs, burst threshold, NULL handling, and historical flag.

## 2. The dataset

`wallet_features.parquet`: 20,740 wallets x 78 columns, raw values.

| Role / set | Columns | Meaning |
|---|---|---|
| A (activity-inclusive only) | 8 | absolute scale: trades, games, BUY/SELL/total notional, ticket size, weeks active, longest streak |
| AB (both experiments) | 41 | scale-free behaviour, including 5 has-activity indicators |
| D (descriptive only) | 5 | `token_flow_balance`, winner-token BUY/SELL shares, `close_drift_prob`, `seen_in_prior_seasons` |
| S (stratifiers, labels) | 6 | first/last week, recency, censoring, active span, top BUY team |
| Supports | 15 | denominators that decide when a ratio exists |
| Key and cohort flags | 3 | `proxy_wallet`, `in_cohort` (6,041), `in_cohort_sensitivity` (3,586) |

Experiment A uses 49 inputs and experiment B 41. Both lists are stored in every manifest, so a notebook always uses the inputs of the run it loaded.

### Distribution in the clustering cohort (6,041 wallets, local run `trader_features_20261118T063906Z_c1ef7a`)

| ID   | Feature                      | Set   | Unit        | NULL   |      p25 |        p50 |        p75 |
|------|------------------------------|-------|-------------|--------|----------|------------|------------|
| A1   | `n_trades`                   | A     | count       | 0%     |   7      |   13       |   26       |
| A2   | `n_games`                    | A     | count       | 0%     |   5      |    8       |   15       |
| A3a  | `buy_notional_usd`           | A     | USD         | 0%     |  53.3    |  257       | 1640       |
| A3b  | `sell_notional_usd`          | A     | USD         | 0%     |   0      |   13.4     |  213       |
| A3c  | `total_notional_usd`         | A     | USD         | 0%     |  71.7    |  340       | 2190       |
| A4   | `trades_per_game`            | AB    | count       | 0%     |   1.2    |    1.58    |    2.22    |
| A5   | `median_trade_notional`      | A     | USD         | 0%     |   4.89   |   14.8     |   90       |
| A7   | `game_coverage_rate`         | AB    | share       | 0%     |   0.125  |    0.188   |    0.297   |
| A8a  | `has_pre`                    | AB    | flag        | 0%     |   0      |    1       |    1       |
| A8b  | `has_post`                   | AB    | flag        | 0%     |   1      |    1       |    1       |
| A8c  | `has_sell`                   | AB    | flag        | 0%     |   0      |    1       |    1       |
| A8d  | `has_gaps`                   | AB    | flag        | 0%     |   1      |    1       |    1       |
| A8e  | `has_multi_week`             | AB    | flag        | 0%     |   1      |    1       |    1       |
| S1   | `team_buy_hhi`               | AB    | index       | 1%     |   0.117  |    0.2     |    0.316   |
| S2   | `team_sell_hhi`              | AB    | index       | 38%    |   0.284  |    0.5     |    0.942   |
| S3   | `team_buy_entropy_norm`      | AB    | index       | 1%     |   0.595  |    0.691   |    0.771   |
| S4a  | `top_buy_team_share`         | AB    | share       | 1%     |   0.19   |    0.293   |    0.435   |
| S5a  | `home_buy_share`             | AB    | share       | 1%     |   0.338  |    0.499   |    0.655   |
| S5b  | `home_sell_share`            | AB    | share       | 38%    |   0.0749 |    0.45    |    0.798   |
| S6   | `max_game_share`             | AB    | share       | 0%     |   0.172  |    0.293   |    0.444   |
| S7   | `slot_entropy_norm`          | AB    | index       | 0%     |   0.559  |    0.705   |    0.823   |
| S8   | `primetime_share`            | AB    | share       | 0%     |   0.154  |    0.294   |    0.493   |
| S9a  | `niche_selection_all`        | AB    | index       | 0%     |   0.277  |    0.376   |    0.477   |
| S9b  | `niche_selection_pre`        | AB    | index       | 27%    |   0.224  |    0.35    |    0.463   |
| R3   | `weeks_active`               | A     | count       | 0%     |   2      |    3       |    5       |
| R4   | `active_week_ratio`          | AB    | share       | 2%     |   0.333  |    0.5     |    0.75    |
| R5   | `longest_streak_weeks`       | A     | weeks       | 0%     |   2      |    2       |    4       |
| R6   | `return_rate`                | AB    | share       | 2%     |   0.333  |    0.5     |    0.8     |
| R7   | `mean_gap_weeks`             | AB    | weeks       | 15%    |   1      |    1       |    1.6     |
| R9   | `activity_trend`             | AB    | ln-USD/week | 10%    |  -0.769  |   -0.437   |   -0.171   |
| Y1   | `pregame_trade_share`        | AB    | share       | 0%     |   0      |    0.286   |    0.708   |
| Y2   | `pregame_notional_share`     | AB    | share       | 0%     |   0      |    0.285   |    0.717   |
| Y3   | `median_mins_before_kickoff` | AB    | min         | 27%    |  58      |  230       | 1090       |
| Y4   | `final_hour_share`           | AB    | share       | 27%    |   0      |    0.184   |    0.559   |
| Y5   | `early_share`                | AB    | share       | 27%    |   0      |    0       |    0.362   |
| Y6a  | `near_cert_buy_share`        | AB    | share       | 17%    |   0      |    0       |    0       |
| Y6b  | `near_cert_sell_share`       | AB    | share       | 42%    |   0      |    0.288   |    0.867   |
| Y7   | `trade_size_cv`              | AB    | index       | 0%     |   0.391  |    0.648   |    0.978   |
| Y8   | `max_trade_share`            | AB    | share       | 0%     |   0.105  |    0.186   |    0.284   |
| Y9   | `sell_trade_share`           | AB    | share       | 0%     |   0      |    0.12    |    0.3     |
| Y10  | `sell_notional_share`        | AB    | share       | 0%     |   0      |    0.119   |    0.382   |
| Y11  | `two_sided_game_share`       | AB    | share       | 0%     |   0      |    0       |    0.111   |
| Y12  | `round_trip_game_share`      | AB    | share       | 0%     |   0      |    0.143   |    0.444   |
| Y14a | `pre_buy_vwap`               | AB    | prob        | 28%    |   0.433  |    0.532   |    0.624   |
| Y14b | `pre_sell_vwap`              | AB    | prob        | 84%    |   0.4    |    0.51    |    0.61    |
| Y15  | `longshot_buy_share`         | AB    | share       | 28%    |   0      |    0       |    0.121   |
| Y16  | `favourite_buy_share`        | AB    | share       | 28%    |   0      |    0.152   |    0.518   |
| Y17  | `median_intertrade_secs`     | AB    | sec         | 14%    | 356      | 1780       | 6860       |
| Y18  | `burst_share`                | AB    | share       | 14%    |   0      |    0       |    0.00736 |
| R10  | `seen_in_prior_seasons`      | D     | flag        | 0%     |   0      |    0       |    0       |
| Y13  | `token_flow_balance`         | D     | index       | 0%     |   0.41   |    0.825   |    1       |
| D1   | `winner_token_buy_share`     | D     | share       | 28%    |   0.312  |    0.535   |    0.767   |
| D2   | `winner_token_sell_share`    | D     | share       | 84%    |   0      |    0.51    |    1       |
| D3   | `close_drift_prob`           | D     | prob        | 36%    |  -0.01   |   -0.00454 |    0.00103 |

## 3. Verification

| Check | Result |
|---|---|
| V1 reconciliation to gold totals (same snapshot) | pass: trades 306,068; pregame 98,663; SELL 39,193; wallet-games 100,442; notional within $0.01 |
| V2 ranges, V4 NULL-iff-support (49 checks), indicators, cohort flags | 67 of 67 checks pass |
| Hand trace (V3): real SQL on 7 hand-computed trades | every asserted value matches |
| Independent reference: 22 features recomputed from trade rows with plain pandas | 0 differences on all 20,740 wallets |
| Repeatability (V8): two runs | identical content hash |
| Clean environment: only `requirements-analysis.txt` installed | all tests pass, run validates |
| Gold run (MySQL 8.4.11, pandas 3) | 67 of 67 checks pass |
| Gold vs local comparison | `RESULT: MATCH`; one known, documented difference (section 3.1) |

The gold run confirmed the SQL on the MySQL engine and the pipeline on pandas 3, which the build workspace could not test.

### 3.1 Known discrepancy: `close_drift_prob`

Known discrepancy (gold run `trader_features_20261118T064513Z_7f2ab8` vs local run `trader_features_20261118T064508Z_a1e9fc`, 2026-11-18): `close_drift_prob` differs for **787 wallets**, and nothing else differs.

| Fact | Value |
|---|---|
| Wallets affected | 787 of 11,141 with a defined `close_drift_prob` (7.1%); 520 of them are in the clustering cohort |
| Size of the difference | at most 0.010 (one price tick); median 0.0028 |
| Other columns | all 76 match, including `n_close_drift_buys` and NULL patterns |
| Cause | In 4 of 136 markets the last pregame trades share the same second at prices one tick apart. Gold's `fact_checkpoint_price` takes the trade with the largest `trade_key` (silver load order); the local rebuild cannot see that order |
| Markets | `2026_08_CHI_SEA` (439 affected wallets), `2026_09_JAX_BAL` (434), `2026_05_MIN_NO` (68), `2026_02_DET_BUF` (59); wallets can appear in several |
| Verified | every affected wallet has a qualifying pregame BUY in one of these 4 markets; 0 affected wallets outside them |
| Impact | `close_drift_prob` is descriptive only (set D), never a clustering input. **Gold is authoritative**: use gold runs for any analysis that reports it |


## 4. Gold confirmation commands (completed 2026-11-18)

```bash
cd "/Users/jaysen/Desktop/Cloud Native Data Engineering - Claude/nfl-prediction-market" \
&& source .venv/bin/activate \
&& python -m pip install -r requirements-analysis.txt \
&& python -m pytest \
&& python -m pipeline.features.extract --source local \
&& python -m pipeline.features.extract --source gold \
&& python -m pipeline.features.compare --latest
```

Expected: `pytest` passes; both extracts end with `status=validated (67/67 checks passed)`; compare ends with `RESULT: MATCH` or `IDENTICAL`. The only acceptable difference is `close_drift_prob` (descriptive) for wallets that bought in 4 of 136 markets whose last pregame trades share a second; compare labels it as known. Anything else: send me `data/local/features/compare_*.json`.

S3 upload is separate and comes after the bucket check in `pipeline/features/README.md` (`--upload-s3`).

## 5. Points for your review

1. **High-NULL inputs in the cohort.** `pre_sell_vwap` (84% NULL), `near_cert_sell_share` (42%), `team_sell_hhi` and `home_sell_share` (38%), and the pregame block (27% to 28%). They are kept raw, as approved; Phase D should decide whether sparse SELL-side features enter clustering or stay as sub-population descriptors.
2. **Near-constant features.** `near_cert_buy_share`, `burst_share`, `longshot_buy_share`, and `two_sided_game_share` have a median of 0 in the cohort. Expected from the profile; Phase D's redundancy and variance review will show whether they carry signal.
3. **Likely redundant pairs** for V6 in Phase D: `pregame_trade_share` / `pregame_notional_share`, `sell_trade_share` / `sell_notional_share`, `team_buy_hhi` / `team_buy_entropy_norm`.
4. **Drift features (D5)** are not in this file. They come from rerunning the extract with `--week-min 1 --week-max 5` and `--week-min 6 --week-max 9` in Phase D, so the halves use exactly the same definitions.
5. **Q4 folded into Q2** (team per token is already in Q2), and **`trade_size_cv` moved to Python** because SQL `STDDEV_POP` is not bit-reproducible on parallel engines.

## 6. Next, after your approval

Phase C (similarity workstream) and Phase D (validation report: stability and drift, redundancy, scale leakage, final input sets) can proceed independently. Clustering stays blocked until Phase D is approved.
