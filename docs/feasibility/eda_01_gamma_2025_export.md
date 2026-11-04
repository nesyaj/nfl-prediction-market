# EDA 01: 2025 Gamma export (offline)

Date: 2026-11-02. Input: `Outputs/nfl_2025_gamma_all_fields.csv` (285 rows, 171 fields, extracted 2026-10-28). No API calls.

## Findings

| # | Finding | Evidence | Impact on model / pipeline |
|---|---|---|---|
| G1 | All 285 rows are moneyline, closed, `umaResolutionStatus = resolved`, `automaticallyResolved = true` | value counts | Filter is clean for 2025 |
| G2 | **One tie:** GB at DAL, 2025-09-28, 40-40, settled `["0.5","0.5"]` | `outcomePrices` | `is_winner` NULL, `settlement_price` 0.5. Calibration queries must exclude or handle ties explicitly |
| G3 | `closedTime` equals `umaEndDate` for all 285 markets; about 5.4 hours after kickoff (min 4.7, max 20.9) | timestamp compare | Use `closedTime` as settlement time. Drop separate `resolved_at_utc` |
| G4 | `umaResolutionStatuses` (plural) is `["proposed"]` for all rows even though status is `resolved` | value counts | Do not use the plural field |
| G5 | `gameStartTime` equals `event.startTime` for all rows; no nulls | compare | Either is fine as `source_kickoff_utc` |
| G6 | **Slug date is the US Eastern game date for 283 of 285.** 2 week 18 games (SEA at SF, CAR at TB) were flexed to Saturday but slugs still say Sunday | slug vs kickoff in ET | **Do not join to NFLverse on slug date.** Join on season + home team + away team + kickoff within 48 hours |
| G7 | `event.teams[].abbreviation` matches NFLverse codes (lowercase): `la`, `lac`, `lv`, `was`, etc. `ordering` gives away/home for every game, and slug order is always away-home | all 285 events | Map teams by abbreviation, not by label. `team_alias` shrinks to an exception list |
| G8 | Outcome labels equal the team `alias` except 2 markets that use `LAR` for the Rams | label vs alias | Map each outcome label to one of the event's two teams; `LAR` is the only alias exception so far |
| G9 | `eventWeek` is wrong after week 11 (week 13 holds 90 games); playoffs mislabeled | value counts | Confirms D-004: week from NFLverse |
| G10 | `event.score` null for 15 games | null count | Confirms D-004: scores from NFLverse |
| G11 | Trading opens (`acceptingOrdersTimestamp`) 3.1 to 14.5 days before kickoff, median 7.6 | timestamps | Price history per game is about 1 to 2 weeks. Use this as `market.trading_opened_at_utc`. `startDate` is unreliable (Super Bowl `startDate` equals kickoff) |
| G12 | Moneyline volume per market: median $2.2M, max $36.3M (Super Bowl), total about $863M for the season | `volumeNum` | **Trade table could be millions of rows.** Size it in EDA 02 before committing to a full trade backfill |
| G13 | Event `volume` is 1.0x to 3.1x the moneyline `volumeNum` (median 1.2x) | ratio | Event volume includes spreads, props, etc. Use `market.volumeNum` only |
| G14 | Each event embeds 3 to 110 markets (median 28): totals, spreads, props, first-half lines | `event.markets` | Keep in bronze, filter to moneyline in silver (as planned) |

## Open items resolved

- Data model open item 1 (settlement timestamp): use `closedTime` (G3).
- Data model open item 5 (ties): settled 50/50 (G2).

## Still needs the APIs (EDA 02)

Price history granularity and meaning, trade completeness and row counts, trade `side` perspective and dedup key, volume reconciliation, earliest Polymarket NFL season, NFLverse join and moneyline type.
