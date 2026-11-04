# common

Shared helpers used by every pipeline module.

| File | What it does |
|---|---|
| `settings.py` | Loads `config/settings.yaml` and reads `.env` into the environment (no extra dependency) |
| `run_context.py` | `new_run_id(job)` and `get_logger(run_id, log_dir)`. Every log line carries the run_id |
| `http_client.py` | `HttpClient.get()`: rate limit from settings, retries 429/5xx honoring `Retry-After`, never raises on HTTP errors so the raw body can still be saved |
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

## Switching to S3

Fill in `S3_BUCKET`, `AWS_PROFILE`, `AWS_REGION` in `.env` and set `BRONZE_STORAGE=s3`. Files already written locally can be uploaded unchanged with `aws s3 sync data/bronze/Bronze s3://<bucket>/Bronze`.
