# Pipeline

Run all commands from the repository root. Complete the setup in the main
`README.md` before running the pipeline.

```text
Ingest -> Bronze -> Silver -> Gold -> Graph
```

## 1. Ingest

Ingest pulls raw data from NFLverse and the Polymarket APIs. The responses are
saved locally under `data/bronze/Bronze/`. Run the complete Ingest process with:

```bash
python -m pipeline.ingest.run_all
```

By default, this reads the season list from `config/settings.yaml`, which is
currently 2024, 2025, and 2026.

To pull only selected seasons:

```bash
python -m pipeline.ingest.run_all --season 2025 2026
```

The `--season` option overrides the default season list. NFLverse still
downloads its single all-seasons schedule file because that source is not
separated by season.

The coordinator runs NFLverse, Gamma events, trades, long-range prices, and the
detailed 2026 prices in the required order. It stops if any step fails. The
scripts can be rerun, and completed markets are skipped where supported.

## 2. Bronze

Bronze uploads the raw local files to the project S3 bucket. Preview the upload
first:

```bash
bash pipeline/bronze/sync_bronze.sh --dryrun
```

Then upload new files:

```bash
bash pipeline/bronze/sync_bronze.sh
```

The sync does not delete existing S3 files. It uses the `nfl-project` AWS
profile and uploads to `s3://nfl-polymarket-2026/Bronze/`.

## 3. Silver

Silver reads Bronze directly from S3, transforms the data with pandas, creates
the seven MySQL table structures, and upserts the rows into RDS.

Test a small sample without changing RDS:

```bash
python -m pipeline.silver.pipeline --season 2025 --dry-run --limit-files 1
```

Run the complete Silver load:

```bash
python -m pipeline.silver.pipeline
```

Resume only the trade phase without reprocessing prices:

```bash
python -m pipeline.silver.pipeline --only trades
```

The first complete load processes the full historical dataset and can take a
long time. Unique keys and upserts prevent duplicate Silver rows.

Silver keeps its text log and rejection records together in `data/local/logs/`,
using `<run_id>.log` and `<run_id>_rejections.jsonl`. Rejection counts appear in
the text log. See [Silver logging](silver/README.md#rejection-logging) for rules
and the distinction between rejected duplicates and normal rerun upserts.

## 4. Gold

Gold rebuilds the `gold` star schema from `silver` (`sql/ddl/gold.sql`,
`sql/gold/build_gold.sql`) and runs 9 reconciliation checks.

```bash
python -m pipeline.gold.build            # full rebuild, then checks
python -m pipeline.gold.build --checks   # checks only
```

Gold's existing `data/local/logs/<run_id>.log` records table counts and all
9 checks' PASS/FAIL results. It does not create a separate rejection report.

## 5. Graph (Neo4j)

Builds the 2026 REG wallet-participation graph in AuraDB from Gold. Needs a
successful Gold build and the `NEO4J_*` values in `.env`.

```bash
python -m pipeline.graph.extract       # read-only Gold snapshot, validated manifest
python -m pipeline.graph.load_neo4j    # load, check, clean up stale elements
```

Details, checks, and the repeatability test: `pipeline/graph/README.md`.

## 6. Research datasets and notebooks

These read Gold independently of the dashboard:

- [Features](features/README.md): per-wallet behavioural features and analysis helpers.
- [Similarity](similarity/README.md): participation overlap, randomized baselines,
  community detection, and SQL vs Cypher validation and benchmarks.
- [Trader intelligence notebooks](../notebooks/trader_intelligence/README.md):
  EDA, PCA, clustering, explanations, and community comparisons.

Install `requirements-analysis.txt` for this work. Generated datasets and reports
are stored under `data/local/`; they are not required to start the dashboard.

## Dashboard and deployment

The [Streamlit dashboard](../dashboard/README.md) reads RDS Gold directly.
[Deployment instructions](../infra/README.md) cover ECS Fargate and the GitHub
Actions workflow that tests, builds, and requests deployment on pushes to `main`.

## Analytical SQL

The [analytical queries](../sql/analytical_queries/README.md) provide the four
commented business questions for submission. The Q3 covering-index comparison
and benchmark are in [optimization](../sql/analytical_queries/optimization/README.md).
The index benchmark is validated on RDS MySQL: identical results for 285 games,
9.907x client-time speedup, and saved before/after EXPLAIN ANALYZE plans.
Research pipelines continue to use parameterized SQL under `sql/research/`.
