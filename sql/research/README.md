# Research SQL

SQL query fragments for the trader research pipelines and notebooks.
These are assembled and parameterized by Python, rather than run as a
standalone submission script.

- `features/`: wallet activity and behavioural feature extraction, used by `pipeline/features/`.
- `similarity/`: wallet co-participation analysis and SQL vs Cypher comparisons, used by `pipeline/similarity/`.

The business-question queries and optimization comparison for submission live
in [analytical_queries/](../analytical_queries/README.md).
