"""Publish a validated feature run to S3, and download one for notebooks.

Location: s3://<S3_BUCKET>/Features/trader/<run_id>/  (catalog section 2.4)

Controls enforced here:
  * only runs whose manifest says "validated", and whose file hashes still match the manifest
  * never overwrite: refuses if anything already exists under the run prefix
  * server-side encryption (SSE-S3, AES256) on every object
  * manifest uploaded last, so a run prefix with a manifest is complete
  * no delete calls anywhere
Bucket-level controls (Block Public Access, versioning, IAM read/write split) are configured on the
bucket and must be checked there (docs/aws_setup.md); this code cannot see them.
"""

import hashlib
import json
from pathlib import Path

PREFIX = "Features/trader"
UPLOAD_ORDER = ("wallet_features.parquet", "registry.json", "manifest.json")


class PublishError(Exception):
    pass


def _client_and_bucket(client=None, bucket=None):
    if client is not None and bucket is not None:
        return client, bucket
    from pipeline.silver.s3_connection import create_s3_client, load_s3_config

    config = load_s3_config()
    return client or create_s3_client(config), bucket or config["bucket"]


def check_publishable(run_dir):
    run_dir = Path(run_dir)
    manifest = json.loads((run_dir / "manifest.json").read_text())
    if manifest.get("status") != "validated":
        raise PublishError(f"{run_dir.name}: manifest status is {manifest.get('status')!r}, not 'validated'")
    for name, info in manifest["files"].items():
        if hashlib.sha256((run_dir / name).read_bytes()).hexdigest() != info["sha256"]:
            raise PublishError(f"{name} changed since the manifest was written")
    return manifest


def upload_run(run_dir, client=None, bucket=None):
    run_dir = Path(run_dir)
    manifest = check_publishable(run_dir)
    client, bucket = _client_and_bucket(client, bucket)
    prefix = f"{PREFIX}/{manifest['run_id']}/"
    existing = client.list_objects_v2(Bucket=bucket, Prefix=prefix, MaxKeys=1)
    if existing.get("KeyCount", 0) or existing.get("Contents"):
        raise PublishError(f"s3://{bucket}/{prefix} already exists; runs are never overwritten")
    keys = []
    for name in UPLOAD_ORDER:
        key = prefix + name
        with open(run_dir / name, "rb") as fh:
            client.put_object(Bucket=bucket, Key=key, Body=fh, ServerSideEncryption="AES256",
                              Metadata={"run_id": manifest["run_id"], "status": manifest["status"]})
        size = client.head_object(Bucket=bucket, Key=key)["ContentLength"]
        if size != (run_dir / name).stat().st_size:
            raise PublishError(f"{key}: uploaded size {size} differs from local")
        keys.append(key)
    return keys


def download_run(run_id, dest_root, client=None, bucket=None):
    """Copy a published run to dest_root/<run_id>/ (read-only use by notebooks)."""
    client, bucket = _client_and_bucket(client, bucket)
    dest = Path(dest_root) / run_id
    dest.mkdir(parents=True, exist_ok=True)
    for name in UPLOAD_ORDER:
        client.download_file(bucket, f"{PREFIX}/{run_id}/{name}", str(dest / name))
    return dest
