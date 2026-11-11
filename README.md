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

## Plan to Milestone 3

Each phase has a check that must pass before the next one starts.

| Phase | Work | Gate | Status |
|---|---|---|---|
| 0 | Decisions and repo skeleton | Decisions logged, repo on GitHub | Done (2026-10-28) |
| 1 | Feasibility: what price and trade history can we get? | Go/adjust memo for each question | Next |
| 2 | Data model: silver (normalized) and gold (star), MySQL DDL | DDL builds cleanly; grain written for every table | Not started |
| 3 | Bronze: raw files and NFLverse into S3 with a manifest | All 2025 games present; files match manifest | Not started |
| 4 | Silver: S3 to MySQL with data-quality checks and rejection log | Counts reconcile; every market maps to one game | Not started |
| 5 | Gold: star schema built in MySQL | Grain checks pass | Not started |
| 6 | Milestone 3: 4+ analytical queries and one optimization | Before/after EXPLAIN ANALYZE numbers | Not started |

## Repo Layout

```
docs/         decisions, feasibility memo, data model, course requirements, AWS setup
config/       non-secret settings (settings.yaml)
pipeline/     Python: common helpers, ingest (bronze), silver, gold
sql/          ddl, analytics queries, optimization evidence
tests/        pytest
notebooks/    exploration; reference/ holds the original Colab notebooks
data/         local data, gitignored
app/          Streamlit (later)
graph/        Neo4j (later)
infra/        Docker, deploy, teardown (later)
.github/      CI/CD workflows (later)
```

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

   Each teammate needs their own local `.env`. The file is ignored by Git and
   must never be committed or shared through the repository.

4. Never commit `.env`, AWS credentials, or anything in `data/`.

## Rules for the Team

- Discuss a change before building it. Small steps, each verified.
- Log decisions in `docs/decisions.md` with the date and the reason.
- Store Polymarket token IDs as text, never as numbers.
- No secrets in code, notebooks, or commits.
