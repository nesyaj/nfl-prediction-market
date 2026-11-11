# Connects to S3 and reads Bronze files.

import json
import os

from pipeline.common.settings import load_env_file, load_settings


def load_s3_config():
    """Load the Bronze bucket settings used by Silver."""
    settings = load_settings()
    load_env_file()
    bucket = os.environ.get("S3_BUCKET") or settings["s3"].get("bucket")
    if not bucket:
        raise RuntimeError("Set s3.bucket in settings.yaml or S3_BUCKET in .env")
    return {
        "profile": os.environ.get("AWS_PROFILE") or settings["s3"].get("profile"),
        "region": os.environ.get("AWS_REGION") or settings["s3"].get("region"),
        "bucket": bucket,
        "bronze_prefix": settings["s3"]["bronze_prefix"].strip("/"),
    }


def create_s3_client(config=None):
    """Create the reusable S3 client for Silver."""
    import boto3
    from botocore.config import Config

    config = config or load_s3_config()
    session = boto3.Session(
        profile_name=config["profile"],
        region_name=config["region"],
    )
    return session.client(
        "s3",
        config=Config(
            retries={"total_max_attempts": 5, "mode": "adaptive"},
            connect_timeout=10,
            read_timeout=60,
        ),
    )


def iter_bronze_objects(s3, bucket, prefix):
    """Yield every object under a Bronze prefix."""
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix.rstrip("/") + "/"):
        yield from page.get("Contents", [])


def read_latest_bronze(s3, bucket, prefix, suffix=None):
    """Read the newest object under a specific Bronze source prefix."""
    objects = iter_bronze_objects(s3, bucket, prefix)
    if suffix:
        objects = (item for item in objects if item["Key"].endswith(suffix))
    latest = max(
        objects,
        key=lambda item: item["LastModified"],
        default=None,
    )
    if latest is None:
        raise RuntimeError(f"No Bronze objects found under s3://{bucket}/{prefix}/")

    response = s3.get_object(Bucket=bucket, Key=latest["Key"])
    with response["Body"] as body:
        data = body.read()
    return latest["Key"], data


def read_bronze_object(s3, bucket, key):
    """Read one Bronze object and close its S3 response stream."""
    response = s3.get_object(Bucket=bucket, Key=key)
    with response["Body"] as body:
        return body.read()


def read_bronze_json(s3, bucket, key):
    """Read and decode one Bronze JSON object."""
    return json.loads(read_bronze_object(s3, bucket, key))


def bronze_keys(s3, bucket, prefix, suffix=None):
    """Return sorted object keys below a Bronze prefix."""
    keys = [item["Key"] for item in iter_bronze_objects(s3, bucket, prefix)]
    if suffix:
        keys = [key for key in keys if key.endswith(suffix)]
    return sorted(keys)


def latest_run_keys(s3, bucket, prefix, page_suffix=".json"):
    """Return data-page keys from the newest run below a source prefix."""
    objects = list(iter_bronze_objects(s3, bucket, prefix))
    runs = {}
    for item in objects:
        key = item["Key"]
        before, marker, after = key.partition("/run_id=")
        if not marker or "/" not in after:
            continue
        run_folder = before + marker + after.split("/", 1)[0]
        runs.setdefault(run_folder, []).append(item)
    if not runs:
        raise RuntimeError(f"No Bronze runs found under s3://{bucket}/{prefix}/")

    latest_run = max(
        runs,
        key=lambda run: max(item["LastModified"] for item in runs[run]),
    )
    return sorted(
        item["Key"]
        for item in runs[latest_run]
        if item["Key"].endswith(page_suffix)
        and not item["Key"].rsplit("/", 1)[-1].startswith("_")
    )
