# graph

Neo4j wallet-participation graph (2026 REG), built from Gold.

| Where | What |
|---|---|
| `docs/data_model/graph.md` | Design: nodes, relationships, the 29 TRADED properties, load and cleanup rules |
| `graph/sql/` | M1 read-only source checks against RDS (`m1_source_checks.sql`, results in `m1_results.txt`) |
| `pipeline/graph/` | Extract, load, and repeatability code, with run commands |
| `graph/cypher/` | Read-only, parameterized participation-similarity queries (Phase C, D-028): C1 neighbours, C1v wallet summary (validation), C2 pair detail, C2s pair summary, C3 neighbour markets. Run through `pipeline/similarity/crosscheck.py` and `benchmark.py`; design in `docs/analytics/similarity.md` section 6 |
