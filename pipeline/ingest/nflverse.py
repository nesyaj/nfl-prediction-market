"""Download the NFLverse schedule (games.csv) to bronze, unchanged.

NFLverse is the source of truth for games, weeks, game type, and scores (D-004).
The file covers every season in one CSV, so it is stored under season=all.

Outputs (one run):
  Bronze/nflverse/schedules/season=all/dt=<date>/run_id=<id>/games.csv       exact bytes as downloaded
  Bronze/nflverse/schedules/season=all/dt=<date>/run_id=<id>/_metadata.json  source, time, size, sha256, row counts

Run from the repo root:
  python -m pipeline.ingest.nflverse
"""

import csv
import hashlib
import io
import json
from collections import Counter

from pipeline.common.http_client import HttpClient
from pipeline.common.run_context import get_logger, new_run_id, utc_now, utc_now_iso
from pipeline.common.settings import REPO_ROOT, load_settings
from pipeline.ingest.storage import BronzeStorage, bronze_key

LOCAL_DIR = REPO_ROOT / "data" / "local"
REQUIRED_COLUMNS = ["game_id", "season", "game_type", "week", "gameday", "gametime",
                    "away_team", "home_team", "away_score", "home_score"]


def profile_csv(data):
    """Basic facts about the file, used for the metadata sidecar and a sanity check."""
    rows = list(csv.DictReader(io.StringIO(data.decode("utf-8"))))
    columns = list(rows[0].keys()) if rows else []
    return {
        "rows": len(rows),
        "columns": columns,
        "missing_required_columns": [c for c in REQUIRED_COLUMNS if c not in columns],
        "rows_by_season": dict(sorted(Counter(r.get("season") for r in rows).items())),
        "duplicate_game_ids": len(rows) - len({r.get("game_id") for r in rows}),
    }


def main():
    settings = load_settings()
    http_cfg = settings["http"]
    url = settings["sources"]["nflverse_schedules"]["url"]
    run_id = new_run_id("nflverse_schedules")
    dt = utc_now().strftime("%Y-%m-%d")
    log = get_logger(run_id, LOCAL_DIR / "logs")
    http = HttpClient(http_cfg["max_requests_per_second"], http_cfg["timeout_seconds"], http_cfg["max_retries"], log)
    storage = BronzeStorage()
    log.info(f"Run started. Bronze storage: {storage.describe()}")

    resp = http.get(url)
    if resp is None or resp.status_code != 200:
        raise RuntimeError(f"Download failed: {resp.status_code if resp is not None else 'network error'}")
    data = resp.content
    profile = profile_csv(data)
    if profile["missing_required_columns"]:
        raise RuntimeError(f"NFLverse file is missing columns: {profile['missing_required_columns']}")

    prefix = ("Bronze", "nflverse", "schedules", "all", dt, f"run_id={run_id}")
    csv_key = storage.write_bytes(bronze_key(*prefix, "games.csv"), data, content_type="text/csv")
    metadata = {
        "run_id": run_id,
        "source": "nflverse",
        "endpoint": "schedules/games.csv",
        "url": url,
        "final_url": resp.url,  # GitHub release downloads redirect
        "http_status": resp.status_code,
        "extracted_at_utc": utc_now_iso(),
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "file_key": csv_key,
        **{k: v for k, v in profile.items() if k != "columns"},
        "columns": profile["columns"],
    }
    storage.write_json(bronze_key(*prefix, "_metadata.json"), metadata)

    seasons = {s: n for s, n in profile["rows_by_season"].items() if s in {"2024", "2025", "2026"}}
    log.info(f"Saved {len(data):,} bytes, {profile['rows']:,} games, seasons in scope: {json.dumps(seasons)}")
    if profile["duplicate_game_ids"]:
        log.warning(f"{profile['duplicate_game_ids']} duplicate game_id rows (silver will reject them)")
    log.info(f"Done. File: {csv_key}")


if __name__ == "__main__":
    main()
