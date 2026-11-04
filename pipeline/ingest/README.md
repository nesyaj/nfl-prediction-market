# ingest

One module per source. Pulls from the API or file and writes raw (bronze) files. No cleaning here.

| Module | Source | Status |
|---|---|---|
| `prices_fine_2026.py` | Polymarket `/v2/prices-history`, 5-min and 30-min, finished 2026 games (D-019) | Built, tested offline. **Run this week** |
| gamma, trades, nflverse, 12-hour prices | | Next |

## prices_fine_2026

**Why now:** 5-min history expires about 60 days after a game; week 1 (about Sept 10) hits that around Nov 9.

**What it does:** lists closed events in the `nfl-2026` Gamma series, keeps finished regular-season games (kickoff on or after Sept 1, at least 6 hours ago), and for both outcome tokens of each moneyline market pulls price history at `bucket_seconds=300` and `1800` in 14-day windows (the API caps explicit windows at 15 days). Oldest games first. Each window starts at the later of market open or a lookback limit (75 days for 5-min, 105 for 30-min, a little past the expiry floors), so we do not spend requests on data that is already gone.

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

### What to check after the run

The summary at the end of the log. For each bucket:

- `error_windows` should be 0. If not, rerun for those games with `--slugs <slug> ...` (a new run_id, nothing is overwritten).
- `oldest_kickoff_with_data` for bucket 300 shows how much of the season still had 5-min data. If week 1 is missing, it had already expired.
- `empty_windows` is normal for windows before a market had trading or before the retention floor.
