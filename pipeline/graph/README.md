# Graph

Builds the Neo4j wallet-participation projection from Gold. Design: `docs/data_model/graph.md`.

| Step | Module | Status |
|---|---|---|
| Extract and validate | `extract.py` | Built (Milestone 2) |
| Load into Neo4j | `load_neo4j.py` | Built (Milestone 3) |

## Extract

```bash
python -m pipeline.graph.extract
```

- Reads `gold` on RDS in one READ ONLY, consistent-snapshot transaction. Writes nothing to MySQL.
- Scope: 2026 REG (`SCOPE` in `extract.py`).
- Writes `data/local/graph/<run_id>/`: `traded`, `traders`, `markets`, `games`, `weeks`, `teams` as `.jsonl.gz`, plus `rejections.jsonl.gz` if any rule fails.
- Writes `manifest.json` **last**, with every check, file row counts, and SHA-256 hashes. `status` is `validated` only if all checks pass; otherwise `failed` and the command exits 1.
- The loader must refuse any extract whose manifest is not `validated`.

## Load

```bash
python -m pipeline.graph.load_neo4j --check-only   # verify the newest validated extract; no Neo4j
python -m pipeline.graph.load_neo4j                # load it into AuraDB
```

1. Refuses the extract unless `manifest.json` says `validated`, no check failed, the 29 TRADED properties match, and every file's SHA-256 and row count match.
2. Creates 5 uniqueness constraints, then loads in batches of 5,000: Team, Week, Game (+ IN_WEEK, HOME, AWAY), Market (+ FOR_GAME), Trader, TRADED. `MERGE` on source keys, `SET n = props` (full overwrite). A batch that writes fewer rows than it sent stops the load.
3. Post-load checks on this load's elements (counts per label and type, trade and notional sums, pregame count, game shape, no duplicate TRADED).
4. Only if all pass: deletes everything without the current `load_id`, then checks graph totals equal the manifest.
5. Writes `data/local/graph/<extract>/load_<load_id>.json` (status, timings, checks, deletions, error) whether it succeeds or fails.

Neo4j stores shares and notional as floats; exact decimals stay in MySQL. The notional sum check allows $0.01.

Credentials: `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, `NEO4J_DATABASE` in `.env`.

## Repeatability test

`repeatability.py` hashes the content of every node label and relationship type (properties plus endpoint keys, `load_id` excluded, rows sorted) so two graphs can be compared exactly. It also compares two extracts by content, because the manifest SHA-256s differ between extracts even when the data is the same (no row order, gzip timestamp).

The graph is repeatable if all three tests pass:

| Test | Proves |
|---|---|
| A. Reload the same extract | MERGE + overwrite is idempotent; nothing doubles; cleanup deletes nothing |
| B. Re-extract from Gold | The extract is deterministic for an unchanged Gold build |
| C. Load the new extract | The full Gold to Neo4j path rebuilds the identical graph |

One command runs all three (about 3 to 4 minutes). Do not rebuild Gold while it runs.

```bash
python -m pipeline.graph.repeatability run-all
```

It fingerprints the graph, reloads the current extract (A), runs a fresh extract and compares content (B), loads that extract (C), fingerprints after each load, and writes `data/local/graph/repeatability_<stamp>.json` with `status: repeatable` or `not_repeatable`. It changes Neo4j only through the normal loader. Individual steps are also available: `fingerprint --tag X`, `compare FP_A FP_B`, `compare-extracts DIR_A DIR_B`.

Pass criteria: every `compare` prints `RESULT: IDENTICAL`; both new load stats files show `status: success` and `cleanup_deleted` of 0 relationships and 0 nodes; each fingerprint shows exactly one `load_id` and 0 unexpected nodes or relationships. Fingerprints are saved under `data/local/graph/fingerprints/` (gitignored).

These tests do not exercise deletion of stale data, because nothing is stale. The offline tests only prove cleanup is skipped when a load fails. A real stale-deletion check needs a Gold build that drops or changes rows.

Tests: `pytest tests/test_graph_extract.py tests/test_graph_load.py tests/test_graph_repeatability.py` (offline).
