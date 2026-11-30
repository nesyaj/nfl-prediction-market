# Decision log

One entry per decision. Format: ID, date, decision, reason, status. Add new entries at the bottom. If a decision changes, mark the old one "Superseded by D-0XX" instead of deleting it.

## Confirmed

### D-001 | 2026-10-28 | MVP is a historical, descriptive dashboard
Users slice historical NFL game-winner markets by season, week, team, game, and time before kickoff to answer the four business questions. No predictions, no trading.
**Reason:** Matches the submitted use case and keeps scope achievable.

### D-002 | 2026-10-28 | Checkpoints are flexible
The 24h and 1h before-kickoff checkpoints may change based on the data we can actually retrieve. Preferred approach: store the full pre-kickoff price path and treat hours-before-kickoff as a dimension, so checkpoints are chosen at query time.
**Reason:** The 5-game pilot found only 8 of 20 checkpoints usable with 3-hour price buckets.

### D-003 | 2026-10-28 | Database is MySQL 8 on AWS RDS
**Reason:** The team's RDS instance and earlier work use MySQL. Slides that say PostgreSQL need updating before the final presentation.

### D-004 | 2026-10-28 | NFLverse is the source of truth for games
NFLverse supplies game ID, season, week, game type, home/away, and final scores. Polymarket supplies markets, prices, trades, and wallets.
**Reason:** Verified problems in Polymarket game fields: `eventWeek` is wrong after week 11, scores are missing for 15 of 285 games, and team records are current rather than as of the game. Slides need updating to show NFLverse as a source.

### D-005 | 2026-10-28 | Team is a required slicing dimension
Users must be able to filter by team, both as the team backed in a market and as home or away team in a game.
**Reason:** Requested by Jaysen. Design note for Phase 2: team plays more than one role (outcome team, home team, away team), so the model needs to handle that cleanly.

### D-006 | 2026-10-28 | Season scope order
1. 2025 season end to end.
2. Earlier seasons, as far back as Polymarket has NFL game markets.
3. 2026 games already played.
**Reason:** Prove the pipeline on one complete season before widening. Note: earlier seasons are limited by Polymarket coverage, not NFLverse. Phase 1 should check how far back Polymarket NFL game markets go.

### D-007 | 2026-10-28 | Stretch goals
Live order books, 5-minute trends, injury reports, weather event studies, and other forward-looking features from the 10/27 meeting notes are stretch goals, considered only after the MVP works.
**Reason:** MVP and Milestone 3 come first.

### D-008 | 2026-10-28 | Pipeline runs as local Python scripts, following standard practice
Plain Python modules run from the command line, with a virtual environment and pinned dependencies. Settings in `config/settings.yaml`; secrets in `.env` and an AWS named profile. No Colab uploads or downloads. The same code will later run in a Docker container.
**Reason:** Repeatable, testable, and ready for the containerization and CI/CD requirements.

### D-009 | 2026-10-28 | Code lives in one GitHub repo
**Reason:** Team collaboration, and CI/CD (week 9) needs it.

### D-010 | 2026-10-28 | Start fresh; old notebooks are reference only
Original Colab notebooks are copied to `notebooks/reference/`. New code is written step by step in `pipeline/`.
**Reason:** Cleaner implementation that can be verified at each step.

### D-011 | 2026-10-28 | Security hardening deferred
Least-privilege IAM, private RDS subnet, and Secrets Manager are deferred until the pipeline works. Hard rule in the meantime: no secrets in code or commits.
**Reason:** Focus on Milestone 3. Required before the final submission.

### D-012 | 2026-11-02 | Silver model v1 (proposed, lock at 11/03 meeting)
Nine entities plus two operational tables, as written in `docs/data_model/README.md`. Data model work starts before the full feasibility memo because the tables do not depend on price fidelity or trade volume; those affect row counts and open items only.
**Reason:** Team is behind; bronze and silver loading can start now.

### D-013 | 2026-11-02 | Keys: natural source keys in silver, surrogates in gold
Silver uses `game_id` (NFLverse), `team_code`, Gamma `event_id`/`market_id`, `token_id`, `proxy_wallet`. Foreign keys use the same column name as the key they reference. Resolves O-2.
**Reason:** Simpler loads with no ID lookups; gold surrogates keep the star schema fast.

### D-014 | 2026-11-02 | NFLverse `game.kickoff_utc` is the canonical kickoff
Gamma `gameStartTime` is kept as `market.source_kickoff_utc` and checked against it.
**Reason:** One source of truth for hours-before-kickoff (extends D-004).

### D-015 | 2026-11-02 | Wallet positions are derived from trades
No dependency on `/positions` for closed markets.
**Reason:** That endpoint is unproven for resolved markets; question 4 only needs wallet-to-market links.

### D-016 | 2026-11-02 | Include NFLverse sportsbook moneylines on `game`
Two nullable columns. Enables a Polymarket vs. sportsbook comparison later.

### D-017 | 2026-11-03 | Checkpoint prices come from trades
Last pregame trade at or before each checkpoint (either token). Supported: 24h, 12h, 6h, 3h, 1h, 15m, close; 48h only with an age flag. Resolves O-4.
**Reason:** EDA 02: price history is 12-hour only for 2024 and 2025; trades give a price no older than 60 minutes at every checkpoint from 24h in.

### D-018 | 2026-11-03 | Season scope is 2024, 2025, 2026
Updates D-006. No Polymarket NFL game events exist for 2022 or 2023. 2024 needs a matching review first.

### D-019 | 2026-11-03 | Capture 2026 fine-grained prices this week
5-min and 30-min price history for 2026 games, before it expires. **Reason:** EDA 02 B3.

### D-020 | 2026-11-03 | Trade grain and key
Taker fills only; composite unique key (tx hash, token, wallet, side, size, price, timestamp). **Reason:** 0 collisions in 101,965 trades; summed shares match Gamma volume exactly.

### D-021 | 2026-11-04 | List Gamma events by kickoff, not closed state
Ingest lists `closed=any` events and keeps games whose kickoff has passed.
**Reason:** The first 2026 capture used `closed=true` and missed SEA at DEN (10/16): the game was over but its Gamma event was still open. Its prop events were closed.

### D-022 | 2026-11-04 | 2024 matching rules; 2024 is in scope
Match Gamma games to NFLverse on the unordered team pair plus kickoff within 48 hours. Map Polymarket codes LAR, WSH, LAS to NFLverse LA, WAS, LV. Never take home/away or kickoff from Gamma.
**Reason:** 2024 matching review (`pipeline/checks/gamma_match.py`): 285 of 285 2024 games now match (was 215); the other 48 Gamma events are preseason. Weeks 1 to 4 of 2024 (62 games) have home and away reversed on Gamma, in both `teams[].ordering` and the slug. 17 2024 kickoffs differ from NFLverse by 3 to 20 hours (week 18 placeholder times, flexed games), which confirms D-004 and D-014. 2025: 285 of 285, no reversals. 2026: all 121 played games.

### D-023 | 2026-11-04 | Local bronze is the working copy; S3 is synced after each pull
Keep local bronze as the ingestion working copy. After every ingest run, upload new files with `aws s3 sync data/bronze/Bronze s3://nfl-polymarket-2026/Bronze --profile nfl-project --exclude ".DS_Store"` (never `--delete`).
**Reason:** The resume logic in `trades` and `prices_history` and both checks read the local ingestion working area. After ingestion completes, Bronze syncs that data to S3, and Silver reads it directly from S3. First upload 2026-11-04: 7,726 files, 3.32 GB, dry-run sync shows nothing left. The 5 other objects under `Bronze/` (4 empty console folder markers and the 39.5 MB notebook test file at `Bronze/polymarket/`) are not ours to delete (the IAM policy has no delete) and are ignored.

### D-024 | 2026-11-04 | Team seed files; run_id is VARCHAR(64)
`team` comes from a hand-written seed (`config/seeds/teams.csv`, 32 teams). `team_alias` is built from it (code, Polymarket abbreviation, full name, nickname) plus `config/seeds/team_aliases_extra.csv` for odd labels. `pipeline_run.run_id` and every `run_id` FK are `VARCHAR(64)`, not `CHAR(36)`.
**Reason:** NFLverse `games.csv` has no team names or divisions, and they almost never change. Gamma outcome labels include trailing spaces, short names (Bucs, Jags), a misspelling (Sehawks), and codes (LAR); every one seen in 2024 to 2026 bronze now maps. Run IDs from `new_run_id()` are readable strings of about 45 characters, already used in bronze paths and logs.
**Watch:** the alias `no` maps to the Saints. The Gamma loader must drop Yes/No and Over/Under markets before looking up outcome labels.

### D-025 | 2026-11-17 | A tie is a loss for both sides
For tied games, `is_winner` is FALSE for both outcome tokens (silver and gold), and calibration and Brier scores count both teams as not winning. Replaces the earlier plan (data model doc) to store NULL.
**Reason:** the question is "when a team is priced at p%, does it win p% of the time?" A team that ties did not win. Anyone who bought either side as the winner did not get a full payout.
**Watch:** Polymarket settles a tie at 0.5 / 0.5, so a holder gets half back, not zero. `settlement_price` keeps the 0.5, so a payout-based analysis is still possible. Affects 2 games in scope (1 in 2025, 1 in 2026). `dim_game.winner_team_key` stays NULL for ties because neither team won.

### D-026 | 2026-11-17 | Use source IDs, not gold surrogate keys, outside MySQL
Anything that reads gold from outside MySQL (Neo4j export, dashboard links or caches) identifies rows by `game_id`, `token_id`, `proxy_wallet`, and `team_code`, not by `game_key`, `outcome_key`, `wallet_key`, or `team_key`.
**Reason:** gold is truncated and rebuilt on every run, so AUTO_INCREMENT keys can change between builds. They stay consistent inside one build, so joins within gold are unaffected.

### D-027 | 2026-11-17 | Neo4j wallet graph: 2026 REG, rebuilt from gold, no wallet-to-wallet edges
Neo4j AuraDB Free holds a read-only projection of gold for 2026 REG: `Trader`, `Market`, `Game`, `Week`, `Team` nodes and one `TRADED` relationship per wallet and market with 29 stored sums, counts, and timestamps (pre and post kickoff). Loaded only through `pipeline/graph/extract.py` (validated manifest) and `pipeline/graph/load_neo4j.py` (MERGE + overwrite, `load_id`, cleanup after checks pass). Ratios are computed in queries, not stored. Wallet-to-wallet pairs are computed at query time, not stored.
**Reason:** about 21K nodes and 101K relationships fit AuraDB Free (200K / 400K); all seasons would exceed the relationship limit. Materialized pairs would be 10M to 43M. Gold stays authoritative, so the graph can be dropped and rebuilt. Design: `docs/data_model/graph.md`.
**Watch:** taker fills only, so shared markets do not mean two wallets traded with each other, and net traded shares are not holdings. AuraDB Free pauses after about 3 days without writes.

### D-028 | 2026-11-18 | Phase C participation similarity: design, nulls, and metric set
Participation similarity is computed in Python from a wallet x market incidence read from gold (`sql/analytics/similarity/q10_wallet_market.sql`, Phase B Q0 scope), separately for `pre` and `all`, cohort to cohort only (`all`: 3+ markets, 7,367 wallets; `pre`: 3+ pregame markets, 3,869). Metrics: top-k mean Jaccard (primary, `k = 5`), max Jaccard, neighbour count (`J >= 0.5` and 3+ shared markets), identical-set count, co-participation counts as diagnostics, and lift, mid-rank empirical percentile, and upper-tail empirical p-value against two degree-preserving nulls. The **week-stratified** fixed-margins null (curveball within each week) is primary; the global fixed-margins null is secondary; `R = 200` draws with explicit mixing and Monte Carlo tolerances. **Adamic-Adar is not computed.** Outputs go to a separate dataset (`data/local/similarity/<run_id>/`), never into `wallet_features.parquet`, MySQL, or Neo4j; no wallet pair is persisted. Similarity stays out of both clustering experiments (set `G`). Neo4j serves single-wallet queries, including one (C1v) that reproduces every Python metric for cross-engine validation. The SQL vs Cypher benchmark makes no Gold schema change: `all` is like-for-like on `agg_wallet_game`; `pre` is reported as a different storage grain. Similarity runs record `git_commit` and `git_dirty`; a gold run needs a clean tree unless `--allow-dirty` is recorded. Phase A and B artifacts are unchanged. Design: `docs/analytics/similarity.md`.
**Reason:** an exploratory sandbox pass (one null draw, not a result) suggested that most similarity beyond a global null is explained by wallets being active in the same weeks, so a null without week stratification would overstate excess similarity. In the same pass, popularity-weighted Jaccard had Spearman 0.998 with plain Jaccard (market sizes vary only about 1.5x on the log scale) and raw Adamic-Adar tracked wallet breadth (0.99), so Adamic-Adar added no distinct information. `R = 200` replaces the catalog's 20 shuffles, which were too few for per-wallet estimates.
**Watch:** similarity is co-participation, not coordination, shared intent, or the same actor. Per-wallet p-values are descriptive only: the smallest attainable p with `R = 200` is about 0.005, far above any multiple-testing threshold for 7,367 wallets, so no wallet is labelled significant; inference is at the population level. Null-rigid wallets (active in every market of a week) still have variable lift because other wallets move. Residual similarity under the week-stratified null may reflect team affinity or kickoff-slot habits, which the nulls do not model.

### D-029 | 2026-11-19 | Null-model criteria amendments A1 and A2 (approved 2026-11-19)
**A1:** the mixing comparison uses a Bonferroni z across the SE-based statistics of one comparison (z = 2.73 for 8 statistics) instead of 2 SE per statistic; perturbation keeps its absolute 0.005 tolerance. **A2:** R = 400 null draws instead of 200. Adopted as defaults in `pipeline/similarity/params.py` (`draws = 400`, `mixing_rule = "bonferroni"`); runs with other criteria are marked `provisional` and the analysis loader refuses them. The D-028 rule remains selectable so the original failure can be reproduced.
**Reason:** the first full run under D-028 (`trader_similarity_20261118T200901Z_1a6a44`) failed 5 of 123 checks. N1 mixing: the per-statistic 2-SE rule fails a well-mixed chain about 30% of the time by chance; the failing statistic was the small, overdispersed identical-wallet count while mean top-k agreed to 0.0002. Per-wallet MC SE (95th percentile 0.0051 to 0.0059 vs 0.005): R too small. With A1 + A2 the run passes 123 of 123 (`..._201653Z_1cc091`). Default run after adoption: `..._201507Z_2d54bd`, validated 123 of 123. Seed robustness (pre-specified criteria R1 to R8): 26 of 26 pass against seed 20261119; a pilot-only run with seed 20261120 chose the same multipliers. Details: `docs/analytics/similarity.md` 4.4 and 4.5.
**Watch:** A1 changes a test threshold after seeing data, so it is disclosed as a post hoc amendment. The primary null (N2) passes the original mixing rule at c = 10; only the secondary null (N1) needs A1. Fully N2-rigid wallets (every market in a fully occupied week; 4 in `all`, 2 in `pre`) have N2 lift exactly 1 by construction (refines correction 2). The Bonferroni z is rounded to 6 decimals because `NormalDist.inv_cdf` differed in its last bit between macOS / Python 3.13 and Linux / Python 3.10, which broke exact summary identity (I3) without changing any result (`similarity.md` 14.1).

### D-030 | 2026-11-20 | Package 2: Phase D scope, odd/even week extract, approved input sets and preprocessing (final)
Package 2 covers Phase D (feature validation) plus notebooks `00_eda` and `01_pca`, based on the existing Gold run `trader_features_20261118T064513Z_7f2ab8`. The feature extract gains `--week-step` (for example `--week-min 1 --week-max 9 --week-step 2` for odd weeks): one `MOD(g.week - week_min, week_step) = 0` line is added to Q0 at query time only when the step is above 1, so the Q0 file, default SQL text, default manifests, and Phase C are unchanged. V10 cut-offs stay 0.5 (report) and 0.7 (propose a move to `A`); V6 stays 0.9. Settings for Phase D and the notebooks live in `config/trader_analysis.yaml`.
**Reason:** approved 2026-11-20 (Q1 to Q4). The catalog's drift test (5.2) needs an odd/even split, which a contiguous week range cannot express.
**Approved 2026-11-20 and validated on Gold:** experiment A = 43 inputs, experiment B = 34 inputs (`docs/analytics/feature_validation.md` section 8), `pre_sell_vwap` excluded from both, robust scaler fitted on defined values before imputation, quantile range 5 to 95. Recorded in `config/trader_analysis.yaml` (`experiments.status: approved`) only; the Phase B registry `set` values are not changed (no permanent move of `max_game_share` or `max_trade_share` to `A`).
**Gold validation:** split runs `trader_features_20261119T232855Z_24de7a` (weeks 1 to 5), `..._232927Z_d16587` (6 to 9), `..._233012Z_875a63` (odd), `..._233038Z_c17074` (even), 67 of 67 checks each, pinned in the config; Phase D on Gold only; 194 of 194 tests. Against the provisional local results: NULL rates, V6, and V10 files byte-identical; V5 identical to the displayed precision (largest difference 0.0001 in one rho; cause: one-binary-digit differences in tied values, verified by rounding; `feature_validation.md` section 7).
**Watch:** in stepped runs, retention features count weeks on the stepped grid. Rank statistics are tie-sensitive at the 3rd to 4th decimal (up to 0.0014 in V5 rho, 0.0005 in V6); no decision depends on it. A rounding-before-ranking fix is proposed for a later package, not applied.

### D-031 | 2026-11-20 | Package 3: persona discovery notebooks 02 to 07, pre-specified stability criteria
Package 3 builds `02_kmeans`, `03_hdbscan`, `04_random_forest`, `05_permutation_importance`, `06_shap`, and `07_decision_tree`, with library code `pipeline/features/clustering.py` and `surrogate.py` and settings in `config/trader_analysis.yaml` `clustering`. Both experiments (A 43, B 34) and both representations (scaled features; PCA components to 80% variance) run in 02 and 03; the experiment lists, preprocessing, and the Phase B registry are unchanged (Q7). Stability uses 30 subsamples of 80% without replacement with the whole chain refitted. Criteria fixed before analysis (Q6; `persona_discovery.md` 3): solution median ARI >= 0.80 (Steinley 2004), smallest k-means cluster >= 1% of the cohort, at least two HDBSCAN clusters; per cluster, mean Jaccard >= 0.75 stable and 0.60 to 0.75 indicative (Hennig 2007), cross-method and sensitivity matches at Jaccard >= 0.50. A cluster is `stable` only if it is resampling-stable and matched by the other method; the sensitivity cohort is reported, not gating (Q5). Candidates proposed by a fixed rule are provisional; the labels explained by 04 to 07 are chosen in the config (`clustering.interpretation`, `auto` or an explicit candidate). New dependencies `scikit-learn>=1.5.2` and `shap>=0.48` (first releases with Python 3.13 wheels; Q3). The tie-rounding fix stays deferred (Q4).
**Reason:** approved 2026-11-20 (Q1 to Q7): proceed without waiting for the `00_eda` / `01_pca` review, all six notebooks in one package, criteria set before results so thresholds cannot be tuned to outcomes.
**Watch:** surrogates (04 to 07) explain the chosen labels; high accuracy is expected and does not validate clusters. C2 restricts the comparison to wallets HDBSCAN assigns to a cluster, so with a large noise share it can match a large k-means cluster through a small dense core; `coverage` is reported next to it and should be read together (`persona_discovery.md` 9). No persona names, no final assignments; `08_graph_communities`, community comparison (7.4), Package 4, and Streamlit are out of scope.
**Closure (2026-11-20):** approved after independent validation on Python 3.13 (226 of 226 tests; one non-blocking HDBSCAN `FutureWarning`). The C2 coverage question and the final cluster selection are deferred to the research review.

### D-032 | 2026-11-20 | Package 4: co-participation communities (08) and comparison with behavioural clusters (09)
Package 4 builds `08_graph_communities` and `09_community_comparison`, with library code `pipeline/similarity/communities.py` and `community_compare.py`, an incidence snapshot CLI (`snapshot.py`, P4.0), a timing pilot and benchmark CLI (`community_pilot.py`), and settings in `config/trader_analysis.yaml` `communities`. Graph (Q1): per window, cohort wallets (3+ markets) joined when they share at least 3 markets, weight Jaccard, built from `X @ X.T` in row blocks and held in memory only. Detection (Q2, Q9): igraph Leiden, modularity, resolution 1, until no improvement; Louvain cross-check from the same package; no Neo4j GDS. Significance (Q3): the identical procedure on N2 (primary) and N1 null graphs from `pipeline/similarity/nulls.py`, reusing the Phase C base seed and multipliers (null draw r = Phase C draw r); R = 50 per null and window, fixed from the timing pilot (`community_pilot_20261120T010345Z_5fa532`, projected 8.0 of 60 min) before any observed-vs-null comparison; p = (1 + #{Q_null >= Q_obs}) / (R + 1). Stability: 20 Leiden seeds (pairwise ARI, per-community seed Jaccard) and odd / even week halves (Q4), reported separately. Criteria fixed before analysis (Q5; `communities.md` 4): P1 observed modularity above every N2 draw; P2 median pairwise seed ARI >= 0.80; communities below 1% of the cohort are `small` (kept in outputs); seed Jaccard >= 0.75 stable, 0.60 to 0.75 indicative; half match at 0.50 reported, not gating. 09 compares communities with the configured behavioural labels for experiments A and B on the population intersection (ARI, NMI, contingency, 200-permutation baseline; noise and isolated wallets excluded or kept as a label), descriptive only. Outputs are local per-wallet labels and tables only (Q7); no wallet pair is stored. Gold snapshot authoritative, local for development (Q8). New dependency `igraph>=0.11.8,<2`.
**Reason:** approved 2026-11-20 (Q1 to Q9) as the final trader intelligence development package, with methodological safeguards on efficiency (blocked projection, one graph in memory at a time, recorded run time and memory), statistical integrity (R fixed before significance, finite-simulation p-values, identical procedures, "insufficient evidence" wording), community quality (sizes, isolated wallets, components, coverage, small communities kept, seed and temporal stability separate, resolution limit stated), and independence (no behavioural input to detection, no solution chosen by agreement).
**Watch:** a failure of P1 is insufficient evidence against N2, not proof that timing explains all structure; structure beyond N2 may still reflect team affinity or kickoff slot. Modularity has a resolution limit, so large communities may merge smaller groups. Activity and timing can drive both partitions, so agreement in 09 does not establish coordination, shared intent, or common ownership. Behavioural labels are provisional until the research review sets `clustering.interpretation`. Implementation choices within the approved design (P2 ARI on non-isolated wallets, P1 on the reference seed, half cohorts of 3+ markets within the half, `half_matched` as full-vs-half with odd vs even reported separately, pilot rule 50 / 20 / 60 min) are listed in `communities.md` 4. Null comparisons are worded as statistical significance under the specified null model, never as certainty. No community or persona is named.
**Closure (2026-11-20):** approved after independent validation on Python 3.13: 266 of 266 tests; Gold incidence snapshot 10 of 10 checks with an exact Phase C hash match; local pilot `community_pilot_20261120T033153Z_43b9a8` confirmed R = 50 (projected 7.1 min, peak 1,369.8 MB). All implementation choices approved. Full local notebook execution and interpretation are deferred to the research session.

## Open (decide when we reach that phase)

| ID | Question | Phase | Starting point |
|---|---|---|---|
| O-1 | Final data model structure | 2 | Silver proposed in D-012; gold after silver loads |
| O-2 | Keys: source IDs vs. surrogate keys | 2 | Resolved by D-013 |
| O-3 | Which optimization to prove for Milestone 3 | 6 | Index on the trades fact table, if Phase 1 shows enough trade volume |
| O-4 | Which checkpoints to use for question 2 | 1 | Resolved by D-017 |
| O-5 | Work split across the team | After Phase 1 | Jaysen does initial setup |
