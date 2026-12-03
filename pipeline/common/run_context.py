"""Run IDs and logging.

Every pipeline run gets one run_id. It goes in every log line, every bronze
envelope, and (later) every loaded silver row.

Usage:
    from pipeline.common.run_context import new_run_id, get_logger
    run_id = new_run_id("prices_fine_2026")
    log = get_logger(run_id, log_dir)
    log.info("started")
"""

import logging
import json
import math
from pathlib import Path
import sys
import uuid
from datetime import datetime, timezone


def utc_now():
    return datetime.now(timezone.utc)


def utc_now_iso():
    return utc_now().isoformat()


def new_run_id(job_name):
    """Readable and unique, for example prices_fine_2026_20261103T140512Z_a1b2c3."""
    stamp = utc_now().strftime("%Y%m%dT%H%M%SZ")
    return f"{job_name}_{stamp}_{uuid.uuid4().hex[:6]}"


def get_logger(run_id, log_dir=None):
    """Logger that writes to the console and, if log_dir is given, to <log_dir>/<run_id>.log."""
    logger = logging.getLogger(run_id)
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter(f"%(asctime)s | {run_id} | %(levelname)s | %(message)s")

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    logger.addHandler(console)

    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_dir / f"{run_id}.log")
        file_handler.setFormatter(fmt)
        logger.addHandler(file_handler)
    return logger


class RejectionLog:
    def __init__(self, directory, run_id, stage):
        self.run_id = run_id
        self.stage = stage
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / f"{run_id}_rejections.jsonl"
        self.path.touch(exist_ok=False)
        self.counts = {}

    def reject(self, entity, rule, record, source=None):
        entry = {
            "run_id": self.run_id, "stage": self.stage,
            "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
            "source": source, "entity": entity, "rule": rule, "record": record,
        }
        # default=str preserves long token IDs and handles timestamps/Decimal.
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(_json_safe(entry), default=str, allow_nan=False) + "\n")
        key = f"{entity}.{rule}"
        self.counts[key] = self.counts.get(key, 0) + 1


def _json_safe(value):
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value
