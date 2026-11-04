"""MySQL connection and the two ops tables every silver loader writes: pipeline_run and rejection_log.

Connection values come from .env (MYSQL_HOST, MYSQL_PORT, MYSQL_DATABASE, MYSQL_USER, MYSQL_PASSWORD).
The same code works for local MySQL and RDS; only .env changes.

Usage:
    from pipeline.common.db import connect, start_run, finish_run, insert_rejections
    conn = connect()
    start_run(conn, run_id, "silver.teams_games", {"source_file": "..."})
    ...
    finish_run(conn, run_id, "success", rows_read=842, rows_loaded=842, rows_rejected=0)
"""

import json
import os
import subprocess

from pipeline.common.run_context import utc_now
from pipeline.common.settings import REPO_ROOT, load_env_file


def connect():
    """Open a MySQL connection with UTC session time and autocommit off."""
    import pymysql  # only needed when a loader writes to the database

    load_env_file()
    missing = [k for k in ("MYSQL_HOST", "MYSQL_DATABASE", "MYSQL_USER", "MYSQL_PASSWORD") if not os.environ.get(k)]
    if missing:
        raise RuntimeError(f"Set these in .env first: {', '.join(missing)}")
    conn = pymysql.connect(
        host=os.environ["MYSQL_HOST"],
        port=int(os.environ.get("MYSQL_PORT") or 3306),
        user=os.environ["MYSQL_USER"],
        password=os.environ["MYSQL_PASSWORD"],
        database=os.environ["MYSQL_DATABASE"],
        charset="utf8mb4",
        autocommit=False,
        connect_timeout=15,
    )
    with conn.cursor() as cur:
        cur.execute("SET time_zone = '+00:00'")
    return conn


def utc_naive(dt=None):
    """MySQL DATETIME has no time zone, so store UTC without the tzinfo."""
    return (dt or utc_now()).replace(tzinfo=None)


def git_commit():
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, timeout=5)
        return out.stdout.strip() or None
    except Exception:
        return None


def start_run(conn, run_id, step, params):
    """Insert the pipeline_run row and commit it, so data rows can reference it."""
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO pipeline_run (run_id, step, started_at_utc, status, params_json, git_commit) "
            "VALUES (%s, %s, %s, 'running', %s, %s)",
            (run_id, step, utc_naive(), json.dumps(params), git_commit()))
    conn.commit()


def finish_run(conn, run_id, status, rows_read=None, rows_loaded=None, rows_rejected=None):
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE pipeline_run SET finished_at_utc = %s, status = %s, rows_read = %s, rows_loaded = %s, "
            "rows_rejected = %s WHERE run_id = %s",
            (utc_naive(), status, rows_read, rows_loaded, rows_rejected, run_id))
    conn.commit()


def insert_rejections(cur, run_id, rejections):
    """Write rejected records. Each rejection is a dict: target_table, source_key, rule_code, detail, raw_record."""
    if not rejections:
        return
    now = utc_naive()
    cur.executemany(
        "INSERT INTO rejection_log (run_id, target_table, source_key, rule_code, detail, raw_record, rejected_at_utc) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s)",
        [(run_id, r["target_table"], r.get("source_key"), r["rule_code"], (r.get("detail") or "")[:500],
          json.dumps(r.get("raw_record")), now) for r in rejections])
