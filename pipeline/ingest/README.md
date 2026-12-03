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

After each pull, upload the new raw files to S3 (D-023):

```bash
bash pipeline/bronze/sync_bronze.sh --dryrun
bash pipeline/bronze/sync_bronze.sh
```

Local raw files are the ingest staging copy; S3 is the Bronze system of record.
Keep raw responses unchanged. See [Bronze](../bronze/README.md).
