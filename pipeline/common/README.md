# common

Shared helpers used by every pipeline module.

| File | What it does |
|---|---|
| `settings.py` | Loads `config/settings.yaml` and reads `.env` into the environment (no extra dependency) |
| `run_context.py` | `new_run_id(job)` and `get_logger(run_id, log_dir)`. Every log line carries the run_id |
| `http_client.py` | `HttpClient.get()`: rate limit from settings, retries 429/5xx honoring `Retry-After`, never raises on HTTP errors so the raw body can still be saved |
| `db.py` | `connect()` to MySQL from `.env` (UTC session, autocommit off); `start_run` / `finish_run` write `pipeline_run`; `insert_rejections` writes `rejection_log` |
| `storage.py` | `BronzeStorage.write_json(key, record)` to `data/bronze/` or S3 (set `BRONZE_STORAGE`). Refuses to overwrite (bronze is immutable). `envelope()` builds the standard metadata wrapper |

## Bronze envelope

Every bronze file is one API response wrapped like this:

```json
{"run_id": "...", "source": "polymarket_data", "endpoint": "/v2/prices-history",
 "url": "...", "params": {...}, "http_status": 200, "trace_id": "...",
 "extracted_at_utc": "...", "response": <body exactly as returned>}
```

## Bronze key pattern

`Bronze/<source>/<endpoint>/season=<YYYY>/dt=<YYYY-MM-DD>/run_id=<run_id>/...`

The `run_id=` folder keeps reruns on the same day from colliding, so nothing is ever overwritten.

## S3 (D-023)

Keep `BRONZE_STORAGE=local`. Resume logic and checks read the local folder only, so `s3` mode would hide new files from them. After each ingest run, upload with:

```
bash scripts/sync_bronze.sh            # add --dryrun to preview
```

Teammates download with `bash scripts/pull_bronze.sh` (optionally a subfolder, such as `nflverse`). Both wrap `aws s3 sync` and never delete.

Keys live in `~/.aws/credentials` under the `nfl-project` profile (`aws configure --profile nfl-project`). Never use `--delete`.
