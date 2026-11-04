# silver

Bronze to silver transforms and data-quality checks. Each loader has a pure transform (testable offline, `--dry-run`) and a load step that upserts into MySQL, so reruns update rows instead of duplicating them.

| Module | Tables | Source | Status |
|---|---|---|---|
| `teams_games.py` | `team`, `team_alias`, `game` | `config/seeds/`, latest NFLverse bronze | Built, tested offline. Dry run 2026-11-04: 32 teams, 102 aliases, 842 games (691 played), 0 rejected |

## Running teams_games

Needs these tables to exist first (from `sql/ddl/silver.sql`): `pipeline_run`, `team`, `team_alias`, `game`, `rejection_log`. Column names and types must match `docs/data_model/README.md`, including `run_id` and `loaded_at_utc` on every data table (D-024).

Run every command from the repo root, not from inside `pipeline/`.

1. `pip install -r requirements.txt` (adds PyMySQL)
2. On a fresh clone, bronze is not in git. Set up `aws configure --profile nfl-project`, then pull the NFLverse file:
   `aws s3 sync s3://nfl-polymarket-2026/Bronze/nflverse data/bronze/Bronze/nflverse --profile nfl-project`
   (later loaders need all of `Bronze/`, about 3.3 GB)
3. `cp .env.example .env`, then fill in `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_DATABASE`, `MYSQL_USER`, `MYSQL_PASSWORD` in `.env`
4. `python -m pipeline.silver.teams_games --dry-run` (no database; checks the bronze file and counts)
5. `python -m pipeline.silver.teams_games`
6. Check in MySQL:
   ```sql
   SELECT COUNT(*) FROM team;          -- 32
   SELECT COUNT(*) FROM team_alias;    -- 102
   SELECT season, COUNT(*), SUM(home_score IS NOT NULL) AS played FROM game GROUP BY season;  -- 285, 285, 272
   SELECT * FROM pipeline_run ORDER BY started_at_utc DESC LIMIT 1;  -- status = success
   ```
7. Run step 5 again. Counts should not change (upsert), and a second `pipeline_run` row appears.

Requires MySQL 8.0.19 or newer (the upsert uses the `AS new` row alias). MariaDB will not work.

## Rejection rules

`team_unknown`, `same_team`, `score_partial`, `kickoff_missing`, `bad_value`, `duplicate`, `alias_conflict`. Details in the module docstring. Rejected rows go to `rejection_log` with the raw record.
