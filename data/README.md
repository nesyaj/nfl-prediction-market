# data (gitignored)

Local copies of data. Nothing in this folder is committed except this README.

- `bronze/Bronze/`: raw responses written by `pipeline/ingest/`; the Bronze sync uploads this directory to S3. Never edit these files.
- `local/`: generated graph extracts, feature and similarity datasets, analysis outputs, and validation reports.
- `local/logs/`: Silver/Gold text logs (`<run_id>.log`) and Silver rejection records (`<run_id>_rejections.jsonl`). Each pair shares a run ID; Gold check results stay in the text log.

Use the pipeline scripts to generate inputs rather than placing exports in a `raw/` directory.

S3 is the system of record for bronze. This folder is a convenience copy.
