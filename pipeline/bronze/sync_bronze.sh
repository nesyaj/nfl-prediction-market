#!/usr/bin/env bash
# Upload new local bronze files to S3 (D-023). Run after every ingest pull.
#
#   bash pipeline/bronze/sync_bronze.sh            # upload
#   bash pipeline/bronze/sync_bronze.sh --dryrun   # show what would upload, change nothing
#
# Never deletes anything in S3. Needs the nfl-project AWS profile (docs/aws_setup.md).

set -euo pipefail

BUCKET="s3://nfl-polymarket-2026/Bronze"
PROFILE="nfl-project"

# Run from the repo root no matter where the script is called from
cd "$(dirname "$0")/../.."

if [ ! -d data/bronze/Bronze ]; then
  echo "No local bronze at data/bronze/Bronze. Nothing to upload."
  exit 1
fi

echo "Uploading data/bronze/Bronze -> $BUCKET"
aws s3 sync data/bronze/Bronze "$BUCKET" --profile "$PROFILE" --exclude ".DS_Store" "$@"
echo "Done."
