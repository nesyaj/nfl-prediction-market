# SQL

MySQL 8 schema, Gold builds, and analytical queries. Run commands from
the repository root. Start with [Analytical queries and optimization](analytical_queries/README.md) for the class
deliverable: four commented business-question queries in one Workbench-ready
script, plus a before/after optimization comparison.

| Directory | Purpose | Runner |
|---|---|---|
| `analytical_queries/` | Four commented business-question queries in `queries.sql` | MySQL Workbench |
| `analytical_queries/optimization/` | Q3 covering-index DDL, before/after SQL, and benchmark | `python sql/analytical_queries/optimization/benchmark.py` |
| `ddl/` | Gold table definitions | `python -m pipeline.gold.build` |
| `gold/` | Rebuild Gold from Silver | `python -m pipeline.gold.build` |
| `research/features/` | Scoped wallet feature queries | `pipeline/features/` |
| `research/similarity/` | Participation overlap and SQL equivalents of Cypher queries | `pipeline/similarity/` |

Silver table definitions live in `pipeline/silver/tables.py`. The dashboard's SQL
is in `dashboard/lib/data.py`. Neo4j queries are in `graph/cypher/`, with source
checks in `graph/sql/`. The existing `research/features/` and `research/similarity/` files are
parameterized query fragments used by Python pipelines, not redundant copies of
the standalone class script. Keep their paths intact. The SQL vs Cypher engine
benchmark is documented in `docs/analytics/similarity.md`; the analytical-query
comparison measures a separate, specific SQL covering-index optimization.

`ddl/` creates Gold tables and `gold/` fills them, so both are needed. Silver
DDL is maintained in Python, not duplicated here. Optimization work is grouped
with the analytical query it improves; there is no separate top-level
`optimization/` folder.
