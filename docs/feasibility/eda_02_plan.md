# EDA 02 plan: API checks (run locally)

Status: plan v2, 2026-11-02, revised after reading the official API docs bundle (`polymarket-api-docs copy/`, retrieved 2026-11-03 UTC). Supersedes the check list in `README.md` in this folder.

## What the docs settle before any API call

### Price history (Data API `/v2/prices-history`, doc 02 and 03)

| Fact | Source | Consequence |
|---|---|---|
| A point's price was observed within `[timestamp, timestamp + resolution_seconds)`. `timestamp` is the bucket start; `resolution_seconds = 0` is an exact tick | doc 02, `PricePoint` | Matches our `price_observation` design (`window_seconds`). Which statistic (last, mid) is deliberately not documented |
| **Retention is graded.** 1-min kept at least 7 days, 5-min at least 60, 30-min at least 90. 12-hour is permanent. 3-hour is permanent **only from July 2026 onward** | doc 03 | **2025 season games only have 12-hour price data.** The 5-game pilot's point counts match 12-hour spacing exactly (about 11 points for a 5-day market, 29 for a 14-day one). The price endpoint cannot support 24h or 1h checkpoints for 2025 |
| A pinned `bucket_seconds` over an expired range returns sparse or empty data, and `resolution_seconds` echoes the requested grid, not the true density | doc 03 | Count rows to measure density. Do not trust `resolution_seconds` alone |
| A resolved market ends with one settlement point (payout 0, 1, or fractional) at `resolution_seconds = 0` | doc 02 | Explains the pilot's "zero-width 0/1 ticks". Always exclude from checkpoints |
| Explicit `start`/`end` windows cap at 15 days; `start`/`end` cannot be `0` | doc 02 | Markets trade 3 to 15 days, so one window per token usually works |

### Trades (Data API `/v2/trades`, doc 01)

| Fact | Consequence |
|---|---|
| Row = one fill from one wallet's perspective. `taker_only` defaults to `true` (each fill once, taker side); `false` adds maker rows | Silver `trade` grain: one taker fill. `side` = that wallet's BUY/SELL |
| `size` is shares; `price` is USDC per share; `timestamp` is block time (epoch seconds) | Notional = size x price in USDC |
| **No trade ID in the response** (the keyset `sequence_id` lives only inside the cursor) | Uniqueness must be a composite key. Collision test in C is required |
| `filter_amount` defaults to 0.01 shares and 0 means the same | Fills under 0.01 shares are never returned. Volume reconciliation will run slightly low |
| `condition` filter serves a **fixed three-year window** and ignores `start`/`end` | Each market is walked in full; no time slicing. Trades before about Nov 2023 are unavailable |
| `limit` max 1,000 per page; rate limit 300 requests per 10 s | A market with N trades costs about N / 1,000 requests |
| Rows include `name`, `bio`, `profile_image` | PII; excluded from silver (already in model) |

### Other routes

| Route | Use |
|---|---|
| `/v2/resolutions?condition=` (up to 20) | Authoritative settlement: `resolved_at`, per-outcome `payouts`, `was_disputed`, reporter. Cross-check Gamma in A |
| `/v2/tokens?condition=` (up to 10) | Token to outcome slot, label, `final_price`, `resolved`. Cross-check token mapping in A |
| `/v2/positions` | `CLOSED` means the wallet exited, not that the market resolved. Not a resolved-market filter. D-015 stands |
| `/v2/status` | Data freshness (serving lag). Useful for observability later |
| Gamma `/events/keyset` | Filters include `series_id`, `tag_slug`, `start_time_min/max`, `closed`. `offset` is rejected; use `after_cursor` |
| CLOB `/prices-history` | `{history: [{t, p}]}`, no window width, `p` undefined. Low priority (one retention probe only) |
| CLOB `/data/trades` | Authenticated, own trades only. Not usable |

## Biggest implication: trades become the price source for checkpoints

For any game played before July 2026, the only fine-grained price signal is the trade feed (second-level timestamps, three-year window). So:

- **Checkpoint prices for 2025 come from trades:** the last trade price at or before T (and, as a robustness check, volume-weighted price over the 15 or 60 minutes before T).
- **The price endpoint is still loaded** (12-hour path for charts, plus a cross-check).
- **Trades move from "Q3/Q4 only" to core for Q1 and Q2.** The trade backfill is now on the critical path.

## Time-sensitive: 2026 season fine-grained prices

2026 games played so far still have 5-min (at least 60 days) and 30-min (at least 90 days) data. Week 1 (about Sept 10, 2026) reaches the 60-day floor around Nov 9. **If we want 5-minute prices for 2026 games, pull them this week.** After that, 30-min until about early December, then 3-hour permanently. Decision for the team meeting: capture now (cheap, about 2 requests per token) or accept 3-hour data for 2026.

## API versions and logging

Data API v1 retired 2026-11-02; all Data API calls use v2. Every saved response records base URL, endpoint, params, cursor, HTTP status, `x-trace-id`, and `extracted_at_utc`. Retry on 429/503 using `Retry-After`.

Old notebooks: the price pilot and trades notebooks already use v2 correctly. Gamma notebooks using `/events` with `offset` move to `/events/keyset`.

## Definitions

- **NFL denominator:** every NFLverse game with `season = 2025`, including postseason games played in January and February 2026. Expected 285 (272 regular, 13 postseason). Counted, not assumed.
- **Polymarket cohort:** every Gamma event in series `nfl-2025` with exactly one moneyline market. The 2026-10-28 export has 285.
- Coverage is reported as Polymarket cohort matched / NFL denominator.

## Section 0. Contract probe

One call each to `/v2/trades`, `/v2/prices-history`, `/v2/resolutions`, `/v2/tokens`, `/v2/status`, Gamma `/events/keyset`, CLOB `/prices-history`. Save raw, print envelope keys and row fields, and assert the documented required fields are present.

## A. NFLverse join and settlement

**Game match rule.** Candidates are NFLverse games where (1) season equals the Polymarket series season, (2) `home_team` equals the uppercased `event.teams[].abbreviation` with `ordering = home`, and away likewise, (3) `|game.kickoff_utc - market.gameStartTime| <= 48 hours`. One candidate = `matched`, zero = `unmatched`, more than one = `ambiguous`; each group reported with rows listed. Report the kickoff-difference distribution; list any over 15 minutes. Slug date and `eventWeek` are not used (EDA 01 G6, G9).

**Token to team rule.** Each outcome label matches exactly one of the event's two teams (alias, full name, abbreviation, or `team_alias` exception), and the two tokens map to two different teams. Cross-check slot and label with `/v2/tokens`.

**Settlement comparison** (Gamma `outcomePrices`, `/v2/resolutions` payouts, NFLverse scores):

| Category | Rule |
|---|---|
| agree | Resolved, payouts 1/0, winner's team is the NFLverse winner |
| disagree | Resolved, payouts 1/0, winner differs |
| tie | NFLverse scores equal; expect 0.5/0.5 |
| unresolved | Not resolved per `/v2/resolutions` |
| other | Disputed, voided, fractional, or anything else |

Also record whether Gamma `closedTime` matches `/v2/resolutions.resolved_at`, and what NFLverse `home_moneyline`/`away_moneyline` represent (data dictionary).

## B. Price history

**Cohort:** 10 games (5 pilot, 2 high-volume, 2 low-volume, 1 playoff), both tokens.

- **B1, confirm 2025 grain:** `interval=max` with `bucket_seconds` omitted, then pinned 10800. Report row counts, spacing, and `resolution_seconds`. Expected: 12-hour.
- **B2, trade-derived checkpoints (uses C data):** for each token and T in {48h, 24h, 12h, 6h, 3h, 1h, 15m} before `game.kickoff_utc`: last trade at or before T, its **age** (T minus trade time), and trade count in the prior 60 minutes. Report the share of tokens with age at most 15 and at most 60 minutes. Diagnostic: home price + away price near 1.
- **B3, 2026 fine-grain check:** 3 games already played in 2026, `bucket_seconds=300` and `1800` over the pregame window. Confirms the capture-now option.
- **B4, CLOB probe:** one 2025 token at `fidelity=1` and `60`. Expected to show the same retention limits. Recorded, not used for decisions unless it surprises.

**Decision rule.** Keep a checkpoint if about 90% of tokens have a trade-derived price aged at most 60 minutes.

## C. Trades

**Cohort:** the same 10 games (trades now feed B2), ordered small to large so cost is known before the Super Bowl pull.

**Pull:** `/v2/trades?condition=<id>&limit=1000&taker_only=true`, following the cursor with identical filters. Each pull saves `pull_complete`, `stop_reason` (`cursor_exhausted`, `page_cap`, `http_error`, `rate_limited`, `time_cap`), pages, rows, elapsed seconds, first and last trade time.

**Grain and uniqueness (evidence, not proof):**
- One mid-size game also with `taker_only=false`. Inspect overlapping and extra rows; confirm extra rows are maker legs.
- Candidate key: tx hash + token + wallet + side + size + price + timestamp. Count collisions; inspect colliding rows by hand.
- Fills per transaction hash (distribution).

**Volume at the same grain:** per market, sum of size x price (USDC) vs. Gamma `volumeNum`, noting snapshot times and that sub-0.01-share fills are excluded. Try to establish whether `volumeNum` is one-sided.

**Checks:** null share per field; all prices in [0, 1]; trades before trading open or after close; confirm a busy market returns more than 10,000 rows.

**Season estimate as a range:** trades per $ of volume per game, applied to 2025 total moneyline volume (about $863M), giving low / mid / high rows, requests, hours, and MySQL storage.

## D. Coverage by season

Gamma: list NFL series (`/series`), then events per series via `/events/keyset?series_id=`. Per season:

| Count | Method |
|---|---|
| Events discovered | All |
| Matched to NFLverse (rule A) | All |
| One usable moneyline market | All |
| Trades available (inside the three-year window) | Sample of 5 games |
| Price grain available | Sample of 5 games |

## Output: decision table

| Decision | Result | Evidence |
|---|---|---|
| Checkpoint price source and policy | | B2 |
| Price-history role and grain by season | | B1, B3 |
| Capture 2026 fine-grained prices now? | | B3 |
| Trade grain and uniqueness rule | | C |
| Meaning of `side` | | C |
| Settlement source of truth | | A |
| Game and token matching exceptions | | A |
| Supported seasons | | D |
| Expected ingestion cost (rows, requests, hours, storage) as a range | | C, D |

## Ground rules

- Read-only, at most about 5 requests per second, retries honoring `Retry-After`.
- Raw responses saved under `data/local/eda/` (gitignored), never edited.
- Token IDs as strings. Missing data recorded as missing.
