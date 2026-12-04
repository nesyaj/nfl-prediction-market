# NFL Prediction Market Intelligence Platform

Cloud Native Data Engineering (ADSP 31011), UChicago MS in Applied Data Science, Autumn 2026. Team final project.

A descriptive dashboard for exploring how Polymarket priced NFL games. Users can slice historical game-winner markets by season, week, team, game, and time before kickoff to answer four questions:

| # | Question | In plain terms |
|---|---|---|
| 1 | Calibration | When a team is priced at 70%, does it win about 70% of the time? |
| 2 | Information arrival | Are prices more accurate closer to kickoff? |
| 3 | Market activity | Which games attract the most trading, and when? |
| 4 | Wallet network | Which wallets keep showing up in the same markets? |

## Data Sources

| Source | What we use it for | Access |
|---|---|---|
| Polymarket Gamma API | Games as listed on Polymarket, markets, outcome tokens, resolution | Public, no key |
| Polymarket Data API / CLOB API | Price history, trades, and wallet identifiers | Public, no key |
| NFLverse schedules (CSV) | Game IDs, season, week, game type, home/away, kickoff times, final scores, and sportsbook moneylines | Public file |

Seasons in scope: 2024, 2025, and captured 2026 games. Refreshes are manual; this is historical analysis, not a continuously refreshed feed. NFLverse is the source of truth for games, weeks, and scores. Polymarket is the source for markets, prices, trades, and wallets.

### Known data limits

- 2024 and 2025 price history is only available in 12-hour buckets, so checkpoint prices (for example, 24h and 1h before kickoff) come from trades instead (D-017).
- 2026 has finer price history, but Polymarket expires fine-grained history after a few weeks, so it must be captured during the season.
- Polymarket's own week labels and scores are unreliable. NFLverse supplies weeks, scores, and home/away; matching uses the unordered team pair because early 2024 Polymarket home/away labels are reversed.
- Wallet co-participation does not establish coordination, shared identity, or intent. The platform is descriptive and does not place trades.

See the [decision log](docs/decisions.md) for source limitations and design choices.
The [data catalog](docs/data_catalog.md) documents ownership, source licensing,
classification, retention, and current PII handling. Full wallet identifiers remain
in several layers and outputs; masking and access restrictions are not uniform.

## Architecture

```mermaid
flowchart TD
    Sources["Polymarket APIs and NFLverse CSV"] --> Ingest["Python ingest: local raw captures"]
    Ingest --> Bronze["Amazon S3: immutable Bronze"]
    Bronze --> Silver["Amazon RDS MySQL: Silver"]
    Silver --> Gold["Amazon RDS MySQL: Gold star schema"]
    Gold --> Dashboard["Streamlit dashboard on ECS Fargate"]
    Gold --> Graph["Neo4j AuraDB: wallet participation"]
    Graph --> Dashboard
    Gold --> Research["Feature and similarity research datasets"]
    Graph --> Validation["Cypher validation and SQL comparison"]
    Research --> Notebooks["Trader intelligence notebooks"]
```

Silver has seven normalized tables defined in
[pipeline/silver/tables.py](pipeline/silver/tables.py). Gold supplies the dashboard,
the 2026 regular-season graph, and the research pipelines independently. The
dashboard queries Gold directly and reads Neo4j for Network analysis; research
datasets are not required to start it. Stage commands and validation procedures are in the
[pipeline overview](pipeline/README.md).

## Current Implementation

This summarizes repository code and recorded validation, not confirmation that
cloud services are currently healthy or that course submissions are complete.

| Area | Implemented work and evidence |
|---|---|
| Ingestion and Bronze | NFLverse, Gamma events, trades, historical prices, and fine 2026 prices; ingest coordinator; immutable local captures with acquisition metadata and run IDs; S3 sync. See [ingest](pipeline/ingest/README.md) and [Bronze](pipeline/bronze/README.md). |
| Silver | S3-to-RDS transformations and upserts for seven tables. Null, duplicate, range, and relationship checks produce run-linked rejection logs. See [Silver](pipeline/silver/README.md). |
| Gold | Star schema, trade-based checkpoints, and wallet/game aggregates. The rebuild runs nine reconciliation checks and logs PASS/FAIL results. See [Gold](pipeline/gold/README.md). |
| Neo4j | Validated 2026 REG participation extract, AuraDB loader, reconciliation, stale-element cleanup, and repeatability checks. See [graph pipeline](pipeline/graph/README.md) and [graph model](docs/data_model/graph.md). |
| Analytical SQL | Four commented business questions covering calibration, checkpoint accuracy, activity, and repeated wallet participation. See [queries](sql/analytical_queries/README.md). |
| Proven SQL optimization | RDS MySQL 8.4.11 covering-index benchmark: identical results for 285 games; median client time fell from 9,638.815 ms to 972.889 ms, a 9.907x speedup. Saved timings and execution plans are in the [benchmark results](sql/analytical_queries/optimization/results/sql_index_optimization_20261203T214447Z_08b9e6/README.md). |
| Interactive dashboard | Six Gold-backed views cover market accuracy, price movement, game exploration, trading activity, traders and bots, and teams. Network analysis reads Neo4j for participation, concentration, team overlap, and trader comparisons, reusing the shared Cypher queries. See [dashboard setup](dashboard/README.md). |
| Trader research | Wallet features, validation, PCA, clustering and explanations, participation similarity, null models, communities, and SQL/Cypher comparisons. See [trader intelligence](notebooks/trader_intelligence/README.md), [features](pipeline/features/README.md), and [similarity](pipeline/similarity/README.md). These are research methods, not established trader identities or final personas. |
| Deployment and observability | Docker image with a non-root user and health check; documented ECS Fargate service, Secrets Manager credentials, and CloudWatch logs. GitHub Actions tests, builds, and requests deployment on pushes to main. See [deployment](infra/README.md). |
| Governance | [Data catalog](docs/data_catalog.md) covering the six requested fields, including existing retention and privacy/access gaps. |

### Remaining alignment and submission checks

- The deployment workflow requests an ECS update but does not wait for service
  health. Verify the running task and endpoint separately and collect the green
  CI/CD run, deployment screenshot, and observability evidence for submission.
- Dashboard dependencies currently use lower bounds or unpinned versions. Exact
  dependency pinning remains to be addressed for the final-project requirement.
- Retention policy and privacy/access gaps remain documented in the catalog;
  the deployment guide also records an open RDS network-access restriction.
- The [course checklist](docs/course/requirements.md) retains older status entries.
  Reconcile those with implementation evidence and assemble the final submission
  package, including architecture/model diagrams, screenshots, and slides.

## Repo Layout

```
docs/          data_catalog.md, decisions.md, course/, data_model/, feasibility/,
               analytics/, reference/, reviews/, AWS setup, and handoff notes
config/        non-secret settings (settings.yaml) and seeds/ (team reference data)
pipeline/      Python, one folder per stage (see pipeline/README.md)
  common/        shared helpers: settings, logging, HTTP client, Gamma parsing
  ingest/        pull NFLverse and Polymarket data into local bronze
  bronze/        sync local bronze to S3
  checks/        coverage and game-matching checks
  silver/        S3 bronze -> RDS silver
  gold/          RDS silver -> RDS gold
  graph/         RDS gold -> Neo4j (extract, load, repeatability)
  features/      wallet feature datasets and research helpers
  similarity/    participation overlap, null models, communities, and benchmarks
sql/           ddl/ (Gold schema), gold/ (Silver-to-Gold build)
  analytical_queries/  submission business questions; optimization/ holds Q3 comparison
  research/            features/ and similarity/ SQL used by research pipelines
tests/         pytest
notebooks/     trader_intelligence/ research; reference/ original Colab notebooks
data/          local data and run logs, gitignored
graph/         Neo4j Cypher queries and SQL source checks
dashboard/     Streamlit views, Gold SQL, Neo4j queries, and network calculations
infra/         AWS deployment instructions, cost estimates, cleanup, image push script
Dockerfile     dashboard image, shared Cypher queries, non-root user, health check
.github/       CI/CD workflow: tests, Docker build, and deployment on pushes to main
```

Dashboard setup: [dashboard/README.md](dashboard/README.md).
AWS deployment: [infra/README.md](infra/README.md).
Analytical SQL and optimization: [sql/README.md](sql/README.md).

## Setup

Each teammate must configure their own AWS credentials and local RDS settings.
Credentials are never stored in this repository.

1. Create a virtual environment and install the pipeline dependencies. CI uses Python 3.13:

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   python -m pip install -r requirements.txt
   ```

2. Configure the AWS profile used by the pipeline:

   ```bash
   aws configure --profile nfl-project
   ```

   Enter your own IAM credentials when prompted:

   ```text
   AWS Access Key ID:      your IAM access key
   AWS Secret Access Key:  matching secret access key
   Default region name:    us-east-1
   Default output format:  json
   ```

   This saves that teammate's AWS credentials in their own
   `~/.aws/credentials` file, outside the repository. The pipeline will not ask
   for credentials interactively. It will stop with a credentials error if the
   profile has not been configured.

3. Copy `.env.example` to `.env` and enter the RDS connection values:

   ```bash
   cp .env.example .env
   ```

   For the Neo4j graph, also fill the `NEO4J_*` values from the AuraDB
   credentials file.

   Use these values for the shared project resources:

   ```text
   S3_BUCKET=nfl-polymarket-2026
   MYSQL_DATABASE=silver
   ```

   Silver tables live in the `silver` schema. Gold tables live in a separate
   `gold` schema on the same RDS server; the gold scripts switch to it
   themselves, so `MYSQL_DATABASE` stays `silver`. Get the host, user, and
   password from the teammate managing AWS (see `docs/aws_setup.md`).

   Each teammate needs their own local `.env`. The file is ignored by Git and
   must never be committed or shared through the repository.

4. Never commit `.env`, AWS credentials, or anything in `data/`.

5. Confirm the setup by running the tests:

   ```bash
   python -m pytest
   ```

   Then follow `pipeline/README.md` to run each stage. Research notebooks and
   their full test dependencies use `requirements-analysis.txt`; the dashboard
   uses `dashboard/requirements.txt`. See the linked READMEs for setup.

### Run the dashboard locally

The dashboard uses its own dependency file and Gold connection configuration:

```bash
python -m pip install -r dashboard/requirements.txt
cd dashboard
cp .streamlit/secrets.toml.example .streamlit/secrets.toml
# Fill in the local connection values and set database = "gold".
streamlit run app.py
```

Alternatively, supply `GOLD_DB_URL`, which takes precedence over Streamlit's
connection settings. Pipeline `.env` settings do not replace the dashboard's
connection configuration.

For Network analysis, also configure `[connections.neo4j]` in Streamlit secrets,
or set `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, and `NEO4J_DATABASE`
in the dashboard process environment. Environment settings take precedence.
The Network page reports the graph's loaded 2026 regular-season coverage and uses
its own controls rather than the global sidebar filters. Without Neo4j settings,
that page reports that it is not connected; the Gold-backed views remain available.
See [dashboard setup](dashboard/README.md).

### Research and validation

Install `requirements-analysis.txt` for the full research environment and tests:

```bash
python -m pip install -r requirements-analysis.txt
python notebooks/trader_intelligence/preflight.py --source gold
```

Research focuses on 2026 REG. Generated datasets, manifests, and run logs live
under gitignored `data/local/`. The [research README](notebooks/trader_intelligence/README.md)
explains the required validated inputs and notebook order.

Offline tests do not establish live RDS, Neo4j, or ECS health. Some tests skip
when local data or optional research dependencies are absent; see the
[test guide](tests/README.md) for scope and live validation references.

## Documentation

| Topic | Reference |
|---|---|
| Data ownership, licensing, sensitivity, retention, and PII | [Data catalog](docs/data_catalog.md) |
| Pipeline commands, checks, and logs | [Pipeline overview](pipeline/README.md) |
| Implemented relational and dimensional model | [Model review](docs/reviews/silver_gold_v0.2_review.md), [Silver definitions](pipeline/silver/tables.py), [Gold DDL](sql/ddl/gold.sql) |
| Graph model and queries | [Graph design](docs/data_model/graph.md), [graph query guide](graph/README.md) |
| Business-question SQL and optimization | [SQL guide](sql/README.md) |
| Dashboard setup | [Dashboard guide](dashboard/README.md) |
| Deployment, security, costs, and cleanup | [AWS deployment](infra/README.md) |
| Research design and results | [Trader intelligence](notebooks/trader_intelligence/README.md), [analytics documents](docs/analytics/) |
| Decisions and course deliverables | [Decision log](docs/decisions.md), [requirements checklist](docs/course/requirements.md) |

The [original model document](docs/data_model/README.md) preserves the Silver
v1.1 design; its proposed entities are not the current physical schema.

## Rules for the Team

- Discuss a change before building it. Small steps, each verified.
- Log decisions in `docs/decisions.md` with the date and the reason.
- Store Polymarket token IDs as text, never as numbers.
- No secrets in code, notebooks, or commits.
