# SQL

MySQL 8 schema, Gold builds, and analytical queries. Run pipeline commands from
the repository root; analytical files with parameters are composed by Python
and are not standalone MySQL Workbench scripts.

| Directory | Purpose | Runner |
|---|---|---|
| `ddl/` | Gold table definitions | `python -m pipeline.gold.build` |
| `gold/` | Rebuild Gold from Silver | `python -m pipeline.gold.build` |
| `analytics/features/` | Scoped wallet feature queries | `pipeline/features/` |
| `analytics/similarity/` | Participation overlap and SQL equivalents of Cypher queries | `pipeline/similarity/` |

Silver table definitions live in `pipeline/silver/tables.py`. The dashboard's SQL
is in `dashboard/lib/data.py`. Neo4j queries are in `graph/cypher/`, with source
checks in `graph/sql/`. There is no separate optimization directory; benchmark
results and limitations are documented in `docs/analytics/similarity.md`.
