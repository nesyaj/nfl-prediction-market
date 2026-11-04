# checks

Checks that read local bronze and write a report. No API calls, nothing loaded.

## gamma_match

Matches the latest `gamma_events` run for a season to NFLverse (unordered team pair, kickoff within 48 hours, D-022). This is also the 2024 matching review. The report flags `home_away_flipped` where Gamma reverses home and away (2024 weeks 1 to 4).

Results 2026-11-04: 2024 285/285 (48 preseason, 62 reversed, 17 kickoff differences of 3 to 20 hours); 2025 285/285; 2026 121/121 played, 42 upcoming already listed, 50 preseason.

```bash
python -m pipeline.checks.gamma_match --season 2025
```

Report: `data/local/reports/gamma_match_<season>_<timestamp>.csv`

| Side | Status | Meaning |
|---|---|---|
| nflverse | `matched` | One Gamma game event for this game |
| nflverse | `no_gamma_event` | None. Expected for future games; the log lists played games with none |
| gamma | `preseason` | Before the season's first NFLverse game. Expected; excluded from silver |
| gamma | `unknown_team_code` | A team code NFLverse does not use. Add it to `TEAM_CODE_ALIASES` in `pipeline/common/gamma.py` |
| gamma | `no_nflverse_game` | Teams are valid but no game within the window. Look at the slug |
| gamma | `ambiguous` / `duplicate` | More than one candidate, or a second event for the same game |

Checked against the 2026 bronze already on disk: 121 of 121 played games matched, 50 preseason, nothing else unmatched.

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
