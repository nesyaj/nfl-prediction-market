# Coordinates every Ingest script in the required order.

import argparse
import subprocess
import sys

from pipeline.common.settings import load_settings


def ingest_commands(seasons):
    """Return the existing ingest modules in the order they must run."""
    season_values = [str(season) for season in seasons]
    commands = [
        [sys.executable, "-m", "pipeline.ingest.nflverse"],
        [sys.executable, "-m", "pipeline.ingest.gamma_events", "--season", *season_values],
    ]
    for season in season_values:
        commands.append(
            [sys.executable, "-m", "pipeline.ingest.trades", "--season", season]
        )
    for season in season_values:
        commands.append(
            [sys.executable, "-m", "pipeline.ingest.prices_history", "--season", season]
        )
    if "2026" in season_values:
        commands.append([sys.executable, "-m", "pipeline.ingest.prices_fine_2026"])
    return commands


def run_all(seasons):
    """Run every existing ingest module and stop if one fails."""
    commands = ingest_commands(seasons)
    for index, command in enumerate(commands, start=1):
        print(f"Ingest step {index}/{len(commands)}: {' '.join(command[2:])}", flush=True)
        subprocess.run(command, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--season",
        type=int,
        nargs="+",
        help="default: seasons in config/settings.yaml",
    )
    args = parser.parse_args()
    seasons = args.season or load_settings()["seasons"]
    run_all(seasons)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
