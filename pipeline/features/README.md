# Trader feature library (Phase B)

Builds one row per wallet of raw behavioural features for 2026 REG from gold. Definitions, units, and experiment sets: `docs/analytics/trader_features.md`. No clustering, no similarity features (separate workstream), no writes to MySQL or Neo4j.

## Run

From the repository root, with `.venv` active and `requirements-analysis.txt` installed:

```bash
python -m pipeline.features.extract --source gold          # authoritative: RDS gold, read-only snapshot
python -m pipeline.features.extract --source local         # local bronze rebuild (no database; dev and tests)
python -m pipeline.features.compare --latest               # newest local run vs newest gold run
python -m pipeline.features.extract --source gold --upload-s3   # publish a validated run (after the bucket check below)
```

Scope overrides for sensitivity work: `--week-min`, `--week-max`, `--week-step`, `--burst-seconds`. Every run records its parameters.

`--week-step N` keeps every Nth week from `--week-min` (D-030, Phase D odd/even split): `--week-min 1 --week-max 9 --week-step 2` gives weeks 1, 3, 5, 7, 9 and `--week-min 2 --week-max 8 --week-step 2` gives 2, 4, 6, 8. `--week-max` must lie on the grid. The filter is added to Q0 at query time only when the step is above 1 (the Q0 file and default runs are unchanged), and `week_step` appears in the manifest scope only then. Retention features count weeks on the stepped grid.

## Package 2 analysis (Phase D, notebooks)

```bash
python -m pipeline.features.phase_d          # V5, V6, V10, NULL rates -> data/local/analysis/phase_d/<run_id>/
```

| File | Role |
|---|---|
| `config/trader_analysis.yaml` | Run IDs (`auto` finds split runs by scope and source), thresholds, seed, proposed experiment inputs, preprocessing settings |
| `analysis_config.py` | Loads the config; resolves runs; rejects inputs outside sets `A` / `AB`; writes notebook output manifests |
| `phase_d.py` | Phase D checks and CLI. Report: `docs/analytics/feature_validation.md` |
| `preprocess.py` | Transform, robust scale (fitted on defined values), fill; deterministic |
| `pca.py` | PCA by SVD with a fixed sign convention; component matching for sensitivity checks |
| `clustering.py` | Package 3: matrices (scaled or PCA), k-means and HDBSCAN scans, resampling stability, pre-specified candidate rules, cluster status, label I/O, `resolve_interpretation` |
| `surrogate.py` | Package 3: random forest surrogate (out of fold), grouped permutation importance, TreeSHAP wrapper, shallow-tree rules in original units |

## Layout

| File | Role |
|---|---|
| `sql/analytics/features/q0_scope_trades.sql` | The only scope filter and join logic (CTE). Every other query is appended to it |
| `sql/analytics/features/q1..q9_*.sql` | Parameterized MySQL 8 queries (`%(name)s`): wallet activity, wallet x game x token, wallet x week, market context, trade rows, close drift, reference totals |
| `params.py` | Approved scope, cohorts, price cut-offs (exact `Decimal`), burst threshold, slots, library version |
| `queries.py` | Composes Q0 + query; renders the same text for DuckDB (local source and tests) |
| `sources.py` | Runs the queries on gold (one READ ONLY consistent snapshot) or on DuckDB; same outputs, deterministic row order |
| `local_source.py` | Rebuilds gold-shaped tables from local bronze and the validated graph extract; must reconcile exactly or it stops |
| `derive.py` | Pure functions from query outputs to features (ratios, medians, entropy, streaks, slopes) |
| `registry.py` | One entry per output column: id, pillar, role, set, unit, support, range, definition, interpretation |
| `validate.py` | Structure, V1 reconciliation, V2 ranges, V4 NULL-iff-support and indicators, cohort flags |
| `extract.py` | CLI: build, validate, write the run, optional S3 upload |
| `compare.py` | Wallet-by-wallet comparison of two runs (gold vs local, or V8 rerun) |
| `dataset.py` | Notebook loader: refuses unvalidated or modified runs; selects experiment inputs |
| `s3.py` | Publish and download runs with the access controls below |
| `deps.py` | Dependency preflight (reports, never installs); `require_ml()` for the Package 3 notebooks |
| `analysis_config.py`, `phase_d.py`, `preprocess.py`, `pca.py` | Package 2 analysis (section above) |
| `clustering.py`, `surrogate.py` | Package 3 persona discovery notebooks 02 to 07 (`docs/analytics/persona_discovery.md`) |

## Output

`data/local/features/<run_id>/` (gitignored):

| File | Content |
|---|---|
| `wallet_features.parquet` | 20,740 rows x 78 columns: key, features, indicators, supports, cohort flags. Raw values; NULL where a feature's support is below its minimum |
| `registry.json` | The registry used for the run |
| `manifest.json` | Written last. `status` (`validated` only if every check passes), source and database version, git commit, parameters, gold reference totals, counts, experiment input lists, all checks, NULL shares, file hashes, content hash |

## Using it in a notebook

```python
import sys; sys.path.insert(0, "../..")        # repository root from notebooks/trader_intelligence/
from pipeline.features.dataset import load_features

ds = load_features()                            # newest validated run, or load_features("<run_id>")
X_a = ds.inputs("A")                            # activity-inclusive inputs, cohort only, raw values
X_b = ds.inputs("B")                            # behaviour-focused inputs (no absolute scale)
ds.descriptive()                                # sets D and S: describe results, never form them
ds.describe("burst_share")                      # definition, unit, support, interpretation
```

`notebooks/trader_intelligence/00_feature_dataset_quickstart.ipynb` shows the full pattern. Transforms and NULL fill rules belong to each analysis notebook.

## Verification

| Check | How | Result (local run, 2026-11-18) |
|---|---|---|
| V1 reconciliation | Sums over wallets vs gold totals from the same snapshot | trades 306,068; pregame 98,663; SELL 39,193; wallet-games 100,442; notional exact to the cent |
| V2 ranges | Registry ranges, no infinities | pass |
| V4 supports | Every ratio NULL exactly when its support is below its minimum; indicators agree | pass (49 checks) |
| V3 hand trace | `tests/test_features_pipeline.py`: real SQL on 7 hand-computed trades | 7 tests pass |
| Independent reference | `tests/test_features_reference.py`: 22 features recomputed from trade rows with plain pandas, every wallet | 0 differences |
| V8 repeatability | Two runs, `compare.py` | identical content hash |
| Gold run | `extract --source gold` on RDS (MySQL 8.4.11, pandas 3) | 67 of 67 checks pass |
| Gold vs local | `compare.py --latest` | `RESULT: MATCH`: 76 of 77 columns identical; one known difference below |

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

## S3 controls

`s3.py` uploads only validated runs whose files still match the manifest, never overwrites an existing `Features/trader/<run_id>/` prefix, encrypts every object (SSE-S3), uploads the manifest last, and has no delete calls. Bucket-level settings must be confirmed once before the first upload, because code cannot see them:

```bash
aws s3api get-public-access-block --bucket nfl-polymarket-2026 --profile nfl-project
aws s3api get-bucket-versioning --bucket nfl-polymarket-2026 --profile nfl-project
aws s3api get-bucket-encryption --bucket nfl-polymarket-2026 --profile nfl-project
```

Expected: all four public-access blocks `true`, versioning `Enabled`, default encryption present.

## Tests

`python -m pytest tests/test_features_units.py tests/test_features_pipeline.py tests/test_features_reference.py tests/test_package2.py`. The reference test needs local bronze and takes about 45 seconds; it skips when the data is absent.
