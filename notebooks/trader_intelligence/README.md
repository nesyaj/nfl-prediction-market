# Trader intelligence

Analysis code for the research question: can we identify distinct types of prediction market traders from observed trading behavior alone? Design and feature catalog: `docs/analytics/trader_features.md`. Phase A results: `docs/analytics/profile_2026_reg.md`.

Status (2026-11-20): Phase A approved and confirmed against Gold. Phase B (feature library, `pipeline/features/`) approved. Package 2 (Phase D validation, `00_eda`, `01_pca`) approved and validated on Gold. Package 3 (persona discovery notebooks `02` to `07`) built 2026-11-20 (D-031). Package 4 (`08_graph_communities`, `09_community_comparison`) built and approved 2026-11-20 (D-032). All notebooks are executed and interpreted at the research review; no cluster solution is final and no persona is named.

## Environment

Python 3.13 (the project `.venv`); 3.10 or newer works. All commands run from the repository root.

```bash
source .venv/bin/activate
python -m pip install -r requirements-analysis.txt
python notebooks/trader_intelligence/preflight.py --source gold
```

`requirements-analysis.txt` installs the pipeline requirements plus:

| Package | Minimum | Used for |
|---|---|---|
| numpy | 2.1 | arrays |
| pandas | 2.2.3 | data frames (3.x is fine) |
| scipy | 1.14.1 | Spearman correlation inside pandas (not imported directly, but required) |
| matplotlib | 3.9.2 | figures |
| pyarrow | 18.0 | feature parquet files |
| duckdb, sqlglot | 1.1.1, 30.0 | `--source local` feature runs and tests |
| ipykernel | 6.29 | running the notebooks in VS Code or Jupyter |

The Gold source also needs SQLAlchemy, PyMySQL, and PyYAML (already in `requirements.txt`) and the `MYSQL_*` values in `.env`. Minimums are the first releases with Python 3.13 wheels.

The scripts never install packages. `preflight.py` (standard library only) runs first inside `phase_a_profile.py` and stops with a list of what is missing, the interpreter in use, and the install command. A common cause is forgetting to activate `.venv`; the preflight prints a note when no virtual environment is active.

## Feature dataset (Phase B)

Build it with `python -m pipeline.features.extract --source gold` (details: `pipeline/features/README.md`). Load it in any notebook:

```python
import sys; sys.path.insert(0, "../..")
from pipeline.features.dataset import load_features
ds = load_features()
X_a, X_b = ds.inputs("A"), ds.inputs("B")      # the two clustering experiments' inputs (cohort, raw values)
```

`00_feature_dataset_quickstart.ipynb` walks through the registry, experiment inputs, NULL shares, and descriptive columns. One notebook per research method follows the plan in `docs/analytics/trader_features.md` section 7.

## Package 2 notebooks: 00_eda and 01_pca

| Notebook | Purpose | Writes |
|---|---|---|
| `00_eda.ipynb` | NULL rates and patterns, distributions and transforms, Spearman structure, V6 redundancy, V10 scale leakage, V5 stability and drift, preprocessing check | `data/local/analysis/00_eda/<feature_run_id>/` |
| `01_pca.ipynb` | PCA for experiments A and B: scree, loadings, scale check on components, score plots, sensitivity-cohort comparison | `data/local/analysis/01_pca/<feature_run_id>/` |

Both read every setting from `config/trader_analysis.yaml` (feature run IDs, thresholds, seed, proposed input lists, preprocessing). The input lists are **approved and Gold-validated** (`docs/analytics/feature_validation.md` section 8); edit the config, not the notebooks, to change them. Inputs come only through the validated loader; no database access. Each notebook writes a manifest last (input run and hash, full config, seed, library versions, file hashes). The notebooks are committed without outputs.

**Run locally:**

1. Activate the environment and check dependencies (no new packages beyond `requirements-analysis.txt`):
   ```bash
   source .venv/bin/activate
   python -m pip install -r requirements-analysis.txt
   ```
2. Make sure the Gold run `trader_features_20261118T064513Z_7f2ab8` is in `data/local/features/` (it is, from Phase B).
3. The config pins the four validated Gold split runs used by V5 (they are in `data/local/features/`). If they are missing on another machine, `00_eda` stops with a loader error; rebuild them with the commands in `docs/analytics/feature_validation.md` section 10, or set the split entries to `auto`.
4. Open `00_eda.ipynb` in VS Code (kernel: the project `.venv`; `ipykernel` is in `requirements-analysis.txt`), then **Run All**. Then `01_pca.ipynb`. Each takes well under a minute.
5. To run on other feature runs (for example the sensitivity cohort or a rerun), copy the config, edit it, and start Jupyter with `TRADER_ANALYSIS_CONFIG=/path/to/copy.yaml`.

## Package 3 notebooks: 02 to 07 (persona discovery)

Design, pre-specified stability criteria, and limitations: `docs/analytics/persona_discovery.md`. Settings: `config/trader_analysis.yaml` section `clustering` (the experiment lists and preprocessing above are reused unchanged).

| Notebook | Purpose | Needs | Time (build workspace, 4 cores) |
|---|---|---|---|
| `02_kmeans.ipynb` | k-means, k = 2 to 10, on scaled features and PCA components; silhouette, Davies-Bouldin, resampling stability; rule-proposed k; sensitivity cohort; A vs B | feature run | about 2 min |
| `03_hdbscan.ipynb` | HDBSCAN grid; noise share; stability; median-fill check; k-means vs HDBSCAN; per-cluster status (stable / single-method / indicative / unstable) for every candidate | 02 | about 2.5 min |
| `04_random_forest.ipynb` | Out-of-fold surrogate forest for the chosen labels: accuracy vs baseline, per-cluster recall, confusion | 02, 03 | under 1 min |
| `05_permutation_importance.ipynb` | Held-out permutation importance, single features and feature blocks, per-cluster recall drop | 02, 03 | about 3.5 min |
| `06_shap.ipynb` | TreeSHAP per cluster and per wallet; additivity check; consistency with 05 | 02, 03 (05 optional) | under 1 min |
| `07_decision_tree.ipynb` | Depth 3 and 4 trees; fidelity; rules in original units with NULL notes | 02, 03 (04 optional) | under 1 min |

**Which labels 04 to 07 explain** is set in the config, not in the notebooks:

```yaml
clustering:
  interpretation:
    A: {method: kmeans, representation: scaled, setting: auto}    # auto = rule-proposed in 02 / 03 (provisional)
    B: {method: kmeans, representation: scaled, setting: auto}    # or setting: k4, or method: hdbscan, setting: mcs100_ms10
```

Change it after reviewing 02 and 03, then rerun 04 to 07 only. The surrogate models explain the chosen labels; they do not show that clusters exist (stability in 02 and 03 does).

**Run locally:**

1. Install the two new packages (scikit-learn and shap; Python 3.13 wheels exist from scikit-learn 1.5.2 and shap 0.48):
   ```bash
   source .venv/bin/activate
   python -m pip install -r requirements-analysis.txt
   python -c "import sklearn, shap; print(sklearn.__version__, shap.__version__)"
   ```
2. In VS Code, open and **Run All** in order: `02_kmeans`, `03_hdbscan`, `04_random_forest`, `05_permutation_importance`, `06_shap`, `07_decision_tree`. Each notebook's first code cell stops with a clear message if a package or an earlier notebook's output is missing.
3. Outputs go to `data/local/analysis/<notebook>/trader_features_20261118T064513Z_7f2ab8/`, manifest last.

Before committing, clear outputs (VS Code: "Clear All Outputs"; with Jupyter installed: `cd notebooks/trader_intelligence && jupyter nbconvert --clear-output --inplace 00_eda.ipynb 01_pca.ipynb 02_kmeans.ipynb 03_hdbscan.ipynb 04_random_forest.ipynb 05_permutation_importance.ipynb 06_shap.ipynb 07_decision_tree.ipynb 08_graph_communities.ipynb 09_community_comparison.ipynb`). `tests/test_package2.py`, `tests/test_package3.py`, and `tests/test_package4.py` fail on notebooks with outputs.

## Package 4 notebooks: 08 and 09 (trader communities)

Design, pre-specified criteria, benchmarks, and limitations: `docs/analytics/communities.md` (D-032). Settings: `config/trader_analysis.yaml` section `communities`. Communities use only the wallet x market participation graph; behavioural features and labels never enter 08.

| Notebook | Purpose | Needs | Time (build workspace, 4 cores) |
|---|---|---|---|
| `08_graph_communities.ipynb` | Threshold graph (3+ shared markets, Jaccard weights); Leiden communities (20 seeds) and Louvain cross-check; modularity vs N2 and N1 null graphs (R = 50); per-community seed stability; odd / even halves; community table and P1 / P2; pre vs all; activity and timing profiles (after detection); runtime and memory | incidence snapshot, feature run (for the output path and descriptors) | about 9 min (null cache makes reruns about 1 min) |
| `09_community_comparison.ipynb` | Population intersection; ARI, NMI, contingency tables, best matches, permutation baseline for experiments A and B; behaviour profiles per community; community mix per cluster; shared drivers | 02, 03, 08 | under 1 min |

**Run locally:**

1. Install the new package (`igraph`; abi3 wheels cover Python 3.13 on macOS arm64):
   ```bash
   python -m pip install -r requirements-analysis.txt
   python -c "import igraph; print(igraph.__version__)"
   ```
2. Write the incidence snapshot (notebooks have no database access). Gold is authoritative; local gives the same content hash:
   ```bash
   python -m pipeline.similarity.snapshot --source gold      # or --source local
   ```
   It stops unless the hash equals the pinned Phase C hash (`2cc7a647...`).
3. Optional timing record on this machine (does not change R): `python -m pipeline.similarity.community_pilot`.
4. In VS Code, **Run All** in order: `08_graph_communities`, then `09_community_comparison` (needs 02 and 03 outputs). 09 uses the labels named in `clustering.interpretation`; with `auto` its results are provisional.
5. Outputs go to `data/local/analysis/<notebook>/trader_features_20261118T064513Z_7f2ab8/`, manifest last. No wallet pair is written.

## Phase A scripts

| Script | What it does | Writes |
|---|---|---|
| `preflight.py --source {local,gold}` | Checks Python, packages and versions, and inputs (`.env` for gold; bronze and a graph extract for local) | nothing |
| `phase_a_profile.py --source local` | Rebuilds gold trade rows from local bronze, reconciles them to the validated graph extract, profiles them, draws figures | `docs/analytics/profile/summary_local.json`, `figures/*.png` |
| `phase_a_profile.py --source gold` | Same profile read directly from RDS gold (read-only, consistent snapshot) | `docs/analytics/profile/summary_gold.json` |
| `phase_a_confirm.py` | Compares the two summaries value by value (exact for counts, 1e-9 relative for floats) | `docs/analytics/profile/gold_confirmation.json`; exit 1 on any difference |
| `phase_a_data.py` | Shared loaders (`load_local`, `load_gold`); imported, not run | |

`summary_local_sandbox_py310.json` is the reference profile produced in the build workspace (Python 3.10, pandas 2.3). It is used to check that results do not change with the Python or pandas version.

## Gold confirmation (gate for Phase B)

```bash
source .venv/bin/activate
python -m pip install -r requirements-analysis.txt
python notebooks/trader_intelligence/preflight.py --source gold
python notebooks/trader_intelligence/phase_a_profile.py --source local
python notebooks/trader_intelligence/phase_a_profile.py --source gold
python notebooks/trader_intelligence/phase_a_confirm.py
```

The last line must print `RESULT: CONFIRMED`. Gold confirmation requires RDS network access, which the build workspace does not have.

## Outputs and privacy

Summaries and figures contain aggregates and shortened wallet addresses only (`0x1234...abcd`). No pseudonyms. Raw data stays in `data/` (gitignored).
