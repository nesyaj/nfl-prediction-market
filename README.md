# NFL Prediction Market Intelligence Platform

Cloud Native Data Engineering (ADSP 31011) team final project.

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
| Polymarket Data API / CLOB API | Price history, trades, wallet positions | Public, no key |
| NFLverse schedules (CSV) | Official game IDs, season, week, game type, home/away, final scores | Public file |

Seasons in scope: 2024, 2025, and 2026 to date. NFLverse is the source of truth for games, weeks, and scores. Polymarket is the source for markets, prices, trades, and wallets.

### Known data limits

- 2024 and 2025 price history is only available in 12-hour buckets, so checkpoint prices (for example, 24h and 1h before kickoff) come from trades instead (D-017).
- 2026 has finer price history, but Polymarket expires fine-grained history after a few weeks, so it must be captured during the season.
- Polymarket's own week labels and scores are unreliable, so week and score always come from NFLverse.

Full decision log: `docs/decisions.md`.

## Architecture

```text
Polymarket APIs + NFLverse CSV
  -> Ingest (Python)            raw responses saved to data/bronze/
  -> S3 Bronze                  s3://nfl-polymarket-2026/Bronze/ (raw, never edited)
  -> RDS MySQL `silver` schema  7 normalized tables, loaded from S3
  -> RDS MySQL `gold` schema    star schema built from silver
  -> Neo4j AuraDB               wallet-participation graph, 2026 REG, rebuilt from gold
  -> Streamlit dashboard        dashboard/, deployed on ECS Fargate via GitHub Actions
```

Run commands for each stage are in `pipeline/README.md`.

## Plan to Milestone 3

Each phase has a check that must pass before the next one starts.

| Phase | Work | Gate | Status |
|---|---|---|---|
| 0 | Decisions and repo skeleton | Decisions logged, repo on GitHub | Done (2026-10-28) |
| 1 | Feasibility: what price and trade history can we get? | Go/adjust memo for each question | Done (2026-11-03) |
| 2 | Data model: silver (normalized) and gold (star), MySQL DDL | DDL builds cleanly; grain written for every table | Silver implemented; gold v0.2 built |
| 3 | Bronze: raw files and NFLverse into S3 with a manifest | All 2024 to 2026 games present; files match manifest | Done (2026-11-04) |
| 4 | Silver: S3 to MySQL with data-quality checks and rejection log | Counts reconcile; every market maps to one game | Loaded; transformation rejection logging implemented alongside existing run logs |
| 5 | Gold: star schema built in MySQL | Grain and reconciliation checks pass | Done (v0.2 merged 2026-11-17, 9 checks pass) |
| 5b | Neo4j wallet graph (2026 REG) from gold | Extract and load reconcile to gold; reload is repeatable | Done (2026-11-18): loaded and repeatable (reload, re-extract, reload give an identical graph) |
| 6 | Milestone 3: 4+ analytical queries and one optimization | Before/after EXPLAIN ANALYZE numbers | Four commented queries in sql/analytical_queries/; covering-index optimization validated on RDS: identical 285 game rows, 9.907x client-time speedup, saved EXPLAIN ANALYZE plans |

## Repo Layout

```
docs/          decisions, feasibility, data model, course requirements, AWS setup,
               handoff notes, reviews/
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
notebooks/     exploration; reference/ holds the original Colab notebooks
data/          local data and run logs, gitignored
graph/         Neo4j source checks (design in docs/data_model/graph.md)
dashboard/     Streamlit dashboard, views, and data access helpers
infra/         AWS deployment instructions and image push script (Dockerfile at repo root)
.github/       CI/CD workflow: tests, Docker build, and deployment on pushes to main
```

Dashboard setup: [dashboard/README.md](dashboard/README.md).
AWS deployment: [infra/README.md](infra/README.md).
Analytical SQL and optimization: [sql/README.md](sql/README.md).

## Setup

Each teammate must configure their own AWS credentials and local RDS settings.
Credentials are never stored in this repository.

1. Install the Python dependencies:

   ```bash
   pip install -r requirements.txt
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

The milestone table summarizes implementation evidence, not submission status.
`docs/course/requirements.md` retains an older checklist and needs a separate
review against the course rubric before marking deliverables complete.

## Rules for the Team

- Discuss a change before building it. Small steps, each verified.
- Log decisions in `docs/decisions.md` with the date and the reason.
- Store Polymarket token IDs as text, never as numbers.
- No secrets in code, notebooks, or commits.
