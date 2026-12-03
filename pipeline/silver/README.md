# Silver Layer

The silver layer reads the raw Bronze files from S3, cleans them with pandas, and loads
the resulting tables into RDS MySQL with SQLAlchemy.

- `s3_connection.py`: connects to the Bronze S3 bucket and reads raw files.
- `transforms.py`: uses pandas to turn the raw files into table-shaped data.
- `tables.py`: defines the seven permanent MySQL table structures.
- `rds_load.py`: connects to RDS and pushes the structured data into the tables.
- `pipeline.py`: runs those four steps in order.

The seven tables are `team`, `game`, `market`, `outcome_token`,
`price_observation`, `wallet`, and `trade`.

Test a small sample without writing to RDS:

```bash
python -m pipeline.silver.pipeline --season 2025 --dry-run --limit-files 1
```

Run the complete Silver load for every configured season:

```bash
python -m pipeline.silver.pipeline
```

Resume only the trade phase without reprocessing prices:

```bash
python -m pipeline.silver.pipeline --only trades
```

The pipeline reads directly from S3. It does not download Bronze to the local
computer. The complete command creates the seven tables if needed and safely
upserts rows when it is rerun.

Inspect the tables with any MySQL client, such as MySQL Workbench. Gold build
instructions are in [the Gold README](../gold/README.md).

## Rejection logging

Silver extends the existing `pipeline/common/run_context.py` logging helpers to
meet the class requirement for null, duplicate, and range checks with rejection
logging. Each run, including `--dry-run`, writes two files with the same run ID:

- `data/local/logs/<run_id>.log`: existing progress, row counts, and completion
  messages, plus rejection counts by rule and an error message if the run fails.
- `data/local/logs/<run_id>_rejections.jsonl`: rejected records with the run ID,
  stage, UTC timestamp, source, entity, and rule.

Silver logs invalid required values, duplicate keys removed during transformation,
invalid price/size ranges or trade sides, unmatched moneyline games/outcomes,
and price/trade tokens missing from the selected markets. Rows outside the requested
season/game scope and non-moneyline markets are scope filters, not rejections.
An empty rejection file means no rejections were recorded; check the text log to
confirm whether the run completed and whether it used a sample.

Rerun upserts and existing trade keys ignored in MySQL retain their current behavior;
these are not logged as rejected duplicates. This is transformation-level logging,
not an audit of every database insert. Logs may contain wallet addresses and remain
in gitignored `data/`; Bronze is never modified. No rejection table is added to RDS.
