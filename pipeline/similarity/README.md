# Participation similarity (Phase C)

Per-wallet participation similarity for 2026 REG, `pre` and `all` windows, from gold. Design, definitions, null models, and validation plan: `docs/analytics/similarity.md` (decision D-028). Participation similarity is not coordination, shared intent, or the same actor. No wallet pair is stored anywhere; nothing is written to MySQL, Neo4j, or `wallet_features.parquet`.

Status: **C1 built** (incidence extraction and mathematical foundation). Similarity outputs (C2), null models (C3), Cypher (C4), and the benchmark (C5) are not built.

## Run (C1)

From the repository root, with `.venv` active and `requirements-analysis.txt` installed:

```bash
python -m pipeline.similarity.reconcile --source gold     # authoritative; needs a committed tree
python -m pipeline.similarity.reconcile --source gold --allow-dirty   # recorded in the report
python -m pipeline.similarity.reconcile --source local    # development: local bronze + graph extract
```

Output: `data/local/similarity/incidence_check_<timestamp>_<id>.json` (gitignored), written last. `status` is `validated` only if every check passes and none is skipped; `incomplete` if a reference (graph extract, Phase B run, profile) is missing; otherwise `failed` (exit code 1).

## Layout

| File | Role |
|---|---|
| `sql/analytics/similarity/q10_wallet_market.sql` | Wallet x market incidence (`trades`, `pre_trades`), appended to the Phase B Q0 scope CTE |
| `params.py` | Approved parameters (D-028): `min_degree 3`, `min_shared 3`, `k 5`, `tau 0.5`, `R 200`, mixing 10, seed |
| `sources.py` | Q10 + Phase B Q9 reference totals on gold (READ ONLY snapshot) or local DuckDB |
| `incidence.py` | Incidence per window, cohort, sparse matrix, market sizes, content hash |
| `metrics.py` | Per-wallet Jaccard summaries in row blocks; pair counts; brute-force reference (exact fractions) |
| `empirical.py` | Mid-rank percentile, upper-tail p-value, Monte Carlo SE, multiple-testing resolution (used from C3) |
| `reconcile.py` | C1 CLI: VC3 checks and report |
| `provenance.py` | Commit, dirty-tree flag (read-only `git --no-optional-locks status`), peak memory |

## Tests

`python -m pytest tests/test_similarity_units.py tests/test_similarity_pipeline.py`. The full-data regression test needs local bronze, a validated graph extract, and a validated local Phase B run; it skips otherwise.
