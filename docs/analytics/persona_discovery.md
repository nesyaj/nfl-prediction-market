# Package 3: trader persona discovery (notebooks 02 to 07)

Status (2026-11-20): **closed.** Built, and independently validated on Python 3.13 in the project environment (226 of 226 tests; one non-blocking HDBSCAN `FutureWarning` from scikit-learn, section 8). No cluster solution is final, no persona is named, and no result is interpreted here. Deferred to the research review: final cluster selection (`clustering.interpretation`) and whether C2 needs a coverage floor (section 9). Decision: D-031.

Catalog references: `trader_features.md` 1.1 (wording), 7.2 (experiments), 7.3 (notebooks), 7.5 (clusters to personas). Inputs and preprocessing: `feature_validation.md` 8 and 9 (unchanged).

---

## 1. Scope and approved decisions (2026-11-20)

| # | Decision |
|---|---|
| Q1 | Proceed without waiting for the `00_eda` / `01_pca` research review. Both representations (scaled features and PCA components) are therefore run, so the review can choose |
| Q2 | All six notebooks, 02 to 07, in one package |
| Q3 | New dependencies `scikit-learn` and `shap`, checked for Python 3.13 (section 8) |
| Q4 | Tie-rounding fix deferred: not needed for correctness here (section 9) |
| Q5 | Experiments A and B in every notebook; the sensitivity cohort is used only for stability checks |
| Q6 | Stability criteria fixed before analysis (section 3) |
| Q7 | Feature registry unchanged; the A 43 / B 34 lists and preprocessing come from the config |

Out of scope: `08_graph_communities`, community comparison (7.4), Package 4, Streamlit, persona names.

## 2. Pipeline

```
cohort (6,041)  ->  preprocess (approved settings)  ->  representation  ->  clustering  ->  candidate labels
                                                        scaled | PCA 80%     k-means k = 2..10
                                                                             HDBSCAN grid
candidate labels + config `interpretation`  ->  04 random forest  ->  05 permutation  ->  06 SHAP  ->  07 tree
```

| Step | Choice | Why |
|---|---|---|
| Representation `scaled` | The approved preprocessed matrix (A 43 or B 34 columns) | Direct use of the features |
| Representation `pca` | First components reaching 80% cumulative variance (`fit_pca`) | Removes low-variance directions; catalog 7.3 asks for both |
| k-means | `k = 2..10`, `n_init = 10`, seeded | Partition; assumes compact, similar-size groups |
| HDBSCAN | `min_cluster_size` 60 / 100 / 150 (1% to 2.5% of the cohort), `min_samples` 10, `eom` | Density clusters with a noise label; noise share is a finding |
| Resampling | 30 subsamples of 80% **without replacement** per candidate; the whole chain (preprocess, PCA, cluster) is refitted inside each subsample | Bootstrap duplicates would create artificial density for HDBSCAN and extra weight for k-means. Refitting the chain includes preprocessing variability. HDBSCAN `min_cluster_size` is multiplied by 0.8 inside a subsample |
| Sensitivity cohort (3,586) | The full chain is refitted on the sensitivity cohort; clusters are compared on the shared wallets. HDBSCAN `min_cluster_size` is multiplied by the cohort size ratio (3,586 / 6,041) | Q5. Does the structure depend on the smallest wallets? |
| A vs B | ARI and contingency tables between the two experiments, same method and representation | Catalog 7.2: what appears in A but not B is a scale effect |

All randomness derives from the config seed (20261120) through `numpy.random.SeedSequence`.

## 3. Pre-specified stability criteria (fixed 2026-11-20, before any result was reviewed)

Values are in `config/trader_analysis.yaml` `clustering.stability`. They come from published conventions, not from this data. **They must not be changed to obtain a preferred result; any change needs a decision entry that records the reason and the original values.**

### 3.1 Measures

* **ARI (adjusted Rand index):** agreement of two labelings on the same wallets, corrected for chance. 1 = identical partitions, about 0 = chance. For HDBSCAN, noise counts as one label.
* **Cluster Jaccard (Hennig 2007):** for a cluster C in the full-cohort fit and a subsample S, the best Jaccard |C ∩ D| / |C ∪ D| over the subsample's clusters D, with C restricted to the wallets in S. Averaged over subsamples. HDBSCAN noise is not a cluster.

### 3.2 Solution level (one candidate, for example k-means k = 4 on scaled A)

| Criterion | Rule | Source |
|---|---|---|
| S1 stability | median ARI over the 30 subsamples >= **0.80** | Steinley (2004): 0.80 or more is good agreement |
| S2 size (k-means) | smallest cluster >= **1%** of the cohort | Same floor as the smallest HDBSCAN `min_cluster_size`; smaller groups cannot support per-cluster surrogate checks |
| S3 at least two clusters (HDBSCAN) | number of clusters >= 2 | A single cluster plus noise is not a partition |

### 3.3 Proposed candidate (rule, provisional)

* **k-means:** among admissible k (S1 and S2), the k with the best mean rank of silhouette (higher better) and Davies-Bouldin (lower better); ties go to the smaller k. If no k is admissible, the proposal is the k with the highest median ARI, **marked not admissible**.
* **HDBSCAN:** among admissible settings (S1 and S3), the setting with the highest size-weighted mean cluster Jaccard; ties go to the larger `min_cluster_size`. If none is admissible, the setting with the highest median ARI among those with two or more clusters, marked not admissible.

The proposal is written to `selection.json` and is only a starting point. The config `interpretation` block can name any saved candidate instead (section 5).

### 3.4 Cluster level (for the solution being interpreted)

| Check | Rule | Gates "stable"? |
|---|---|---|
| C1 resampling | mean cluster Jaccard >= **0.75** stable; 0.60 to 0.75 indicative; below 0.60 unstable (Hennig 2007) | yes |
| C2 cross-method | best Jaccard >= **0.50** with a cluster of the other method's proposed solution (same experiment and representation), computed on wallets that both methods assign to a cluster. Coverage (share of the cluster not labelled noise by HDBSCAN) is reported | yes |
| C3 sensitivity | best Jaccard >= 0.50 with a cluster of the sensitivity-cohort refit, on shared wallets | no, reported only |
| A vs B | best Jaccard of each A cluster with a B cluster | no, reported for the scale question |

Status: **stable** = C1 stable and C2 matched (catalog 7.5 step 1). **single-method** = C1 stable, C2 not matched. **indicative** = C1 between 0.60 and 0.75. **unstable** = C1 below 0.60. C3 does not gate because the sensitivity cohort removes 40% of wallets, all with low activity: a cluster made of those wallets cannot reappear there, which is informative rather than a failure. The catalog's "or clearly explained by the scale experiment" is a judgment for the review.

## 4. Explaining clusters (04 to 07)

These models **explain the labels of a chosen candidate**. They do not show that clusters exist: the labels were made from the same features, so high accuracy is expected.

| Notebook | Method | Key settings |
|---|---|---|
| 04 | Random forest surrogate, out-of-fold predictions (stratified 5-fold) | 300 trees, `min_samples_leaf` 5, `max_features` sqrt, balanced class weights |
| 05 | Permutation importance on held-out folds, single features and feature blocks | 10 repeats, balanced accuracy; blocks in config `permutation.groups` |
| 06 | TreeSHAP on a forest fitted to all explained wallets | 200 wallets per cluster (seeded) |
| 07 | Shallow decision trees, depth 3 and 4 | `min_samples_leaf` = 1% of explained wallets; fidelity in sample and out of fold; thresholds shown in original units |

Surrogates use the preprocessed scaled features of the experiment, also when the clusters were found on PCA components, so explanations are in feature terms. Tree splits are invariant to monotone transforms, so thresholds are converted back to original units exactly. Median-filled NULLs sit at the median: a rule such as `x <= t` may include wallets for which `x` is undefined, and 07 marks this.

## 5. Configurable interpretation

```yaml
clustering:
  interpretation:
    A: {method: kmeans, representation: scaled, setting: auto}   # or setting: k4, or method: hdbscan, setting: mcs100_ms10
    B: {method: kmeans, representation: scaled, setting: auto}
    include_noise: false
```

`auto` reads the rule-proposed candidate from `selection.json` of 02 (k-means) or 03 (HDBSCAN). An explicit setting must be one of the saved candidates. 04 to 07 print which candidate they explain and its status. Changing the interpretation is a config edit; rerun 04 to 07.

## 6. Outputs

`data/local/analysis/<notebook>/<feature_run_id>/`, manifest written last (inputs, full config, seed, library versions including scikit-learn and shap, file hashes).

| Notebook | Main files |
|---|---|
| 02_kmeans | `labels_{A,B}_{scaled,pca}.parquet` (one column per k), `scan.csv`, `cluster_jaccard.csv`, `sensitivity.csv`, `a_vs_b.csv`, `selection.json` |
| 03_hdbscan | `labels_*` (one column per setting), `scan.csv`, `cluster_jaccard.csv`, `sensitivity.csv`, `a_vs_b.csv`, `selection.json`, `cluster_status_{kmeans,hdbscan}_{A,B}_{rep}.csv` |
| 04_random_forest | `oof_predictions_{A,B}.parquet`, `per_cluster_{A,B}.csv`, `confusion_{A,B}.csv` |
| 05_permutation_importance | `importance_single_{A,B}.csv`, `importance_groups_{A,B}.csv` |
| 06_shap | `shap_cluster_mean_abs_{A,B}.csv`, `shap_values_{A,B}.parquet` |
| 07_decision_tree | `fidelity.csv`, `rules_{A,B}_depth{3,4}.csv` |

Labels and per-wallet values stay local (`data/` is gitignored).

## 7. Run

From the repository root, with the project `.venv`:

```bash
python -m pip install -r requirements-analysis.txt
```

Run in order: `02_kmeans`, `03_hdbscan` (needs 02 for the stability summary), then `04` to `07` (each needs 02 and 03). Detail: `notebooks/trader_intelligence/README.md`.

## 8. Dependencies and Python 3.13

| Package | Minimum | Python 3.13 evidence |
|---|---|---|
| scikit-learn | 1.5.2 | First release with cp313 wheels (macOS arm64 and x86_64 checked with `pip download --python-version 3.13`); `sklearn.cluster.HDBSCAN` exists since 1.3 |
| shap | 0.48 | First release with cp313 wheels (0.46 and 0.47 have none). Requires numba; numba 0.61+ has cp313 wheels, and the current numba (0.68) accepts numpy < 2.6 |

The build workspace runs Python 3.10 / pandas 2.3 (scikit-learn 1.7.2, shap 0.49.1). It cannot install Python 3.13 or pandas 3, so the notebooks are written to avoid pandas behaviour that changed in 3.0 (no chained assignment, no reliance on object string dtype), and the 3.13 run is the first step of the review.

**Validation (2026-11-20, Jaysen's environment, Python 3.13):** 226 of 226 tests passed. One `FutureWarning` from `sklearn.cluster.HDBSCAN` about a future default change; it does not affect results. Silencing it (by passing the parameter it names explicitly in `clustering.fit_hdbscan`) is a one-line change for a later package, not part of closure.

## 9. Limitations

* **Weak structure is possible.** Silhouette values for this kind of data are often low; the notebooks report them as they are.
* **Heavy tails and indicators** (`feature_validation.md` 9; `01_pca` section 2): distance methods weight a few extreme wallets and the binary indicators strongly. Clusters may align with indicator combinations; 02 and 03 show this directly.
* **Median fill** places undefined values at the centre, which can create artificial density for HDBSCAN. 03 reports the NULL count per cluster.
* **Resampling** measures stability to the sample, not to feature choice, time period, or method; the A vs B and k-means vs HDBSCAN comparisons cover part of that.
* **Tie sensitivity (Q4, deferred):** one-binary-digit differences between tied values can move a borderline assignment between machines; within one environment everything is deterministic. Cluster comparisons use labels, not ranks, so the Phase D tie issue does not bias any statistic here. Results across Python versions should be compared by ARI, not by exact label identity.
* **Surrogates explain the chosen labels.** Correlated features share or split importance and SHAP credit; group permutation and the feature blocks reduce, but do not remove, this.
* **C2 leniency (found while testing, criterion not changed):** C2 compares clusters only on wallets that HDBSCAN assigns to a cluster. When HDBSCAN labels most wallets noise, a large k-means cluster can pass C2 through a small dense core. `coverage` (share of the cluster that HDBSCAN assigns) is reported next to `cross_jaccard`; whether to add a coverage floor is a decision for the review and would need a decision entry.
* **Silhouette and Davies-Bouldin tend to favour small k**, and small k is usually the most stable, so the k-means rule leans toward few clusters. The proposal is a starting point; the config can name any saved candidate.
* Taker fills only; weeks 1 to 9; retention right-censored; wallets are not people (catalog 1.1).

## References

* Hennig, C. (2007). Cluster-wise assessment of cluster stability. *Computational Statistics and Data Analysis*, 52(1), 258 to 271.
* Steinley, D. (2004). Properties of the Hubert-Arabie adjusted Rand index. *Psychological Methods*, 9(3), 386 to 396.
* Campello, R., Moulavi, D., and Sander, J. (2013). Density-based clustering based on hierarchical density estimates. *PAKDD*.
* Lundberg, S. et al. (2020). From local explanations to global understanding with explainable AI for trees. *Nature Machine Intelligence*, 2, 56 to 67.
