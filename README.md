# NFL Prediction Market Intelligence Platform

Cloud Native Data Engineering (ADSP 31011) team final project.

A descriptive dashboard for exploring how Polymarket priced NFL games. Users can slice historical game-winner markets by season, week, team, game, and time before kickoff to answer four questions:

| # | Question | In plain terms |
|---|---|---|
| 1 | Calibration | When a team is priced at 70%, does it win about 70% of the time? |
| 2 | Information arrival | Are prices more accurate closer to kickoff? |
| 3 | Market activity | Which games attract the most trading, and when? |
| 4 | Wallet network | Which wallets keep showing up in the same markets? |

## Data sources

| Source | What we use it for | Access |
|---|---|---|
| Polymarket Gamma API | Games as listed on Polymarket, markets, outcome tokens, resolution | Public, no key |
| Polymarket Data API / CLOB API | Price history, trades, wallet positions | Public, no key |
| NFLverse schedules (CSV) | Official game IDs, season, week, game type, home/away, final scores | Public file |

## Plan to Milestone 3

Each phase has a check that must pass before the next one starts.

| Phase | Work | Gate | Status |
|---|---|---|---|
| 0 | Decisions and repo skeleton | Decisions logged, repo on GitHub | In progress (needs GitHub push) |
| 1 | Feasibility: what price and trade history can we get? | Go/adjust memo for each question | Next |
| 2 | Data model: silver (normalized) and gold (star), MySQL DDL | DDL builds cleanly; grain written for every table | Not started |
| 3 | Bronze: raw files and NFLverse into S3 with a manifest | All 2025 games present; files match manifest | Not started |
| 4 | Silver: S3 to MySQL with data-quality checks and rejection log | Counts reconcile; every market maps to one game | Not started |
| 5 | Gold: star schema built in MySQL | Grain checks pass | Not started |
| 6 | Milestone 3: 4+ analytical queries and one optimization | Before/after EXPLAIN ANALYZE numbers | Not started |

## Repo layout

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

Full setup steps (Python environment, pinned dependencies, AWS profile, MySQL connection) will be added in Phase 1 when the first script is written. Until then:

1. Copy `.env.example` to `.env` and fill in values from the teammate managing AWS (see `docs/aws_setup.md`).
2. Never commit `.env` or anything in `data/`.

## Rules for the team

- Discuss a change before building it. Small steps, each verified.
- Log decisions in `docs/decisions.md` with the date and the reason.
- Store Polymarket token IDs as text, never as numbers.
- No secrets in code, notebooks, or commits.
