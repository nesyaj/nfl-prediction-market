# Package 4: trader communities and comparative analysis (notebooks 08 and 09)

Status (2026-11-20): **approved and closed.** Independently validated on Python 3.13 (Jaysen's environment): 266 of 266 tests, Gold incidence snapshot 10 of 10 checks with an exact Phase C hash match, timing pilot confirmed R = 50 (section 11). All implementation choices in section 4 are approved. Full local execution of notebooks 08 and 09 and all interpretation are deferred to the research session. No community is named, no result is interpreted here, and no behavioural solution is final. Decision: D-032.

**Wording for significance.** P1 and every null comparison report **statistical significance under the specified null model** (N2 primary, N1 secondary) at the resolution R allows (p >= 1/(R+1) = 0.0196). Significance under a null is not certainty, does not rule out other nulls, and does not identify what produces the structure.

Catalog references: `trader_features.md` 1.1 (wording), 4.5 (communities), 7.3 row 08, 7.4 (comparison). Inputs: `similarity.md` 1 to 4 (incidence, definitions, nulls). Behavioural labels: `persona_discovery.md` 5.

**Wording.** A community is a set of wallets whose market sets overlap more with each other than with the rest of the cohort: **co-participation**. Wallets in a community have not traded with each other (taker fills only, D-020, D-027). Communities are not coordination, shared intent, common ownership, or a network of people. Wallets are not people.

---

## 1. Scope and approved decisions (2026-11-20)

| # | Decision |
|---|---|
| Q1 | Threshold graph: an edge when two cohort wallets share at least 3 markets (`s_ij >= 3`), weight = Jaccard |
| Q2 | Leiden (modularity) with a Louvain cross-check, both from `igraph`. No Neo4j Graph Data Science |
| Q3 | N2 null primary, N1 secondary. Target 50 draws per null and window, fixed by a timing pilot before any observed-vs-null comparison |
| Q4 | Odd / even week halves for temporal stability |
| Q5 | Pre-specified criteria (section 4), with the safeguards below |
| Q6 | Build both notebooks now; interpretation deferred |
| Q7 | Local per-wallet outputs only (no S3, no pairs) |
| Q8 | Gold is authoritative; the validated local equivalent (same content hash) is used for development |
| Q9 | Resolution 1 only |

**Safeguards adopted with the approval.** Reuse the Phase C incidence, nulls, and validated infrastructure; build projections in blocks; never hold two full projections at once; record run time and peak memory (target machine: MacBook Pro M4, 16 GB). Fix R after the pilot and before significance; finite-simulation p-values; identical graph construction and detection for observed and null graphs; report a failure against N2 as insufficient evidence, not as proof that timing explains everything; never adjust thresholds after seeing results. Report community sizes, isolated wallets, components, and coverage; keep small communities in the outputs; report seed and temporal stability separately; acknowledge the resolution limit. Never use behavioural features in detection; never select a behavioural solution by its agreement with communities; report the population intersection and the noise treatment; compare against both experiments; acknowledge shared drivers; agreement does not establish coordination, shared intent, or common ownership.

**Not included:** Neo4j GDS or Aura Graph Analytics, Node Similarity cross-checks, resolution sensitivity, S3 publication, dashboards, Streamlit, names for communities or personas, any change to Phase C outputs, the Phase B registry, or the approved feature sets.

## 2. Inputs (P4.0 snapshot)

Notebooks have no database access (catalog 7.1). `python -m pipeline.similarity.snapshot --source gold` (or `--source local`) reads the Phase C wallet x market frame (`sources.run_gold` / `run_local`, unchanged), runs the C1 structure and Gold-total checks, and writes `data/local/similarity/incidence_<hash12>_<source>/wallet_market.parquet` plus a manifest (written last). **It writes nothing unless the content hash equals `communities.pinned_incidence_sha256`** (`2cc7a647...`, the incidence of the validated Gold run `trader_similarity_20261119T223359Z_2fcbc3`). `load_snapshot` re-verifies the manifest status, the file hash, and the content hash on every load; with `snapshot_source: auto` it prefers a Gold snapshot and falls back to local. The frame contains no wallet pair.

| | `all` | `pre` |
|---|---|---|
| Cohort (3+ markets in the window) | 7,367 | 3,869 |
| Markets | 136 | 136 |
| Edges (`s_ij >= 3`) | 3,292,633 | 580,694 |
| Isolated wallets (no edge) | 0 | 0 |
| Connected components (excluding isolated) | 1 | 1 |

The edge counts match the handoff estimates (about 3.3M and 0.58M) and are a regression test. These are properties of the graph, not results.

## 3. Method

### 3.1 Graph (Q1)

For window `w`, cohort wallets are nodes. `s_ij` = shared markets; `J_ij = s_ij / (d_i + d_j - s_ij)` in float64 from integers (the same double as Phase C and Cypher). Edge when `s_ij >= min_shared` (3, D-028), weight `J_ij`. Built from `X @ X.T` in row blocks of 1,024 (`communities.project`): each block keeps only qualifying upper-triangle entries, so memory per block is about 30 MB and the edge arrays are 56.5 MB (`all`) and 10 MB (`pre`). Edges exist in memory only.

### 3.2 Detection (Q2, Q9)

| Step | Choice | Why |
|---|---|---|
| Algorithm | `igraph` `community_leiden`, objective modularity, resolution 1, `n_iterations = -1` (until no improvement), `beta = 0.01` | Leiden guarantees internally connected communities (Traag et al. 2019); igraph's default objective is CPM, so modularity is set explicitly |
| Cross-check | `community_multilevel` (Louvain), same graph and resolution, one seed | Reported only: modularity, ARI and NMI vs Leiden, number of internally disconnected communities |
| Seeds | igraph draws from Python's `random`; each run sets `random.seed(seed)` and restores the previous state. Seeds from `seed_for(config seed, "leiden", window, i)` (same formula as `clustering.seed_for`, checked by test) | Reproducible on every platform |
| Labels | Isolated wallets -1; communities numbered by size (0 largest), ties by earliest wallet | Readable and deterministic |
| Modularity | `Graph.modularity(membership, weights, resolution)` for observed, seed, Louvain, and null partitions | One function everywhere |

### 3.3 Independence (catalog 4.5)

`communities.py`, `community_compare.py`, `community_pilot.py`, and `snapshot.py` import no behavioural code (`dataset`, `clustering`, `preprocess`, `registry`, `surrogate`); the two CLIs read only the config file. Notebook 08 never mentions clustering, labels, or experiment inputs, and loads the feature run only after detection, nulls, and halves are complete (all checked by tests). The feature run is used in 08 for the output path and for activity and timing descriptors (`profile_columns`: `n_games`, `n_games_pre`, `n_trades`, `weeks_active`, `first_week`, `last_week`), none of which is an experiment B input.

## 4. Pre-specified criteria (fixed 2026-11-20, before any observed-vs-null comparison)

Values in `config/trader_analysis.yaml` `communities.criteria`. Same conventions as Package 3 (`persona_discovery.md` 3). **They must not be changed to obtain a preferred result; any change needs a decision entry with the reason and the original values.**

| Level | Code | Rule | Gates? |
|---|---|---|---|
| Partition | P1 | Observed modularity above **every** N2 draw; reported with p and the standardized difference. N1 reported alongside | yes (partition) |
| Partition | P2 | Median pairwise ARI across the 20 Leiden seeds >= 0.80 (Steinley 2004) | yes (partition) |
| Community | size | >= 1% of the window cohort, otherwise `small` (kept in all outputs, grouped only in presentation tables) | sets `small` |
| Community | seed | Mean best-match Jaccard against the reference seed over the other 19 seeds: >= 0.75 stable, 0.60 to 0.75 indicative, below 0.60 unstable (Hennig 2007) | sets status |
| Community | half | Best-match Jaccard >= 0.50 in both the odd-week and the even-week partition (full-season communities); odd-half communities matched in the even half at 0.50 (independent) | no (reported) |
| Comparison | | ARI, NMI, contingency tables, permutation baseline | no threshold accepts agreement |

`status` per community = `small`, else the seed class. P1 and P2 are partition-level and are reported next to the community table; the two must be read together.

**Implementation choices made within the approved design (approved 2026-11-20):**

1. P2 ARI is computed on wallets with at least one edge, because isolated wallets are -1 in every run and would inflate agreement. On current data no wallet is isolated in either window, so this equals the all-wallet ARI.
2. P1 compares the observed **reference-seed** modularity (one Leiden run) with one Leiden run per null graph, so both sides use exactly the same procedure. The spread of observed modularity across the 20 seeds is shown next to it.
3. Null draw `r` uses the Phase C base seed (20261118) and multipliers (N1 20, N2 10), so its matrix is exactly Phase C null draw `r`, margins checked (VC6). Leiden on null graphs uses `seed_for(config seed, "leiden-null", window, null, r)`.
4. Half cohorts are wallets with 3+ markets **within the half** (odd weeks 1, 3, 5, 7, 9; even weeks 2, 4, 6, 8). Odd vs even ARI is computed on wallets in both half cohorts with edges in both; full-vs-half matches use shared wallets.
5. The pilot rule (section 5.1): `target_draws` 50, `min_draws` 20, `budget_minutes` 60.
6. The 09 permutation baseline reports a finite-simulation p labelled descriptive.
7. The per-community half flag (`half_matched`) compares each full-season community with each half. Because the full graph contains both halves, the independent odd vs even comparison is reported as partition ARI and as odd-to-even best matches. Approved as the reading of Q4.
8. Small communities in 09 displays are the ones 08 classed as small (relative to the full window cohort), so both notebooks group the same communities.

## 5. Null draws, timing pilot, and benchmarks

### 5.1 Timing pilot (Q3) and the fixed draw count

`python -m pipeline.similarity.community_pilot` times, per window, the projection, graph build, one Leiden run, one Louvain run, and `pilot_draws` (3) complete N2 and N1 draws using separate draw indices (100000 and up) that are discarded. **No observed or null modularity is recorded**, so R is chosen blind. Rule (fixed in the config before the pilot): use `target_draws` if the projected wall time of all null draws (2 nulls x 2 windows) is within `budget_minutes`; otherwise the largest multiple of 10 that fits, never below `min_draws` (stop and report if even that does not fit).

| Pilot (build workspace) | Value |
|---|---|
| Record | `community_pilot_20261120T010345Z_5fa532` (Linux aarch64, 4 cores, Python 3.10.12, igraph 1.0.0) |
| Seconds per draw, mean (N2 / N1) | `pre` 0.69 / 0.98; `all` 3.56 / 4.43 |
| One draw of every null and window | 9.65 s |
| Projected null time at R = 50 | 8.0 min (budget 60) |
| Recommended R | **50** (target fits) |
| Peak memory | 995 MB |

**R = 50 was written to the config (`communities.nulls.draws`) from this pilot before notebook 08 compared any observed value with a null.** With R = 50, the smallest attainable p is 1/51 = 0.0196. Notebook 08 prints the newest pilot record found on the machine; on another machine the pilot is a timing record only and does not change R (a change would need a decision entry before 08 is run).

### 5.2 Runtime and memory (build workspace; M4 pilot in section 11)

| Step | Seconds | Note |
|---|---|---|
| Snapshot `--source local` | about 5 | includes the DuckDB rebuild |
| 08: load and graph summary | 1.0 | |
| 08: 20 Leiden seeds + Louvain, both windows | 46.1 | `all` about 41 |
| 08: null draws, 2 nulls x 2 windows x 50 | 464.4 | mean per draw: `pre` N2 0.71, N1 0.90; `all` N2 3.68, N1 3.98 |
| 08: halves | 3.2 | |
| 08: whole notebook | 518 to 522 | peak resident memory 1,124 MB (two clean runs) |
| 09: whole notebook | 4.1 | 200 permutations x 8 comparisons |
| Rerun of 08 with the null cache | 55 | per-draw JSON cache, safe to delete; `communities.parquet`, tables, and null results byte-identical to the first run |

Memory pattern: one window's graph at a time (edge arrays plus the igraph object, about 1 GB for `all`), released with `del` and `gc.collect()` before the next stage; null graphs are built and released one at a time. Peak memory is about 7% of 16 GB, so the M4 has ample headroom.

## 6. Stability

* **Seed stability (algorithm reproducibility):** 20 Leiden seeds per window; pairwise ARI distribution (P2) and per-community mean and minimum best-match Jaccard against the reference seed. `best_match_fast` gives the same result as `clustering.best_match` (checked by test) from contingency counts, so it scales to many small communities.
* **Temporal stability (odd / even weeks, Q4):** the full procedure on odd-week and even-week incidences. Odd vs even is the independent comparison (no shared market): partition ARI plus, per odd-half community, its best match among even-half communities (`half_odd_vs_even.csv`, matched at 0.50). Full-vs-half matches are not independent (the full graph contains both halves) and show which communities survive when half the markets are removed. Reported, not gating.
* The two are reported in separate sections and columns (`mean_seed_jaccard` vs `odd_jaccard`, `even_jaccard`, `half_matched`).

## 7. Comparison design (notebook 09, catalog 7.4)

| Item | Choice |
|---|---|
| Communities | 08 outputs via `load_communities` (refuses a missing manifest, a changed file, or a different incidence) |
| Behavioural labels | `clustering.resolve_interpretation` for A and B, exactly as configured; never chosen in 09. With `setting: auto` results are marked provisional |
| Population | Intersection per window (behavioural cohort 6,041; community cohorts 7,367 and 3,869); sizes and losses reported |
| Unassigned | Graph-isolated (-1) and HDBSCAN noise (-1): `exclude` and `as_label` reported side by side |
| Measures | ARI, NMI (arithmetic), contingency counts and row / column shares, best matches both ways |
| Baseline | 200 label permutations: mean, 95th percentile, max, finite-simulation p. It breaks all dependence including shared drivers, so it is a scale reference, not a test of shared style |
| Shared drivers | Results for A and B side by side; median activity and timing descriptors per community and per cluster |
| Profiles | Mean preprocessed experiment B inputs per community (Package 3 preprocessing, unchanged) |
| Small communities | Kept in every saved table; grouped as `small` only in heatmaps |

## 8. Outputs

`data/local/analysis/<notebook>/<feature_run_id>/`, manifest last (`write_manifest`: config, seed, versions, file hashes, snapshot hash, pilot record name).

| Notebook | Files |
|---|---|
| 08 | `communities.parquet` (one row per `all`-cohort wallet: `in_sim_cohort_{pre,all}`, `community_id_*` (-1 isolated, NULL outside the cohort), `community_size_*`, `within_community_share_*`, `community_status_*`), `community_table_{pre,all}.csv`, `partition_criteria.json`, `graph_summary.json`, `null_modularity_{pre,all}.csv`, `seed_modularity_*.csv`, `seed_ari_*.csv`, `half_stability.csv`, `half_odd_vs_even.csv`, `louvain_check.csv`, `profiles_*.csv`, `week_mix_*.csv`, `benchmark.json` |
| 09 | `population.csv`, `agreement.csv`, `contingency_{w}_{e}.csv`, `best_matches.csv`, `behaviour_profile_{w}.csv`, `cluster_community_mix_{w}_{e}.csv`, `shared_drivers.csv` |
| Snapshot, pilot, cache | `data/local/similarity/incidence_<hash12>_<source>/`, `community_pilot_*.json`, `community_cache/` (per-draw JSON: modularity, edges, counts) |

**No pair, edge list, or neighbour list is written anywhere** (D-027, D-028; tests check the per-wallet frame and the cache files). Nothing goes to S3, MySQL, Neo4j, or `wallet_features.parquet` (Q7).

## 9. Run and validation commands

From the repository root, `.venv` active:

```bash
python -m pip install -r requirements-analysis.txt              # adds igraph>=0.11.8,<2
python -m pytest tests/test_package4.py -q                      # 40 tests (one needs local bronze; skips otherwise)
python -m pytest -q                                             # full suite: 266 in the build workspace
python -m pipeline.similarity.snapshot --source gold            # P4.0 (Gold, authoritative); --source local for development
python -m pipeline.similarity.community_pilot                   # timing record on the M4 (does not change R)
# then run notebooks 02, 03 (behavioural labels), 08, 09 in order
```

Independent validation checklist (Python 3.13; items 1 to 3 passed 2026-11-20, items 4 to 6 run at the research session):

1. `pytest -q`: all pass (266 expected).
2. Snapshot from Gold: all checks PASS, including "P4.0 incidence content hash = pinned Phase C hash".
3. Pilot: recommended R = 50 on the M4 (expected; the M4 is faster than the build workspace).
4. 08 runs top to bottom; `graph_summary.json` edges `all` 3,292,633 and `pre` 580,694; `louvain_check.csv` `leiden_split_communities` 0; `communities.parquet` has 7,367 rows and one `proxy_wallet` column.
5. 09 runs top to bottom; `population.csv` intersections reported; manifest lists the behavioural solutions used.
6. Cross-platform: because igraph's random numbers come from Python's `random`, labels should be identical to the build workspace for the same igraph version; across igraph versions compare by ARI, not label identity (the build workspace used igraph 1.0.0).

## 10. Limitations

* **Taker fills only**; weeks 1 to 9; one moneyline market per game; cohorts condition on activity (3+ markets). Communities describe active wallets only.
* **Co-participation is not coordination.** Wallets in a community share markets; they did not trade with each other, and the data cannot separate coincidence, shared attention, automation, or one actor with several wallets.
* **Timing.** N2 preserves each wallet's markets per week, so it tests structure beyond week timing. It does not model team affinity, kickoff slot, or game-day attention; structure beyond N2 may reflect those. A failure of P1 is **insufficient evidence against N2**, not proof that timing explains all structure.
* **Resolution limit.** Modularity cannot resolve communities below a scale set by total graph weight (Fortunato and Barthelemy 2007) and tends to merge small groups in dense graphs. Only resolution 1 is run (Q9), so "few large communities" partly reflects the method.
* **Dense graph.** With many high-degree wallets connected to most of the cohort, modularity values are moderate and partitions can be sensitive to seeds; P2 and per-community seed Jaccard measure this.
* **R = 50.** The smallest attainable p is 0.0196; partition-level only. No per-community null test is defined (not in the approved scope).
* **Halves** have smaller cohorts and sparser graphs, so lower agreement is expected even when the full-season partition is reproducible.
* **Comparison.** Different populations (intersection only); activity and timing can drive both partitions; behavioural labels are provisional until the research review; ARI favours balanced partitions and NMI rises with the number of labels.
* **Platform.** Built on Python 3.10 / igraph 1.0.0 and validated on Python 3.13 (tests, snapshot, pilot). The full notebooks have run end to end only in the build workspace so far; Leiden labels can differ across igraph versions, so compare runs by ARI.
* **Significance is model-relative.** "Above every N2 draw" means statistically significant under N2 at p = 1/(R+1); it is not certainty and says nothing about structure that N2 does not model.

## 11. Independent validation record and deferred items

### 11.1 Validated (Jaysen's environment: MacBook Pro M4, 16 GB, Python 3.13), 2026-11-20

| Check | Result |
|---|---|
| Automated tests | **266 of 266** |
| Gold incidence snapshot (`--source gold`) | **10 of 10 checks passed**; content hash equals the pinned Phase C hash `2cc7a647...` exactly |
| Timing pilot | `community_pilot_20261120T033153Z_43b9a8.json`: recommended **R = 50** (confirms the config value); projected notebook run time **7.1 min**; peak memory **1,369.8 MB** (about 8.4% of 16 GB) |
| Implementation choices (section 4) | All approved |

The build-workspace pilot (`..._5fa532`, 8.8 min projected, 995 MB) and the M4 pilot agree on R. Peak memory is higher on macOS than in the Linux workspace (allocator and `ru_maxrss` accounting differ) and remains well within budget.

### 11.2 Deferred

| Item | Status | Who |
|---|---|---|
| Full local execution of 02, 03, 08, 09 (section 9 items 4 to 6) | Deferred | Research session |
| Choice of behavioural labels (`clustering.interpretation`) and C2 coverage question | Deferred to research session (Package 3) | Research session |
| Interpretation of P1, P2, statuses, comparison | Deferred | Research session |
| Community and persona names | Deferred | Research session |
| HDBSCAN `FutureWarning`, tie-rounding fix | Deferred (Package 3 items, not in scope) | Later |

## References

* Traag, V. A., Waltman, L., and van Eck, N. J. (2019). From Louvain to Leiden: guaranteeing well-connected communities. *Scientific Reports*, 9, 5233.
* Blondel, V. D., Guillaume, J.-L., Lambiotte, R., and Lefebvre, E. (2008). Fast unfolding of communities in large networks. *Journal of Statistical Mechanics*, P10008.
* Newman, M. E. J. (2006). Modularity and community structure in networks. *PNAS*, 103(23), 8577 to 8582.
* Fortunato, S., and Barthelemy, M. (2007). Resolution limit in community detection. *PNAS*, 104(1), 36 to 41.
* Strona, G., Nappo, D., Boccacci, F., Fattorini, S., and San-Miguel-Ayanz, J. (2014). A fast and unbiased procedure to randomize ecological binary matrices with fixed row and column totals. *Nature Communications*, 5, 4114.
* Hennig, C. (2007). Cluster-wise assessment of cluster stability. *Computational Statistics and Data Analysis*, 52(1), 258 to 271.
* Steinley, D. (2004). Properties of the Hubert-Arabie adjusted Rand index. *Psychological Methods*, 9(3), 386 to 396.
* North, B. V., Curtis, D., and Sham, P. C. (2002). A note on the calculation of empirical P values from Monte Carlo procedures. *American Journal of Human Genetics*, 71(2), 439 to 440.
