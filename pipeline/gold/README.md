# Gold

Rebuilds the MySQL `gold` star schema from `silver` on the same RDS server.
Run from the repository root after Silver has loaded, with the pipeline dependencies
installed and `MYSQL_*` settings configured in `.env`.

```bash
python -m pipeline.gold.build           # create tables if needed, rebuild, check
python -m pipeline.gold.build --checks  # check the existing build only
```

`build.py` executes `sql/ddl/gold.sql` and `sql/gold/build_gold.sql`, then runs
9 reconciliation checks. A failed check makes the command exit with an error.
The full command rebuilds Gold; use `--checks` to inspect it without rebuilding.

Gold supplies the Streamlit dashboard, Neo4j graph extract, and research datasets.
See [pipeline overview](../README.md) for stage order and
[model review](../../docs/reviews/silver_gold_v0.2_review.md) for implementation context.
