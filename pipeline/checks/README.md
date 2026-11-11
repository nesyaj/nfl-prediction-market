# Checks

Validates the raw data saved by Ingest. These scripts do not call APIs or load RDS.

- `gamma_match.py`: checks Polymarket events against NFLverse games.
- `coverage_2026.py`: checks detailed 2026 price coverage.

Examples:

```bash
python -m pipeline.checks.gamma_match --season 2025
python -m pipeline.checks.coverage_2026
```
