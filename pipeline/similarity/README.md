# Participation similarity (Phase C)

Per-wallet participation similarity for 2026 REG, `pre` and `all` windows, from gold, with randomized null models, Cypher queries, and a SQL vs Cypher benchmark. Design, results, and limitations: `docs/analytics/similarity.md` (decisions D-028 and D-029). Participation similarity is not coordination, shared intent, or the same actor. No wallet pair is stored; nothing is written to MySQL, Neo4j, or `wallet_features.parquet`. Similarity columns are set `G`: never behavioural clustering inputs.

Status: C0 to C6 implemented and independently validated on Gold (dataset 123 of 123, Gold vs local identity 3 of 3, Neo4j cross-check 302 of 302, SQL vs Cypher equivalence 32 of 32). Full SQL vs Cypher benchmark validated (0 mismatches; results in `similarity.md` 16.3). D-029 (R = 400, Bonferroni mixing rule) is the default.

## Run

From the repository root, with `.venv` active and `requirements-analysis.txt` installed:

```bash
python -m pipeline.similarity.reconcile --source gold                                   # C1: incidence vs gold (VC3)
python -m pipeline.similarity.extract --source gold --no-cache                          # C2 + C3 dataset
python -m pipeline.similarity.compare <run_a> <run_b>                                   # identity or seed robustness
python -m pipeline.similarity.crosscheck                                                # C4: Neo4j vs Python (VC4)
python -m pipeline.similarity.benchmark                                                 # C5: SQL vs Cypher (VC5)
```

Use `--source local` for development without RDS. `extract` options: `--workers` (default 4), `--no-cache`, `--seed` and `--pilot-only` (robustness runs), `--skip-pilot` (development only; the run cannot validate), `--upload-s3` (validated runs only). Gold runs need a committed tree or `--allow-dirty` (recorded).

Outputs (gitignored, `data/local/similarity/`): `incidence_check_*.json`; `trader_similarity_<run_id>/` with `wallet_similarity.parquet` (20,740 x 37), `similarity_summary.json`, `registry.json`, `manifest.json`; `crosscheck_*.json`; `benchmark_*.json` and `.md`; `pilot_*.json`; `compare_*.json`; `cache/` (per-draw null results, safe to delete).

Load in a notebook (validated runs only):

```python
from pipeline.similarity.dataset import load_similarity
ds = load_similarity()          # ds.df, ds.summary, ds.manifest, ds.registry
```

## Layout

| File | Role |
|---|---|
| `params.py` | Approved parameters (D-028, D-029), null settings, robustness seeds |
| `sources.py`, `incidence.py`, `reconcile.py`, `provenance.py` | C1: incidence from gold or local, VC3 report, commit and dirty-tree flag, peak memory |
| `metrics.py`, `empirical.py` | Jaccard summaries in row blocks, brute-force reference; percentile, p-value, MC SE, population tests |
| `nulls.py`, `simulate.py`, `convergence.py` | N0, N1, N2 curveball nulls; draw runner with cache and workers; mixing and MC tolerance checks |
| `extract.py`, `registry.py`, `validate.py`, `dataset.py`, `s3.py` | C2 + C3 dataset build, registry, VC10, loader, S3 publish |
| `compare.py` | Run comparison: identity, seed robustness (R1 to R8), pilot multipliers |
| `queries.py`, `crosscheck.py`, `benchmark.py` | C4 and C5: query loading and comparison, Neo4j cross-check, SQL vs Cypher benchmark |
| `graph/cypher/` | C1, C1v, C2, C2s, C3 |
| `sql/analytics/similarity/` | Q10 incidence; S0 to S4 SQL equivalents |

## Tests

`python -m pytest tests/test_similarity_units.py tests/test_similarity_pipeline.py tests/test_similarity_nulls.py tests/test_similarity_queries.py` (77 tests). The full-data regression test needs local bronze, a validated graph extract, and a validated local Phase B run; it skips otherwise. Cypher cannot run in tests (no Neo4j); query files are checked statically and validated live by `crosscheck`.
