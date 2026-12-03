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
