# Decision log

One entry per decision. Format: ID, date, decision, reason, status. Add new entries at the bottom. If a decision changes, mark the old one "Superseded by D-0XX" instead of deleting it.

## Confirmed

### D-001 | 2026-10-28 | MVP is a historical, descriptive dashboard
Users slice historical NFL game-winner markets by season, week, team, game, and time before kickoff to answer the four business questions. No predictions, no trading.
**Reason:** Matches the submitted use case and keeps scope achievable.

### D-002 | 2026-10-28 | Checkpoints are flexible
The 24h and 1h before-kickoff checkpoints may change based on the data we can actually retrieve. Preferred approach: store the full pre-kickoff price path and treat hours-before-kickoff as a dimension, so checkpoints are chosen at query time.
**Reason:** The 5-game pilot found only 8 of 20 checkpoints usable with 3-hour price buckets.

### D-003 | 2026-10-28 | Database is MySQL 8 on AWS RDS
**Reason:** The team's RDS instance and earlier work use MySQL. Slides that say PostgreSQL need updating before the final presentation.

### D-004 | 2026-10-28 | NFLverse is the source of truth for games
NFLverse supplies game ID, season, week, game type, home/away, and final scores. Polymarket supplies markets, prices, trades, and wallets.
**Reason:** Verified problems in Polymarket game fields: `eventWeek` is wrong after week 11, scores are missing for 15 of 285 games, and team records are current rather than as of the game. Slides need updating to show NFLverse as a source.

### D-005 | 2026-10-28 | Team is a required slicing dimension
Users must be able to filter by team, both as the team backed in a market and as home or away team in a game.
**Reason:** Requested by Jaysen. Design note for Phase 2: team plays more than one role (outcome team, home team, away team), so the model needs to handle that cleanly.

### D-006 | 2026-10-28 | Season scope order
1. 2025 season end to end.
2. Earlier seasons, as far back as Polymarket has NFL game markets.
3. 2026 games already played.
**Reason:** Prove the pipeline on one complete season before widening. Note: earlier seasons are limited by Polymarket coverage, not NFLverse. Phase 1 should check how far back Polymarket NFL game markets go.

### D-007 | 2026-10-28 | Stretch goals
Live order books, 5-minute trends, injury reports, weather event studies, and other forward-looking features from the 10/27 meeting notes are stretch goals, considered only after the MVP works.
**Reason:** MVP and Milestone 3 come first.

### D-008 | 2026-10-28 | Pipeline runs as local Python scripts, following standard practice
Plain Python modules run from the command line, with a virtual environment and pinned dependencies. Settings in `config/settings.yaml`; secrets in `.env` and an AWS named profile. No Colab uploads or downloads. The same code will later run in a Docker container.
**Reason:** Repeatable, testable, and ready for the containerization and CI/CD requirements.

### D-009 | 2026-10-28 | Code lives in one GitHub repo
**Reason:** Team collaboration, and CI/CD (week 9) needs it.

### D-010 | 2026-10-28 | Start fresh; old notebooks are reference only
Original Colab notebooks are copied to `notebooks/reference/`. New code is written step by step in `pipeline/`.
**Reason:** Cleaner implementation that can be verified at each step.

### D-011 | 2026-10-28 | Security hardening deferred
Least-privilege IAM, private RDS subnet, and Secrets Manager are deferred until the pipeline works. Hard rule in the meantime: no secrets in code or commits.
**Reason:** Focus on Milestone 3. Required before the final submission.

## Open (decide when we reach that phase)

| ID | Question | Phase | Starting point |
|---|---|---|---|
| O-1 | Final data model structure | 2 | EER draft as silver plus wallet and trade tables; slides star schema as gold |
| O-2 | Keys: source IDs vs. surrogate keys | 2 | Source IDs as text in silver, surrogate integer keys in gold |
| O-3 | Which optimization to prove for Milestone 3 | 6 | Index on the trades fact table, if Phase 1 shows enough trade volume |
| O-4 | Which checkpoints to use for question 2 | 1 | Decided by the feasibility memo |
| O-5 | Work split across the team | After Phase 1 | Jaysen does initial setup |
