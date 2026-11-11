# Bronze

Uploads the raw files produced by Ingest to S3.

```bash
bash pipeline/bronze/sync_bronze.sh
```

The script copies `data/bronze/Bronze/` to `s3://nfl-polymarket-2026/Bronze/` using the `nfl-project` AWS profile.
