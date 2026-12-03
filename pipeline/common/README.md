# Common

Shared helpers used by the pipeline:

- `http_client.py`: API requests, rate limiting, and retries.
- `settings.py`: loads settings and environment variables.
- `run_context.py`: creates run IDs, console/file loggers, and Silver's `RejectionLog` writer.
- `gamma.py`: shared Polymarket Gamma helpers.

Silver and Gold text logs live at `data/local/logs/<run_id>.log`. Silver also
writes rejected records to `data/local/logs/<run_id>_rejections.jsonl` with the
same run ID. Gold keeps reconciliation results in its existing text log.
Details: [Silver logging](../silver/README.md#rejection-logging) and
[Gold logging](../gold/README.md#logging).
