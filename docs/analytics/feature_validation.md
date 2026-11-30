# Phase D: feature validation report

Status (2026-11-20): **final. Approved and independently validated on Gold.** The experiment A (43) and B (34) input sets, the exclusion of `pre_sell_vwap`, fitting the scaler on defined values before imputation, and the 5 to 95 quantile range were approved on 2026-11-20 and are recorded in `config/trader_analysis.yaml` (`experiments.status: approved`). Phase D was rerun on Gold only (full run plus four Gold split runs, 67 of 67 checks each; section 7): NULL rates, V6, and V10 are identical, and V5 agrees to the displayed precision. The Phase B registry is not modified. Package 2, approved decisions Q1 to Q4: Phase D plus `00_eda` and `01_pca`; base run `7f2ab8`; minimal `--week-step` extension for odd/even weeks; V10 cut-offs 0.5 / 0.7 retained (D-030).

Gate (catalog section 8): your approval of the experiment A and B input sets (section 8 of this report). Nothing here clusters wallets or names types. Similarity features (set `G`) are not used anywhere in Phase D.

Detail and charts: `notebooks/trader_intelligence/00_eda.ipynb`. Code: `pipeline/features/phase_d.py`, settings: `config/trader_analysis.yaml`.

---

## 1. Inputs

| Role | Run | Source | Scope (weeks) | Wallets |
|---|---|---|---|---|
| full | `trader_features_20261118T064513Z_7f2ab8` | gold | 1 to 9 | 20,740 |
| early | `trader_features_20261119T232855Z_24de7a` | gold | 1 to 5 | 15,159 |
| late | `trader_features_20261119T232927Z_d16587` | gold | 6 to 9 | 9,528 |
| odd | `trader_features_20261119T233012Z_875a63` | gold | 1 to 9 step 2 | 15,057 |
| even | `trader_features_20261119T233038Z_c17074` | gold | 2 to 8 step 2 | 12,241 |

**Provenance of the numbers below.** All five runs are Gold and are pinned in the config. Each split run passed 67 of 67 extract checks, including V1 reconciliation to its own scope's reference totals (Jaysen's environment, 2026-11-19 23:28 to 23:30 UTC). The tables in this report were first produced from local split runs in the sandbox and then confirmed against the Gold split runs (section 7); where the two differ beyond the last displayed digit, the Gold value is shown. No displayed value differs.

Populations: the analysis cohort of the full run (6,041 wallets; sensitivity cohort 3,586). V5 uses cohort wallets active in both parts of a split.

## 2. Method

| Check | Rule (catalog 5.1, 5.2) | Implementation |
|---|---|---|
| NULL rates | Reported per candidate input in the cohort | `phase_d.null_rates` |
| V10 scale leakage | Spearman of each `AB` feature with log notional, log trades, `n_games`; above 0.5 reported, above 0.7 proposes a move to `A` | `phase_d.scale_leakage`; also run on the sensitivity cohort for context |
| V6 redundancy | Absolute Spearman above 0.9 between candidate inputs (`A` and `AB`) flagged; one feature per pair kept per experiment | `phase_d.spearman_matrix`, `redundancy_pairs` |
| V5 stability and drift | Spearman between weeks 1 to 5 and 6 to 9, and between odd and even weeks, per `AB` feature; per-wallet change (D5 deltas). A finding, never a filter | `phase_d.stability`, `drift_table` |

Spearman is computed on pairwise-complete rows with average ranks for ties. It is rank based, so "log notional" and "notional" give the same value. Candidate inputs are the Phase B registry lists: 49 for A, 41 for B.

**V5 design detail.** The early/late population (cohort wallets active in both halves) is 3,121 wallets, the same count as the Phase A profile. The odd/even population is 4,810. To compare the two splits on equal terms, the drift table uses the **2,942 wallets active in all four parts**. The per-split tables on their own populations are in the Phase D output folder.

**Odd/even extension (Q3).** `python -m pipeline.features.extract --week-step 2` adds one filter line, `MOD(g.week - week_min, week_step) = 0`, to the Q0 scope at query time. The Q0 file is unchanged; with the default step of 1 the SQL text, the manifest scope, and the content hash are byte-identical to before (verified: local default run hash unchanged, `tests/test_package2.py`). Retention features in stepped runs count weeks on the stepped grid ("consecutive" means the next odd week). Phase C reuses Q0 and is unaffected.

## 3. NULL rates (cohort)

Only candidates with at least one NULL are listed; the other 27 candidates are complete. Every NULL is structural (support below its minimum, validated by V4 in Phase B).

| feature | set | support | null_share |
|---|---|---|---|
| `pre_sell_vwap` | AB | `n_pre_sell` | 0.84 |
| `near_cert_sell_share` | AB | `n_post_sell` | 0.42 |
| `home_sell_share` | AB | `n_sell` | 0.38 |
| `team_sell_hhi` | AB | `n_sell` | 0.38 |
| `favourite_buy_share` | AB | `n_pre_buy` | 0.28 |
| `longshot_buy_share` | AB | `n_pre_buy` | 0.28 |
| `pre_buy_vwap` | AB | `n_pre_buy` | 0.28 |
| `early_share` | AB | `n_pre` | 0.27 |
| `final_hour_share` | AB | `n_pre` | 0.27 |
| `median_mins_before_kickoff` | AB | `n_pre` | 0.27 |
| `niche_selection_pre` | AB | `n_games_pre` | 0.27 |
| `near_cert_buy_share` | AB | `n_post_buy` | 0.17 |
| `mean_gap_weeks` | AB | `weeks_active` | 0.15 |
| `burst_share` | AB | `n_gaps` | 0.14 |
| `median_intertrade_secs` | AB | `n_gaps` | 0.14 |
| `activity_trend` | AB | `eligible_weeks` | 0.10 |
| `active_week_ratio` | AB | `eligible_weeks` | 0.02 |
| `return_rate` | AB | `eligible_weeks` | 0.02 |
| `home_buy_share` | AB | `n_buy` | 0.01 |
| `team_buy_entropy_norm` | AB | `n_buy` | 0.01 |
| `team_buy_hhi` | AB | `n_buy` | 0.01 |
| `top_buy_team_share` | AB | `n_buy` | 0.01 |

* SELL-side features share one NULL pattern (`n_sell = 0`, 38%), which `has_sell` records. Pregame features share another (`n_pre = 0`, 27%), recorded by `has_pre`.
* `pre_sell_vwap` is NULL for 84% of the cohort: a fill rule would decide five of every six values.
* Only 1,864 of 6,041 cohort wallets (31%) have no NULL in any approved input, so complete-case analysis is not an option for PCA or clustering; a fill rule is required (section 9).

## 4. V10 scale leakage

`AB` features above the 0.5 report cut-off. `max_sens` = largest absolute value in the sensitivity cohort.

| feature | rho_log_notional | rho_log_trades | rho_n_games | max_abs_rho | max_sens | flag |
|---|---|---|---|---|---|---|
| `team_buy_hhi` | -0.12 | -0.65 | -0.81 | 0.81 | 0.74 | propose move to A |
| `max_game_share` | -0.05 | -0.51 | -0.75 | 0.75 | 0.68 | propose move to A |
| `max_trade_share` | -0.10 | -0.72 | -0.69 | 0.72 | 0.59 | propose move to A |
| `top_buy_team_share` | -0.04 | -0.52 | -0.69 | 0.69 | 0.61 | report |
| `return_rate` | 0.28 | 0.53 | 0.64 | 0.64 | 0.61 | report |
| `team_buy_entropy_norm` | 0.03 | 0.53 | 0.64 | 0.64 | 0.58 | report |
| `active_week_ratio` | 0.28 | 0.47 | 0.58 | 0.58 | 0.55 | report |
| `game_coverage_rate` | 0.07 | 0.53 | 0.57 | 0.57 | 0.52 | report |
| `trade_size_cv` | 0.55 | 0.36 | 0.18 | 0.55 | 0.56 | report |
| `team_sell_hhi` | -0.17 | -0.52 | -0.40 | 0.52 | 0.44 | report |

* Three features exceed 0.7 and are proposed for a move to `A`: `team_buy_hhi`, `max_game_share`, `max_trade_share`. All three have a mechanical lower bound tied to scale (`1 / teams`, `1 / n_games`, `1 / n_trades`), which the catalog noted as a limitation.
* In the sensitivity cohort only `team_buy_hhi` stays above 0.7; `max_game_share` (0.68) and `max_trade_share` (0.59) fall below. The rule is defined on the main cohort, so the proposal stands, but this is relevant to the approval.
* The two features watched since the profile: `two_sided_game_share` is below 0.5 in the cohort, and `trades_per_game` is below 0.5 in the cohort (0.51 with log trades in the sensitivity cohort). Neither is flagged.

## 5. V6 redundancy

Pairs with absolute Spearman above 0.9 in the cohort:

| feature_1 | set_1 | feature_2 | set_2 | rho | n |
|---|---|---|---|---|---|
| `buy_notional_usd` | A | `total_notional_usd` | A | 0.98 | 6,041 |
| `pregame_trade_share` | AB | `pregame_notional_share` | AB | 0.97 | 6,041 |
| `team_buy_hhi` | AB | `top_buy_team_share` | AB | 0.96 | 5,997 |
| `team_buy_hhi` | AB | `team_buy_entropy_norm` | AB | -0.93 | 5,997 |
| `sell_trade_share` | AB | `sell_notional_share` | AB | 0.93 | 6,041 |
| `team_buy_entropy_norm` | AB | `top_buy_team_share` | AB | -0.92 | 5,997 |

Proposed choices (one per pair per experiment):

| Pair | Keep | Drop | Reason |
|---|---|---|---|
| `buy_notional_usd`, `total_notional_usd` | `buy_notional_usd` (with `sell_notional_usd`) | `total_notional_usd` | Total is BUY + SELL; keeping the two sides follows the BUY and SELL separation rule. Experiment A only |
| `pregame_trade_share`, `pregame_notional_share` | `pregame_trade_share` | `pregame_notional_share` | Count-based share is not weighted by ticket size, which A already carries; slightly higher V5 agreement |
| `sell_trade_share`, `sell_notional_share` | `sell_trade_share` | `sell_notional_share` | Same reasoning as the pregame pair, for consistency |
| `team_buy_hhi`, `top_buy_team_share`, `team_buy_entropy_norm` (all three pairs above 0.9) | `team_buy_entropy_norm` | `team_buy_hhi`, `top_buy_team_share` | Lowest V10 value of the three (0.64 vs 0.69 and 0.81); normalised by the teams available to the wallet by design (catalog S3). `team_buy_hhi` would also need a V10 move |

After these choices, no flagged pair remains inside either approved set (checked in `00_eda` section 4).

## 6. V5 temporal stability and drift (Gold)

Common population: 2,942 wallets. `n_*` = wallets with the feature defined in both parts. `gap` = odd/even rho minus early/late rho. `median delta` = median of (weeks 6 to 9 value minus weeks 1 to 5 value), in the feature's unit. Sorted by early/late rho. As a guide to noise, the standard error of a Spearman rho is roughly 1 / sqrt(n): about 0.02 at n = 2,900, 0.03 at n = 1,000, 0.09 at n = 140.

| feature | n early/late | rho early/late | n odd/even | rho odd/even | gap | median delta |
|---|---|---|---|---|---|---|
| `has_multi_week` | 2,942 | -0.007 | 2,942 | 0.133 | 0.140 | 0.000 |
| `home_sell_share` | 1,069 | 0.045 | 1,200 | 0.064 | 0.019 | 0.000 |
| `home_buy_share` | 2,880 | 0.102 | 2,902 | 0.089 | -0.013 | 0.000 |
| `mean_gap_weeks` | 1,676 | 0.118 | 2,032 | 0.204 | 0.086 | 0.000 |
| `activity_trend` | 1,375 | 0.119 | 1,390 | 0.428 | 0.310 | -0.442 |
| `slot_entropy_norm` | 2,199 | 0.155 | 2,481 | 0.229 | 0.074 | 0.000 |
| `pre_sell_vwap` | 138 | 0.166 | 167 | 0.236 | 0.070 | -0.009 |
| `active_week_ratio` | 2,546 | 0.199 | 2,791 | 0.461 | 0.262 | -0.100 |
| `return_rate` | 2,546 | 0.231 | 2,791 | 0.473 | 0.242 | 0.000 |
| `niche_selection_pre` | 1,756 | 0.238 | 1,886 | 0.327 | 0.089 | -0.020 |
| `has_gaps` | 2,942 | 0.250 | 2,942 | 0.346 | 0.096 | 0.000 |
| `primetime_share` | 2,942 | 0.308 | 2,942 | 0.343 | 0.035 | 0.000 |
| `niche_selection_all` | 2,942 | 0.316 | 2,942 | 0.378 | 0.062 | -0.004 |
| `longshot_buy_share` | 1,732 | 0.342 | 1,864 | 0.400 | 0.058 | 0.000 |
| `team_buy_entropy_norm` | 2,880 | 0.350 | 2,902 | 0.543 | 0.193 | -0.057 |
| `top_buy_team_share` | 2,880 | 0.364 | 2,902 | 0.569 | 0.205 | 0.067 |
| `team_sell_hhi` | 1,069 | 0.390 | 1,200 | 0.512 | 0.122 | 0.041 |
| `team_buy_hhi` | 2,880 | 0.399 | 2,902 | 0.639 | 0.241 | 0.056 |
| `has_sell` | 2,942 | 0.423 | 2,942 | 0.493 | 0.070 | 0.000 |
| `final_hour_share` | 1,756 | 0.426 | 1,886 | 0.455 | 0.028 | 0.000 |
| `favourite_buy_share` | 1,732 | 0.427 | 1,864 | 0.504 | 0.077 | 0.000 |
| `game_coverage_rate` | 2,942 | 0.440 | 2,942 | 0.584 | 0.144 | -0.009 |
| `max_trade_share` | 2,497 | 0.450 | 2,685 | 0.622 | 0.173 | 0.043 |
| `two_sided_game_share` | 2,942 | 0.450 | 2,942 | 0.542 | 0.091 | 0.000 |
| `near_cert_sell_share` | 953 | 0.454 | 1,088 | 0.453 | -0.001 | 0.000 |
| `max_game_share` | 2,199 | 0.455 | 2,481 | 0.606 | 0.151 | 0.043 |
| `has_post` | 2,942 | 0.495 | 2,942 | 0.565 | 0.070 | 0.000 |
| `sell_notional_share` | 2,942 | 0.496 | 2,942 | 0.556 | 0.060 | 0.000 |
| `round_trip_game_share` | 2,942 | 0.501 | 2,942 | 0.573 | 0.072 | 0.000 |
| `trade_size_cv` | 2,497 | 0.510 | 2,685 | 0.585 | 0.075 | -0.066 |
| `sell_trade_share` | 2,942 | 0.521 | 2,942 | 0.588 | 0.067 | 0.000 |
| `trades_per_game` | 2,942 | 0.525 | 2,942 | 0.609 | 0.084 | -0.050 |
| `has_pre` | 2,942 | 0.535 | 2,942 | 0.615 | 0.080 | 0.000 |
| `early_share` | 1,756 | 0.537 | 1,886 | 0.549 | 0.012 | 0.000 |
| `pre_buy_vwap` | 1,732 | 0.544 | 1,864 | 0.606 | 0.062 | 0.001 |
| `median_intertrade_secs` | 1,595 | 0.546 | 1,802 | 0.599 | 0.053 | 13.000 |
| `near_cert_buy_share` | 1,944 | 0.571 | 2,036 | 0.648 | 0.077 | 0.000 |
| `burst_share` | 1,595 | 0.592 | 1,802 | 0.645 | 0.053 | 0.000 |
| `median_mins_before_kickoff` | 1,756 | 0.596 | 1,886 | 0.605 | 0.009 | -4.000 |
| `pregame_notional_share` | 2,942 | 0.674 | 2,942 | 0.730 | 0.056 | 0.000 |
| `pregame_trade_share` | 2,942 | 0.696 | 2,942 | 0.757 | 0.061 | 0.000 |

Reading notes (methodological, not conclusions):

* Per the catalog, instability is a finding and no feature is dropped for it. No feature in the approved sets was removed on V5 evidence.
* The retention features (`activity_trend`, `active_week_ratio`, `return_rate`, `mean_gap_weeks`, `has_multi_week`) are defined by each part's calendar. Odd and even parts cover the same nine weeks while the halves do not, so part of their gap is definitional. Their V5 values should not be read the same way as the other features'.
* Each part has roughly half the trades of the full season, so every correlation here is lower than the reliability of the full-season feature.
* The interpretation of these numbers is for the review session.

## 7. Gold validation (2026-11-20)

Jaysen ran the four Gold split extracts and `phase_d` on Gold only, and the full test suite (194 of 194). The Gold results were then compared with the provisional local results, at two levels.

**Feature level (Gold split run vs local split run, wallet by wallet):**

| Split | Wallets | Extract checks (Gold) | Reference totals | Keys and columns | Differences |
|---|---|---|---|---|---|
| early | 15,159 | 67 / 67 | identical | identical | none above the 1e-9 relative tolerance |
| late | 9,528 | 67 / 67 | identical | identical | `close_drift_prob` only (787 wallets, at most 0.01) |
| odd | 15,057 | 67 / 67 | identical | identical | `close_drift_prob` only (440 wallets, at most 0.01) |
| even | 12,241 | 67 / 67 | identical | identical | `close_drift_prob` only (444 wallets, at most 0.01) |

`close_drift_prob` is the known, documented tie-break difference in 4 markets (Phase B; set `D`, never an input). Bitwise, 10 to 11 float features per split (other than `close_drift_prob`) differ in the last binary digit (at most 3.6e-15, typically 2e-16) for a few hundred to two thousand wallets; integers, flags, counts, and NULL patterns are identical.

**Phase D level (Gold outputs vs local outputs):**

| Output | Result |
|---|---|
| NULL rates, V10 (cohort and sensitivity), V6 pairs | **byte-identical files** |
| Spearman matrix (V6) | identical up to 4.4e-16 |
| V5 drift table, common population | same population (2,942); same `n`; one rho differs in the 4th decimal (`niche_selection_all` early/late, 0.0001); the 3-decimal table in section 6 is identical |
| V5 per-split tables | one rho differs by 0.0001 (`niche_selection_pre`, early/late); `share_increase` / `share_decrease` differ by 0.0002 for one feature (`niche_selection_all`, odd/even) |
| D5 deltas | identical up to 5.3e-15 |

**Cause of the remaining differences (verified).** Rank statistics are sensitive to exact ties. Two wallets whose true values are equal can differ by one binary digit depending on summation order (MySQL vs DuckDB), which changes how ties are ranked and whether a change counts as an increase. Rounding every feature to 12 decimals before ranking makes the Gold and local V5 tables identical. The same effect exists inside Gold alone: values that should tie do not always tie, which moves V5 rho by up to 0.0014 (`slot_entropy_norm`) and `share_increase` by up to 0.008, and moves V6 rho by up to 0.0005. **No flag, flagged pair, V10 decision, or approved input changes** under rounding. This is recorded as a limitation (section 11), not fixed in Package 2.

**Approval criteria.** The decisions rest on NULL rates, V6, and V10, which are identical. V5 is a finding, not a selection criterion, and agrees to the displayed precision. The configuration status was therefore changed to `approved`.

**Other checks:**

* **Gold run integrity:** `7f2ab8` loads through the validated loader (manifest `validated`, parquet hash matches).
* **Scope checks:** every split run is verified against its configured scope and must have the same thresholds, burst setting, and cohorts as the full run (`phase_d.check_runs`); the CLI stops otherwise.

## 8. Final inputs (approved and Gold-validated 2026-11-20)

Status in config: `experiments.status: approved`. The notebooks read these lists from `config/trader_analysis.yaml`; any later change is a config edit with a new decision entry, not a code change. The loader rejects any column outside sets `A` and `AB` (descriptive, stratifier, and similarity columns cannot enter).

| Change from the Phase B registry lists | Evidence | A | B |
|---|---|---|---|
| Drop `total_notional_usd` | V6 | removed | (not in B) |
| Drop `pregame_notional_share` | V6 | removed | removed |
| Drop `sell_notional_share` | V6 | removed | removed |
| Drop `team_buy_hhi`, `top_buy_team_share` | V6 (and V10 for `team_buy_hhi`) | removed | removed |
| Move `max_game_share` to `A` | V10 0.75 | kept | removed |
| Move `max_trade_share` to `A` | V10 0.72 | kept | removed |
| Exclude `pre_sell_vwap` | NULL 84% | removed | removed |

Resulting sets:

* **Experiment B (34, behaviour-focused):** `trades_per_game`, `game_coverage_rate`, `has_pre`, `has_post`, `has_sell`, `has_gaps`, `has_multi_week`, `team_sell_hhi`, `team_buy_entropy_norm`, `home_buy_share`, `home_sell_share`, `slot_entropy_norm`, `primetime_share`, `niche_selection_all`, `niche_selection_pre`, `active_week_ratio`, `return_rate`, `mean_gap_weeks`, `activity_trend`, `pregame_trade_share`, `median_mins_before_kickoff`, `final_hour_share`, `early_share`, `near_cert_buy_share`, `near_cert_sell_share`, `trade_size_cv`, `sell_trade_share`, `two_sided_game_share`, `round_trip_game_share`, `pre_buy_vwap`, `longshot_buy_share`, `favourite_buy_share`, `median_intertrade_secs`, `burst_share`.
* **Experiment A (43, activity-inclusive):** all of B plus `n_trades`, `n_games`, `buy_notional_usd`, `sell_notional_usd`, `median_trade_notional`, `weeks_active`, `longest_streak_weeks`, `max_game_share`, `max_trade_share`.

The registry `set` values are **not** changed (Phase B artifacts are preserved). If you approve the two V10 moves as permanent set changes, that is a registry edit plus a feature library version bump, done separately.

Alternatives worth considering at review:

| Decision | Proposed | Alternative |
|---|---|---|
| Notional in A | BUY and SELL notional | `total_notional_usd` only (simpler; loses the side split) |
| `max_game_share`, `max_trade_share` | Move to A | Keep in B, because they fall below 0.7 in the sensitivity cohort |
| `pre_sell_vwap` | Exclude | Keep with median fill; no single indicator marks its NULLs (it needs a pregame SELL) |
| SELL-side shares (38% NULL) | Keep, with median fill and `has_sell` | Exclude from B |

## 9. Preprocessing (reproducible; approved 2026-11-20)

`pipeline/features/preprocess.py`, settings in `config/trader_analysis.yaml` `preprocessing`. Order:

1. **Transform** by unit: `log1p` for counts, USD, seconds, minutes, days; none for shares, indices, prices, flags; override `trade_size_cv` to `log1p` (unbounded, right-skewed). `logit` is available per feature but not proposed: shares piled at exactly 0 or 1 would become a separate spike after clipping.
2. **Robust scale**: `(x - median) / (q95 - q5)`, fitted on the wallets where the feature is defined. Standard deviation only if the range is 0 (recorded).
3. **Fill** NULLs with the median, which is 0 after scaling. Indicators carry "never did this".

Two choices here differ from a textbook robust scaler. Both were found while testing the PCA notebook and are flagged for approval:

| Choice | Why | Evidence |
|---|---|---|
| Fit the scale on **defined** values, before filling | Filling first piles values at the median and shrinks the spread of features with many NULLs, inflating them | Experiment A matrix, fill then IQR: `longshot_buy_share` (27% NULL) alone held 31% of the total variance and was PC1 (loading 0.98) |
| Quantile range **5 to 95** instead of the IQR (25 to 75) | Many shares are zero-inflated (for example `burst_share`, `near_cert_buy_share`), so their IQR is tiny | Experiment B matrix, fitted on defined values: largest single-feature variance share with the IQR 0.96 (`burst_share`), with 10 to 90 0.30, with 5 to 95 0.06; ratio of largest to smallest feature variance 4,042, 28, and 3.5 |

Setting `quantile_range: [25, 75]` reproduces the IQR version. After the approved settings, binary indicators have the largest variance shares (about 0.05 to 0.06 each, against an equal share of 0.02 to 0.03); `00_eda` section 6 shows the full profile.

## 10. Reproduce

Gold split runs (Jaysen, RDS access; done 2026-11-19, run IDs in section 1), then Phase D:

```bash
python -m pipeline.features.extract --source gold --week-min 1 --week-max 5
python -m pipeline.features.extract --source gold --week-min 6 --week-max 9
python -m pipeline.features.extract --source gold --week-min 1 --week-max 9 --week-step 2
python -m pipeline.features.extract --source gold --week-min 2 --week-max 8 --week-step 2
python -m pipeline.features.phase_d
```

The config pins the four validated Gold split runs; `auto` remains available for new runs. Outputs: `data/local/analysis/phase_d/<full_run_id>/` (CSV tables, D5 delta parquet files, manifest written last). A rerun of `phase_d` on the pinned runs reproduces the files of section 7; across Python or pandas versions, Spearman values can move in the last digits for the tie reason in section 7.

## 11. Limitations and open decisions

* **Tie sensitivity of rank statistics:** values that should be equal can differ by one binary digit, which moves some Spearman values in the 3rd or 4th decimal and `share_increase` / `share_decrease` by up to 0.008 (section 7). No decision is affected. A fix (round features to a fixed precision before ranking and before sign tests, as Phase C does for its z values) is proposed for a later package, if authorized.
* No confidence intervals are computed for the Spearman values; the 1 / sqrt(n) guide above is approximate.
* V5 compares Spearman values from parts with fewer trades each; it measures agreement between parts, not test-retest reliability of the full-season feature.
* Retention features are partly calendar-defined in the splits (section 6).
* Taker fills only; weeks 1 to 9; wallets are not people (catalog 1.1).
* Decided 2026-11-20: input sets (section 8) and preprocessing (section 9) approved and Gold-validated; the V10 moves stay in the config only, and the Phase B registry is unchanged.
