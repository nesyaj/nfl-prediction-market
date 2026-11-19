"""Publish a validated similarity run to s3://<bucket>/Features/similarity/<run_id>/.

Same controls as Phase B (pipeline/features/s3.py, reused): validated runs only, file hashes must still
match, never overwrite a run prefix, SSE-S3 on every object, manifest uploaded last, no deletes.
"""

from pathlib import Path

from pipeline.features.s3 import PublishError, _client_and_bucket, check_publishable

PREFIX = "Features/similarity"
UPLOAD_ORDER = ("wallet_similarity.parquet", "similarity_summary.json", "registry.json", "manifest.json")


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
        if client.head_object(Bucket=bucket, Key=key)["ContentLength"] != (run_dir / name).stat().st_size:
            raise PublishError(f"{key}: uploaded size differs from local")
        keys.append(key)
    return keys
