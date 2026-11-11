#!/usr/bin/env bash
# Download bronze from S3 into data/bronze/Bronze, where the pipeline expects it.
# For teammates who did not run the ingest themselves. Reruns only download new files.
#
#   bash scripts/pull_bronze.sh                      # everything (about 3.3 GB)
#   bash scripts/pull_bronze.sh nflverse             # one subfolder only
#   bash scripts/pull_bronze.sh nflverse --dryrun    # show what would download
#
# List subfolders with: aws s3 ls s3://nfl-polymarket-2026/Bronze/ --profile nfl-project
# Needs the nfl-project AWS profile (docs/aws_setup.md).

set -euo pipefail

BUCKET="s3://nfl-polymarket-2026/Bronze"
PROFILE="nfl-project"

# Run from the repo root no matter where the script is called from
cd "$(dirname "$0")/.."

# Optional first argument: a subfolder under Bronze/ (anything starting with -- is passed to aws)
SUBFOLDER=""
if [ $# -gt 0 ] && [[ "$1" != --* ]]; then
  SUBFOLDER="/$1"
  shift
fi

mkdir -p "data/bronze/Bronze$SUBFOLDER"
echo "Downloading $BUCKET$SUBFOLDER -> data/bronze/Bronze$SUBFOLDER"
aws s3 sync "$BUCKET$SUBFOLDER" "data/bronze/Bronze$SUBFOLDER" --profile "$PROFILE" --exclude ".DS_Store" "$@"
echo "Done."
