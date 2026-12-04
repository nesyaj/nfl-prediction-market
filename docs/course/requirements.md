# Course requirements checklist

Source: `Class Resources/Final Project.pdf` and `Syllabus.pdf` (in the parent folder, outside the repo). Final project is 100 points, 20% of the course grade. Team project overall is 40%.

## Milestones

| Milestone | Course week | Deliverable | Status |
|---|---|---|---|
| M1 Team and use case | 2 | Team, use case, candidate sources | Submitted (`_archive/Archive_original_proposal_Assignment 1.pptx`) |
| M2 Conceptual/logical model | 4 | ER model: conceptual and logical, normalized | Submitted Oct 25 (`Submission_PartA.pptx`). Model will be revised in Phase 2. |
| M3 SQL and analytics queries | 6 | Working analytical queries on our own data, one optimization proven | Four queries implemented; covering-index optimization validated on RDS: 9.907x speedup and saved execution plans |
| M4 Pipeline implementation | 8 | Ingestion through gold with data-quality and PII/access-control checks | Not started |
| M5 Production-readiness review | 9 | Containerized app, CI/CD, basic observability, deployed to cloud | Not started |
| Final | 10 | Live demo, presentation, submission package | Not started |

## What Milestone 3 needs from us

The Phase 1 to 6 work in `README.md` delivers all of this:

- [ ] Data ingested from the APIs and stored (bronze in S3)
- [ ] Relational model built in MySQL (silver)
- [ ] Star schema built (gold)
- [ ] At least 4 analytical SQL queries answering real business questions, each commented with its question
- [x] One optimization (index, partition, or materialized view) with before/after numbers: covering index, identical 285 game results, 9.907x speedup, saved EXPLAIN ANALYZE plans

Prepared files: [business-question queries](../../sql/analytical_queries/queries.sql)
and [optimization comparison](../../sql/analytical_queries/optimization/README.md).
The four-query script was reported as executed in Workbench. The Q3 covering-index comparison
is validated on RDS MySQL 8.4.11: identical results for 285 games, median client
time reduced from 9,638.815 ms to 972.889 ms, and saved plans showing a covering
index lookup. The research SQL in `sql/research/` serves separate
feature and similarity pipelines.

## Final project components

| # | Component | Key requirements | Phase / week | Status |
|---|---|---|---|---|
| 1 | Ingestion and data quality | Live API or public dataset; raw preserved with license, access date, refresh policy; null, duplicate, range checks with rejection logging | Phases 3 to 4 | Partial (2025 Gamma pull exists) |
| 2 | Data modeling | Relational model with 5+ entities, correct keys, cardinality, normalization; one non-relational DB justified by an access pattern | Phase 2; Neo4j week 7 | Draft only |
| 3 | Warehouse and analytics | Bronze/silver/gold; star schema; 4+ SQL queries; one proven optimization | Phases 3 to 6 | Not started |
| 4 | Interactive app | Streamlit, Dash, or FastAPI querying live data (no static exports) | Weeks 6 to 9 | Not started |
| 5 | Cloud deployment and containers | Docker (non-root, pinned deps, health check); real cloud target with URL; CI/CD with build, test, deploy and a green run; cost, IAM, cleanup command documented | Week 9 | Not started |
| 6 | Observability and governance | Logs, metrics, health checks; data catalog with owner, source, license, sensitivity, retention, PII handling | Weeks 6 to 9 | Not started |

## Final submission package

- [ ] Architecture diagram naming every system and data store
- [ ] ER model (conceptual and logical) and graph model
- [ ] SQL script with all analytical queries, commented
- [ ] Pipeline and app source code, Dockerfile, CI/CD config
- [ ] Cloud deployment evidence: screenshot, live URL, cost estimate, IAM posture, cleanup command
- [ ] Observability evidence
- [x] Data catalog / classification note: [docs/data_catalog.md](../data_catalog.md); retention approval and documented privacy/access gaps remain open
- [ ] Dashboard screenshots
- [ ] Final slides (pptx or pdf)

## Grading (10 points each)

Ingestion and quality; data modeling; analytical/warehouse layer; polyglot persistence; interactive app; containerization and CI/CD; observability and governance; cloud deployment evidence; architecture and trade-off justification; live demo and Q&A.
