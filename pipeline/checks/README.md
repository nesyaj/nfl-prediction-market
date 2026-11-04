# checks

Checks that read local bronze and write a report. No API calls, nothing loaded.

## coverage_2026

Compares all `prices_fine_2026` runs combined (the full run plus any `--slugs` recaptures) with the latest NFLverse schedule.

```bash
python -m pipeline.ingest.nflverse        # if you have not pulled the schedule yet
python -m pipeline.checks.coverage_2026
```

Report: `data/local/reports/coverage_2026_<timestamp>.csv`, one row per finished 2026 NFLverse game.

| Status | Meaning | What to do |
|---|---|---|
| `captured` | Matched and captured | Nothing |
| `in_gamma_not_captured` | The capture saw the Gamma event but skipped it (reason column) | Rerun the capture with `--slugs <slug>` if the reason is wrong |
| `not_in_gamma` | No Gamma event matched in that run's event list | Usually a finished game Gamma had not closed yet (the 11/04 run listed closed events only). Rerun the capture with `--slugs <slug>`; it now lists open events too |
| `captured_no_nflverse_match` | Captured event that matches no finished NFLverse game | Check the slug (kickoff mismatch or a team code difference) |

Matching uses home team, away team, and kickoff within 48 hours, same as EDA 02.
