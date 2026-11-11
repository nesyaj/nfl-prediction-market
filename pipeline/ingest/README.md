# Ingest

Pulls raw data from the APIs and saves it under `data/bronze/Bronze/`.

- `nflverse.py`: pulls the NFL schedule.
- `gamma_events.py`: pulls Polymarket events and markets.
- `trades.py`: pulls Polymarket trades.
- `prices_history.py`: pulls historical prices.
- `prices_fine_2026.py`: pulls detailed 2026 prices.
- `storage.py`: helper used by the scripts to save responses locally.
- `run_all.py`: runs all of the ingest scripts in the required order.

Run the complete Ingest process:

```bash
python -m pipeline.ingest.run_all
```

The default seasons come from `config/settings.yaml`, currently 2024, 2025,
and 2026.

To pull only selected seasons:

```bash
python -m pipeline.ingest.run_all --season 2025 2026
```

`--season` overrides the default season list. NFLverse still downloads its
single all-seasons schedule file.

The coordinator uses the existing ingest scripts. Completed trades and price
markets are skipped where supported.

After all pulls finish, run the Bronze upload (in bronze folder).

NOTE (can ignore, just wanted to highlight): Saving locally before S3 can be a valid pipeline,
but for this project it is an unnecessary extra staging step if S3 is meant to be the Bronze system of record.
A cleaner cloud pipeline would write the raw API response directly to S3, optionally keeping local storage only for testing.
