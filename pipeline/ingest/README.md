# ingest

One module per source. Pulls from the API or file and writes raw (bronze) files. No cleaning here.

| Module | Source | Status |
|---|---|---|
| `prices_fine_2026.py` | Polymarket `/v2/prices-history`, 5-min and 30-min, finished 2026 games (D-019) | Ran 2026-11-04 (120 games) |
| `nflverse.py` | NFLverse `games.csv` schedule, all seasons | Ran 2026-11-04 |
| `gamma_events.py` | Gamma `/events/keyset`, every NFL event for a season | Built, tested offline |
| trades, 12-hour prices | | Next |

## gamma_events

Saves every Gamma NFL event for a season (games, props, futures, all embedded markets) as raw pages. Silver keeps only game moneyline markets.

- Finds events through the `nfl-<season>` series. If a season has no series (possibly 2024), it falls back to `tag_slug=nfl` with start dates Aug 1 to Mar 1, the method EDA 02 used. The manifest records which one ran.
- Lists open and closed events (D-021).
- Moneyline detection: `sportsMarketType == "moneyline"`; for older markets without that field, the market whose slug equals the event slug and has two outcomes. Home/away from `teams[].ordering`, or from the slug (away first) if `teams` is missing.
- Output: `data/bronze/Bronze/polymarket_gamma/events_keyset/season=<YYYY>/dt=<date>/run_id=<id>/events_p<NNN>.json` plus `_manifest.json` (method, pages, event and game counts)

```bash
python -m pipeline.ingest.gamma_events --season 2025
python -m pipeline.checks.gamma_match --season 2025
```

The trades ingest reads the latest run's pages to get the list of markets.

Related check (not ingest): `python -m pipeline.checks.coverage_2026` compares the price capture with the NFLverse schedule. See `pipeline/checks/README.md`.

## nflverse

Downloads `games.csv` (every season in one file) and saves the exact bytes to bronze, plus a `_metadata.json` sidecar with the download time, final URL, size, sha256, row counts by season, and duplicate `game_id` count. Fails if a required column is missing.

- Output: `data/bronze/Bronze/nflverse/schedules/season=all/dt=<date>/run_id=<id>/games.csv`
- Run: `python -m pipeline.ingest.nflverse` (one request, a few seconds)

NFLverse updates this file during the season (scores, times), so rerun it before each silver load. Each run is a new folder; nothing is overwritten.

## prices_fine_2026

**Why now:** 5-min history expires about 60 days after a game; week 1 (about Sept 10) hits that around Nov 9.

**What it does:** lists events in the `nfl-2026` Gamma series (open and closed, since a finished game can stay open on Gamma for days), keeps finished regular-season games (kickoff on or after Sept 1, at least 6 hours ago), and for both outcome tokens of each moneyline market pulls price history at `bucket_seconds=300` and `1800` in 14-day windows (the API caps explicit windows at 15 days). Oldest games first. Each window starts at the later of market open or a lookback limit (75 days for 5-min, 105 for 30-min, a little past the expiry floors), so we do not spend requests on data that is already gone.

**Outputs:**

- Bronze pages: `data/bronze/Bronze/polymarket_data/prices_history/season=2026/dt=<date>/run_id=<id>/<slug>/<token>_b<bucket>_w<window>_p<page>.json`
- Gamma series and event pages used to pick the games: `.../polymarket_gamma/series/...` and `.../events_keyset/...`
- Manifest with a summary: `.../run_id=<id>/_manifest.json`, plus a progress copy in `data/local/manifests/<run_id>.jsonl` (written as it goes)
- Log: `data/local/logs/<run_id>.log`

**Expected size:** about 125 games, roughly 1,500 to 2,000 requests, under 10 minutes at 5 requests per second. A few hundred MB at most.

### How to run (local Mac)

```bash
cd nfl-prediction-market
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m pytest tests -q                                  # offline test, should say 3 passed
python -m pipeline.ingest.prices_fine_2026 --dry-run       # lists games, pulls nothing
python -m pipeline.ingest.prices_fine_2026 --limit-games 2 # small real test
python -m pipeline.ingest.prices_fine_2026                 # full capture
```

### How to run (Colab)

```python
!git clone https://github.com/nesyaj/nfl-prediction-market.git
%cd nfl-prediction-market
!pip install -q -r requirements.txt
!python -m pipeline.ingest.prices_fine_2026
!zip -qr bronze_prices_fine_2026.zip data/bronze data/local
from google.colab import files; files.download("bronze_prices_fine_2026.zip")
```

Colab storage is temporary, so download the zip (or set `BRONZE_STORAGE=s3` once AWS keys exist).

### Run log

| Date (UTC) | run_id | Games | Requests | 5-min points | 30-min points | Errors | Notes |
|---|---|---|---|---|---|---|---|
| 2026-11-04 | `prices_fine_2026_20261104T002813Z_711ede` | 120 (09-10 to 11-03) | 1,359 | 1,844,986 | 438,266 | 0 | All 240 tokens have data at both grains, including week 1. About 5 minutes. A 2-game test run (`..._002751Z_43c0f7`) also exists; silver dedupes on (token, bucket, timestamp) |
| 2026-11-04 | `--slugs nfl-sea-den-2026-10-16` recapture | 1 | | | | 0 | Missed by the first run (event still open on Gamma, D-021). Coverage check now 121 of 121 |

### What to check after the run

The summary at the end of the log. For each bucket:

- `error_windows` should be 0. If not, rerun for those games with `--slugs <slug> ...` (a new run_id, nothing is overwritten).
- `oldest_kickoff_with_data` for bucket 300 shows how much of the season still had 5-min data. If week 1 is missing, it had already expired.
- `empty_windows` is normal for windows before a market had trading or before the retention floor.
